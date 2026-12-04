"""
Devpost hackathon scraper.
Uses Devpost's public API to fetch upcoming hackathons.
"""

import requests
from bs4 import BeautifulSoup
import json
import math
import re
import logging
from datetime import datetime
from src.scrapers.common import (
    create_session, extract_image_url, image_from_html,
    parse_date as parse_iso_date, parse_date_range,
)

logger = logging.getLogger(__name__)
SESSION = create_session()

DEVPOST_API_URL = "https://devpost.com/api/hackathons"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
}


def _clean_html(text):
    """Strip HTML tags from a string."""
    if not text:
        return ""
    return re.sub(r"<[^>]+>", "", str(text)).strip()


def _parse_date(date_str):
    """Parse Devpost date strings."""
    if not date_str:
        return "N/A"
    if isinstance(date_str, (int, float)):
        return parse_iso_date(date_str)
    try:
        s = _clean_html(str(date_str)).strip()
        if not s:
            return "N/A"
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d",
            "%b %d, %Y",
            "%B %d, %Y",
        ):
            try:
                return datetime.strptime(s, fmt).strftime("%d %b %Y")
            except ValueError:
                continue
        # Strip timezone and retry
        clean = s.split("+")[0].split("Z")[0].strip()
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                return datetime.strptime(clean, fmt).strftime("%d %b %Y")
            except ValueError:
                continue
        return s
    except Exception:
        return str(date_str)


def _clean_prize(prize_raw):
    """Clean prize amount, stripping HTML tags like <span>."""
    if not prize_raw:
        return "Not Specified"
    cleaned = _clean_html(str(prize_raw))
    if not cleaned or cleaned == "0":
        return "Not Specified"
    # If it's just a number, format it
    cleaned = cleaned.replace(",", "")
    try:
        amount = float(cleaned)
        if amount > 0:
            return f"${amount:,.0f}"
        return "Not Specified"
    except ValueError:
        return _clean_html(str(prize_raw))


def _extract_mode(item):
    """Determine hackathon mode: Online / Offline / Hybrid."""
    is_online = item.get("online_only", item.get("is_online", False))
    location = str(item.get("location", "")).strip()
    submission_type = str(item.get("submission_type", "")).lower()

    if is_online or not location or "online" in location.lower():
        return "Online"

    if "hybrid" in submission_type or "hybrid" in location.lower():
        return "Hybrid"

    return "Offline"


