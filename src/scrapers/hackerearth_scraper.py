"""
HackerEarth hackathon/challenge scraper.
Uses HackerEarth's chrome-extension events endpoint for JSON data,
with HTML scraping as fallback.
"""

import requests
from bs4 import BeautifulSoup
import re
import logging
from datetime import datetime
from src.scrapers.common import (
    create_session, extract_image_url, image_from_html,
    parse_date as parse_iso_date,
)

logger = logging.getLogger(__name__)
SESSION = create_session()

# The chrome-extension endpoint returns JSON without auth
HACKEREARTH_API_URL = "https://www.hackerearth.com/chrome-extension/events/"

HACKEREARTH_CHALLENGES_URL = "https://www.hackerearth.com/challenges/hackathon/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html",
}


def _parse_date(date_str):
    """Parse HackerEarth date strings."""
    if not date_str:
        return "N/A"
    if isinstance(date_str, (int, float)):
        return parse_iso_date(date_str)
    try:
        s = str(date_str).strip()
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S%z",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
            "%b %d, %Y",
            "%d %b %Y",
            "%B %d, %Y, %I:%M %p",
        ):
            try:
                return datetime.strptime(s, fmt).strftime("%d %b %Y")
            except ValueError:
                continue
        # Strip timezone suffix like +05:30 and retry
        clean = re.sub(r"[+-]\d{2}:\d{2}$", "", s).strip()
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(clean, fmt).strftime("%d %b %Y")
            except ValueError:
                continue
        return s
    except Exception:
        return str(date_str)


def _is_hackathon(event):
    """Filter for hackathon-type events (exclude hiring challenges, etc.)."""
    title = str(event.get("title", "")).lower()
    url = str(event.get("url", "")).lower()
    event_type = str(event.get("event_type", "")).lower()

    # Include hackathons and coding challenges relevant to engineering students
    hackathon_keywords = ["hackathon", "buildathon", "codeathon", "ideathon"]
    # Exclude hiring/recruitment events
    exclude_keywords = ["hiring", "recruit", "placement", "interview", "internship drive"]

    # Check exclusions first
    for kw in exclude_keywords:
        if kw in title or kw in url:
            return False

    # Check inclusions
    if "hackathon" in event_type or "hackathon" in url:
        return True

    if re.search(r"\bhack\b", title) or any(kw in title for kw in hackathon_keywords):
        return True

    return False  # Unknown event types are not assumed to be hackathons.


