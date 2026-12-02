"""
MLH (Major League Hacking) hackathon scraper.
Scrapes MLH's season events page for upcoming hackathons.
"""

import requests
from bs4 import BeautifulSoup
import re
import logging
from datetime import datetime, date, timedelta, timezone
from html import unescape
from urllib.parse import urlsplit
from src.scrapers.common import create_session, image_from_html, parse_date_range

logger = logging.getLogger(__name__)
SESSION = create_session()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/markdown,text/plain,text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
EVENT_HEADERS = {
    **HEADERS,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

def _season_urls():
    """Return the official current- and next-season Markdown schedules."""
    year = date.today().year
    return [f"https://www.mlh.com/seasons/{season}/events.md" for season in range(year, year + 2)]


def _extract_mode(location_text):
    """Normalize MLH's format column to the sheet's mode values."""
    loc = str(location_text).lower()
    if "hybrid" in loc:
        return "Hybrid"
    if "digital" in loc or "online" in loc or "virtual" in loc:
        return "Online"
    if "person" in loc or loc.strip():
        return "In Person"
    return "Online"


def _parse_date_range(date_text):
    """Parse MLH-style date strings like 'Jan 15th - 17th, 2026'."""
    if not date_text:
        return "N/A", "N/A"

    text = str(date_text).strip()
    # Remove ordinal suffixes (st, nd, rd, th)
    text = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", text)

    try:
        # Pattern: "Month Day - Day, Year" or "Month Day - Month Day, Year"
        if " - " in text:
            parts = text.split(" - ")
            end_part = parts[1].strip()

            # Extract year from end part
            year_match = re.search(r",?\s*(\d{4})", end_part)
            year = year_match.group(1) if year_match else str(datetime.now().year)

            start_part = parts[0].strip()

            # Try parsing start date
            start_str = f"{start_part}, {year}" if year not in start_part else start_part
            end_str = end_part if any(m in end_part for m in
                ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                 "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]) else f"{start_part.split()[0]} {end_part}"

            for fmt in ("%b %d, %Y", "%B %d, %Y", "%b %d %Y"):
                try:
                    start_date = datetime.strptime(start_str.strip(), fmt).strftime("%d %b %Y")
                    break
                except ValueError:
                    start_date = start_str

            # Clean end date
            end_clean = re.sub(r",?\s*(\d{4})", r", \1", end_str).strip()
            if year not in end_clean:
                end_clean = f"{end_clean}, {year}"
            for fmt in ("%b %d, %Y", "%B %d, %Y", "%b %d %Y"):
                try:
                    end_date = datetime.strptime(end_clean.strip(), fmt).strftime("%d %b %Y")
                    break
                except ValueError:
                    end_date = end_clean

            return start_date, end_date
        else:
            # Single date
            for fmt in ("%b %d, %Y", "%B %d, %Y"):
                try:
                    d = datetime.strptime(text.strip(), fmt).strftime("%d %b %Y")
                    return d, d
                except ValueError:
                    continue
    except Exception:
        pass

    return text, text


def fetch_hackathons(max_pages=5):
    """Fetch future events from MLH's official Markdown schedules."""
    del max_pages
    all_hackathons = []
    seen_urls = set()
    successful_pages = 0
    invalid_date_rows = 0
    india_timezone = timezone(timedelta(hours=5, minutes=30))
    today = datetime.now(india_timezone).date()
    scraped_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    for schedule_markdown_url in _season_urls():
        logger.info("Fetching MLH schedule: %s", schedule_markdown_url)
        try:
            response = SESSION.get(schedule_markdown_url, headers=HEADERS, timeout=30)
            response.raise_for_status()
        except requests.RequestException as error:
            logger.error("MLH schedule failed for %s: %s", schedule_markdown_url, error)
            continue
        successful_pages += 1

        schedule_url = schedule_markdown_url.removesuffix(".md")
        parsed_from_page = 0
        for line in response.text.splitlines():
            if not line.lstrip().startswith("|"):
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) < 4:
                continue
            if not cells[0].startswith("[") or "](" not in cells[0] or not cells[0].endswith(")"):
                continue
            name_part, url_part = cells[0][1:].rsplit("](", 1)
            if not url_part.startswith(("https://", "http://")) or not url_part.endswith(")"):
                continue

            name = unescape(name_part.replace(chr(92) + "_", "_")).strip()
            markdown_event_url = url_part[:-1]
            start_date, end_date = parse_date_range(cells[1])
            try:
                start_day = date.fromisoformat(start_date)
                end_day = date.fromisoformat(end_date)
            except ValueError:
                invalid_date_rows += 1
                logger.debug("Skipping MLH event with invalid dates: %s / %s", name, cells[1])
                continue
            if start_day < today or end_day < start_day:
                continue

            event_url = (
                markdown_event_url[:-3]
                if markdown_event_url.lower().endswith(".md")
                else markdown_event_url
            )
            if not name or event_url in seen_urls:
                continue
            seen_urls.add(event_url)

            location = unescape(cells[2].replace(chr(92) + "_", "_")).strip()
            format_text = unescape(cells[3]).strip()
            mode = _extract_mode(format_text or location)
            location_display = "Online" if mode == "Online" else location or mode

            image_url = ""
            description = ""
            eligibility = "Students; check event page for specific eligibility rules"
            try:
                detail_response = SESSION.get(event_url, headers=EVENT_HEADERS, timeout=20)
                if detail_response.status_code == 200:
                    if re.search(
                        r"high[\s_-]+school[\s_-]+students?[\s_-]+only",
                        detail_response.text,
                        re.IGNORECASE,
                    ):
                        eligibility = "High School Students Only"
                    detail_soup = BeautifulSoup(detail_response.text, "html.parser")
                    image_url = image_from_html(detail_soup, event_url)
                    description_tag = (
                        detail_soup.find("meta", attrs={"name": "description"})
                        or detail_soup.find("meta", attrs={"property": "og:description"})
                    )
                    if description_tag:
                        description = description_tag.get("content", "").strip()
                else:
                    logger.debug("MLH event page returned %s for %s", detail_response.status_code, event_url)
            except requests.RequestException as error:
                logger.debug("Could not fetch MLH image/details for %s: %s", event_url, error)

            event_id = urlsplit(event_url).path.rstrip("/").rsplit("/", 1)[-1]
            all_hackathons.append({
                "Hackathon Name": name,
                "Platform": "MLH",
                "Theme / Category": "Multi-track",
                "Organizer": "Major League Hacking",
                "Prize Pool": "",
                "Mode": mode,
                "Team Eligibility": "Open to Students",
                "Registration Link": event_url,
                "Source URL": schedule_url,
                "External Source ID": event_id,
                "Image URL": image_url,
                "Description": description,
                "Participation Restriction": eligibility,
                "Location": location_display,
                "Start Date": start_date,
                "End Date": end_date,
                "Registration Deadline": "",
                "Scraped At": scraped_at,
            })
            parsed_from_page += 1

        logger.info(
            "MLH schedule %s: %d future events parsed.",
            schedule_url, parsed_from_page,
        )

    if invalid_date_rows:
        logger.warning("Skipped %d MLH listings with invalid or missing dates.", invalid_date_rows)
    logger.info("Fetched %d future events from MLH.", len(all_hackathons))
    if successful_pages == 0:
        raise RuntimeError("No MLH official season schedule could be fetched.")
    return all_hackathons