def fetch_hackathons(max_pages=5):
    """
    Fetch upcoming hackathons from Devpost.
    Returns list of hackathon dicts with standardized fields.
    """
    all_hackathons = []
    successful_pages = 0

    for page in range(1, max_pages + 1):
        params = {
            "page": page,
            "per_page": 40,
            "status[]": "open",
            "order_by": "deadline",
        }

        try:
            logger.info(f"Fetching Devpost page {page}...")
            resp = SESSION.get(DEVPOST_API_URL, params=params, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.warning(f"Devpost API page {page} failed: {e}")
            if page == 1:
                return _fallback_html(max_pages)
            break
        except ValueError:
            logger.warning("Invalid JSON from Devpost API")
            if page == 1:
                return _fallback_html(max_pages)
            break

        hackathons_data = data.get("hackathons", [])
        successful_pages += 1
        if not hackathons_data:
            break

        for item in hackathons_data:
            # Prize
            prize_str = _clean_prize(item.get("prize_amount", ""))

            # Location
            location_val = str(item.get("location", "")).strip()
            mode = _extract_mode(item)
            if mode == "Online":
                location_display = "Online"
            else:
                location_display = location_val if location_val else "TBA"

            # Themes
            themes = item.get("themes", [])
            if isinstance(themes, list):
                theme_str = ", ".join(
                    t.get("name", str(t)) if isinstance(t, dict) else str(t)
                    for t in themes
                ) or "Open Theme"
            else:
                theme_str = str(themes) if themes else "Open Theme"

            # Eligibility
            eligibility = item.get("eligibility_requirement_label", "Open to All")

            # Dates — handle "Oct 15 - Nov 09, 2026" format
            date_period = str(item.get("submission_period_dates", ""))
            start_d, end_d = "N/A", "N/A"
            if date_period:
                start_d, end_d = parse_date_range(date_period)
            else:
                start_d = _parse_date(item.get("start_date", ""))
                end_d = _parse_date(item.get("end_date", ""))

            hackathon = {
                "Hackathon Name": _clean_html(item.get("title", "N/A")),
                "Platform": "Devpost",
                "Theme / Category": theme_str,
                "Organizer": _clean_html(item.get("organization_name", "N/A")),
                "Prize Pool": prize_str,
                "Mode": mode,
                "Team Eligibility": "Check Event Page",
                "Registration Link": item.get("url", "https://devpost.com/hackathons"),
                "Source URL": item.get("url", ""),
                "External Source ID": item.get("id", item.get("slug", "")),
                "Image URL": extract_image_url(item, "https://devpost.com"),
                "Description": item.get("tagline", item.get("description", "")),
                "Participation Restriction": str(eligibility) if eligibility else "Open to All",
                "Location": location_display,
                "Start Date": start_d,
                "End Date": end_d,
                # Devpost defines the submission-period end as the cutoff for new registrations.
                "Registration Deadline": _parse_date(
                    item.get("registration_deadline")
                    or item.get("submission_deadline")
                    or item.get("deadline")
                    or (end_d if date_period else "")
                ),
                "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
            }
            all_hackathons.append(hackathon)

        # Check pagination
        meta = data.get("meta", {})
        per_page = int(meta.get("per_page") or len(hackathons_data) or 1)
        total_count = int(meta.get("total_count") or 0)
        total_pages = math.ceil(total_count / per_page) if total_count else page
        if page >= total_pages:
            break

    logger.info(f"Fetched {len(all_hackathons)} hackathons from Devpost.")
    if successful_pages == 0:
        raise RuntimeError("Devpost API and fallback did not return a usable response.")
    return all_hackathons


def _fallback_html(max_pages=3):
    """Fallback: scrape Devpost HTML listing page."""
    hackathons = []
    successful_pages = 0

    for page in range(1, max_pages + 1):
        url = f"https://devpost.com/hackathons?page={page}&status[]=upcoming&status[]=open"
        try:
            resp = SESSION.get(url, headers={
                "User-Agent": HEADERS["User-Agent"],
                "Accept": "text/html",
            }, timeout=30)
            resp.raise_for_status()
        except Exception as e:
            logger.error(f"Devpost HTML fallback page {page} failed: {e}")
            break

        successful_pages += 1

        soup = BeautifulSoup(resp.text, "html.parser")

        tiles = soup.find_all("a", class_=re.compile(r"hackathon-tile|tile-wrapper|challenge-listing"))
        if not tiles:
            tiles = soup.select("a[data-hackathon-slug]")
        if not tiles:
            # Generic link-based approach
            tiles = [a for a in soup.find_all("a", href=True)
                     if ".devpost.com" in a.get("href", "") and a.get_text(strip=True)]

        if not tiles:
            logger.info(f"No hackathon tiles found on Devpost page {page}")
            break

        seen = set()
        for tile in tiles:
            href = tile.get("href", "")
            if not href or href in seen or "devpost.com/software" in href:
                continue
            seen.add(href)

            link = href if href.startswith("http") else f"https://devpost.com{href}"
            text = tile.get_text(separator="|", strip=True)
            parts = [p.strip() for p in text.split("|") if p.strip()]
            name = parts[0] if parts else "Unknown Hackathon"

            prize = "Check Event Page"
            for p in parts:
                if "$" in p or "₹" in p or "prize" in p.lower():
                    prize = _clean_html(p)
                    break

            hackathons.append({
                "Hackathon Name": name,
                "Platform": "Devpost",
                "Theme / Category": "Open Theme",
                "Organizer": "N/A",
                "Prize Pool": prize,
                "Mode": "Online",
                "Team Eligibility": "Check Event Page",
                "Registration Link": link,
                "Source URL": link,
                "Image URL": image_from_html(tile, "https://devpost.com"),
                "Participation Restriction": "Open to All",
                "Location": "Online",
                "Start Date": "Check Event Page",
                "End Date": "Check Event Page",
                "Registration Deadline": "Check Event Page",
                "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
            })

    logger.info(f"Fetched {len(hackathons)} hackathons from Devpost (HTML).")
    if successful_pages == 0:
        raise RuntimeError("Devpost HTML fallback could not be fetched.")
    return hackathons