def _fetch_from_api():
    """Fetch events from the chrome-extension JSON API."""
    hackathons = []

    try:
        logger.info("Fetching HackerEarth events from chrome-extension API...")
        resp = SESSION.get(HACKEREARTH_API_URL, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.warning(f"HackerEarth API request failed: {e}")
        raise RuntimeError("HackerEarth API request failed") from e
    except ValueError as e:
        logger.warning("HackerEarth API returned invalid JSON")
        raise RuntimeError("HackerEarth API returned invalid JSON") from e

    # The API may return {"response": "SUCCESS", "events": [...]} or just a list
    events = []
    if isinstance(data, dict):
        events = data.get("events", data.get("response", data.get("result", [])))
        if isinstance(events, str):
            events = []
    elif isinstance(data, list):
        events = data

    for event in events:
        if not isinstance(event, dict):
            continue

        if not _is_hackathon(event):
            continue

        title = event.get("title", "N/A")
        url = event.get("url", "")
        if url and not url.startswith("http"):
            url = f"https://www.hackerearth.com{url}"

        # Determine mode
        is_online = event.get("is_online", True)
        location = event.get("venue", event.get("location", ""))
        if is_online or not location:
            mode = "Online"
            location_display = "Online"
        else:
            mode = "Offline"
            location_display = str(location)

        hackathons.append({
            "Hackathon Name": title,
            "Platform": "HackerEarth",
            "Theme / Category": event.get("challenge_type", "Coding / Engineering"),
            "Organizer": event.get("company", event.get("organizer", "HackerEarth")),
            "Prize Pool": "Check Event Page",
            "Mode": mode,
            "Team Eligibility": "Open to All",
            "Registration Link": url or HACKEREARTH_CHALLENGES_URL,
            "Source URL": url,
            "External Source ID": event.get("id", event.get("slug", "")),
            "Image URL": extract_image_url(event, "https://www.hackerearth.com"),
            "Description": event.get("description", event.get("tagline", "")),
            "Participation Restriction": "Open to All",
            "Location": location_display,
            "Start Date": _parse_date(event.get("start_tz", event.get("start_time", ""))),
            "End Date": _parse_date(event.get("end_tz", event.get("end_time", ""))),
            "Registration Deadline": _parse_date(event.get("end_tz", "")),
            "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
        })

    return hackathons


def _fetch_from_html():
    """Fallback: scrape the challenges page HTML."""
    hackathons = []

    try:
        logger.info("Fetching HackerEarth challenges page (HTML fallback)...")
        resp = SESSION.get(HACKEREARTH_CHALLENGES_URL, headers={
            "User-Agent": HEADERS["User-Agent"],
            "Accept": "text/html",
        }, timeout=30)
        resp.raise_for_status()
    except Exception as e:
        logger.error(f"HackerEarth HTML fetch failed: {e}")
        raise RuntimeError("HackerEarth HTML fallback failed") from e

    soup = BeautifulSoup(resp.text, "html.parser")

    # Look for challenge cards
    cards = soup.select(
        "div.challenge-card, div.challenge-list-item, div.upcoming, "
        "div.challenge-card-modern, article.challenge"
    )

    if not cards:
        # Try finding links to challenge pages
        cards = soup.find_all("a", href=re.compile(r"/challenges/.*hackathon"))

    seen = set()
    for card in cards:
        try:
            if isinstance(card, type(soup.new_tag("a"))):
                # It's a link element
                href = card.get("href", "")
                name = card.get_text(strip=True)
            else:
                name_elem = card.select_one("h3, h4, .challenge-name, .title, a")
                name = name_elem.get_text(strip=True) if name_elem else ""
                link_elem = card.find("a", href=True)
                href = link_elem.get("href", "") if link_elem else ""

            if not name or len(name) < 3:
                continue
            if href in seen:
                continue
            seen.add(href)

            link = href if href.startswith("http") else f"https://www.hackerearth.com{href}"

            hackathons.append({
                "Hackathon Name": name,
                "Platform": "HackerEarth",
                "Theme / Category": "Coding / Engineering",
                "Organizer": "HackerEarth",
                "Prize Pool": "Check Event Page",
                "Mode": "Online",
                "Team Eligibility": "Open to All",
                "Registration Link": link,
                "Source URL": link,
                "Image URL": image_from_html(card, "https://www.hackerearth.com"),
                "Participation Restriction": "Open to All",
                "Location": "Online",
                "Start Date": "Check Event Page",
                "End Date": "Check Event Page",
                "Registration Deadline": "Check Event Page",
                "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
            })
        except Exception as e:
            logger.debug(f"Error parsing HackerEarth card: {e}")
            continue

    return hackathons


def fetch_hackathons(max_pages=5):
    """
    Fetch upcoming hackathons from HackerEarth.
    Returns list of hackathon dicts with standardized fields.
    """
    api_error = None
    try:
        hackathons = _fetch_from_api()
    except Exception as error:
        api_error = error
        logger.warning("Falling back to HackerEarth HTML after API error: %s", error)
        try:
            hackathons = _fetch_from_html()
        except Exception as html_error:
            raise RuntimeError("HackerEarth API and HTML fallback both failed") from html_error
    else:
        if not hackathons:
            try:
                hackathons = _fetch_from_html()
            except Exception:
                logger.warning("HackerEarth API responded but the HTML fallback failed.", exc_info=True)
                # A successful API response is still a usable empty result.

    logger.info(f"Fetched {len(hackathons)} hackathons from HackerEarth.")
    return hackathons
