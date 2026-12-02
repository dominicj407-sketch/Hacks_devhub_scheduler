"""
MLH (Major League Hacking) hackathon scraper.
Scrapes MLH's season events page for upcoming hackathons.
"""

import requests
from bs4 import BeautifulSoup
import re
import logging
from datetime import datetime, date
from src.scrapers.common import create_session, image_from_html

logger = logging.getLogger(__name__)
SESSION = create_session()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# MLH uses season-based URLs; try current and next season
def _season_urls():
    """Check the current, previous, and next two MLH season pages."""
    year = date.today().year
    return [f"https://mlh.io/seasons/{season}/events" for season in range(year - 1, year + 3)]


def _extract_mode(location_text):
    """Determine mode from location string."""
    loc = str(location_text).lower()
    if "digital" in loc or "online" in loc or "virtual" in loc:
        return "Online"
    if "hybrid" in loc:
        return "Hybrid"
    if location_text and location_text.strip():
        return "In-Person"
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
    """
    Fetch upcoming hackathons from MLH.
    Returns list of hackathon dicts with standardized fields.
    """
    all_hackathons = []
    seen_links = set()
    successful_pages = 0

    for url in _season_urls():
        try:
            logger.info(f"Fetching MLH events from: {url}")
            resp = SESSION.get(url, headers=HEADERS, timeout=30)

            if resp.status_code != 200:
                logger.warning(f"MLH returned {resp.status_code} for {url}")
                continue
            successful_pages += 1

            soup = BeautifulSoup(resp.text, "html.parser")

            # Try multiple CSS selectors for event cards
            event_cards = soup.select(
                "div.event-wrapper, div.feature-card, div.event-card, "
                "div.event, article.event"
            )

            if not event_cards:
                # Fallback: look for links inside event-related containers
                event_cards = soup.find_all("div", class_=re.compile(r"event|card", re.I))

            logger.info(f"Found {len(event_cards)} event containers on MLH")

            for card in event_cards:
                try:
                    # Name
                    name_elem = card.select_one(
                        "h3, h4, .event-title, .card-title, [itemprop='name']"
                    )
                    if not name_elem:
                        continue
                    name = name_elem.get_text(strip=True)
                    if not name or len(name) < 3:
                        continue

                    # Link — try to find the event-specific link (Devpost, etc.)
                    link_elem = card.find("a", href=True)
                    link = ""
                    if link_elem:
                        href = link_elem.get("href", "")
                        link = href if href.startswith("http") else f"https://mlh.io{href}"

                    # Also check for data attributes with URLs
                    if not link or link == url:
                        for a_tag in card.find_all("a", href=True):
                            h = a_tag.get("href", "")
                            if h.startswith("http") and "mlh.io" not in h:
                                link = h
                                break
                        if not link:
                            # Use the first link in the card
                            for a_tag in card.find_all("a", href=True):
                                h = a_tag.get("href", "")
                                if h and h != "#":
                                    link = h if h.startswith("http") else f"https://mlh.io{h}"
                                    break

                    if link in seen_links:
                        continue
                    if link:
                        seen_links.add(link)

                    # Date
                    date_elem = card.select_one(
                        ".event-date, [itemprop='startDate'], [itemprop='date'], "
                        "p.event-date, span.event-date, time"
                    )
                    date_text = date_elem.get_text(strip=True) if date_elem else ""
                    start_date, end_date = _parse_date_range(date_text)

                    # Location
                    loc_elem = card.select_one(
                        ".event-location, [itemprop='address'], [itemprop='location'], "
                        "span.event-location, div.event-location"
                    )
                    location = loc_elem.get_text(strip=True) if loc_elem else "TBA"

                    # Mode badge
                    badge_elem = card.select_one(
                        ".event-badge, .event-hybrid-badge, .badge, .event-type"
                    )
                    badge_text = badge_elem.get_text(strip=True) if badge_elem else ""

                    mode = _extract_mode(f"{location} {badge_text}")

                    if mode == "Online":
                        location_display = "Online"
                    else:
                        location_display = location if location and location != "TBA" else mode

                    hackathon = {
                        "Hackathon Name": name,
                        "Platform": "MLH",
                        "Theme / Category": "General / Multi-Track",
                        "Organizer": "MLH",
                        "Prize Pool": "Check Event Page",
                        "Mode": mode,
                        "Team Eligibility": "Open to Students",
                        "Registration Link": link or url,
                        "Source URL": url,
                        "External Source ID": re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower(),
                        "Image URL": image_from_html(card, "https://mlh.io"),
                        "Participation Restriction": "Students Only (MLH Season)",
                        "Location": location_display,
                        "Start Date": start_date,
                        "End Date": end_date,
                        "Registration Deadline": "Check Event Page",
                        "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
                    }
                    all_hackathons.append(hackathon)

                except Exception as e:
                    logger.debug(f"Error parsing MLH event card: {e}")
                    continue

        except requests.RequestException as e:
            logger.error(f"Failed to fetch MLH page {url}: {e}")
        except Exception as e:
            logger.error(f"MLH scraper error: {e}", exc_info=True)

    logger.info(f"Fetched {len(all_hackathons)} hackathons from MLH.")
    if successful_pages == 0:
        raise RuntimeError("No MLH season page could be fetched.")
    return all_hackathons
