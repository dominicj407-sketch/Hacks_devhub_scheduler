"""
Devfolio hackathon scraper.
Scrapes Devfolio's hackathon listing page by parsing the HTML/SSR data.
Falls back to parsing the __NEXT_DATA__ JSON or raw HTML cards.
"""

import requests
from bs4 import BeautifulSoup
import json
import re
import logging
from datetime import datetime
from src.scrapers.common import create_session, extract_image_url, image_from_html

logger = logging.getLogger(__name__)
SESSION = create_session()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DEVFOLIO_URLS = [
    "https://devfolio.co/hackathons/open",
    "https://devfolio.co/hackathons/upcoming",
]


def _parse_timestamp(ts):
    """Parse ISO timestamp or Unix timestamp to readable format."""
    if not ts:
        return "N/A"
    try:
        if isinstance(ts, (int, float)):
            # Handle seconds or milliseconds
            if ts > 1e12:
                ts = ts / 1000
            return datetime.utcfromtimestamp(ts).strftime("%d %b %Y")
        if isinstance(ts, str):
            for fmt in (
                "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%d",
            ):
                try:
                    return datetime.strptime(ts, fmt).strftime("%d %b %Y")
                except ValueError:
                    continue
            # Try stripping timezone
            clean = ts.split("+")[0].split("Z")[0].strip()
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
                try:
                    return datetime.strptime(clean, fmt).strftime("%d %b %Y")
                except ValueError:
                    continue
        return str(ts)
    except Exception:
        return str(ts)


def _extract_from_next_data(html_text):
    """Try to extract hackathon data from Next.js __NEXT_DATA__ JSON."""
    hackathons = []

    soup = BeautifulSoup(html_text, "html.parser")
    script_tag = soup.find("script", id="__NEXT_DATA__")

    if not script_tag or not script_tag.string:
        return hackathons

    try:
        next_data = json.loads(script_tag.string)
    except json.JSONDecodeError:
        logger.warning("Failed to parse __NEXT_DATA__ JSON")
        return hackathons

    # Navigate Next.js data structure - try multiple paths
    props = next_data.get("props", {}).get("pageProps", {})

    items = (
        props.get("hackathons", [])
        or props.get("results", [])
        or props.get("data", [])
        or props.get("initialData", {}).get("hackathons", [])
        or props.get("exploreData", {}).get("hackathons", [])
    )

    # Also check for dehydrated query data (React Query / TanStack)
    if not items:
        dehydrated = props.get("dehydratedState", {})
        queries = dehydrated.get("queries", [])
        for q in queries:
            state_data = q.get("state", {}).get("data", {})
            if isinstance(state_data, dict):
                possible = state_data.get("hackathons", state_data.get("results", []))
                if possible:
                    items = possible
                    break
            elif isinstance(state_data, list):
                items = state_data
                break

    for item in items:
        if not isinstance(item, dict):
            continue

        name = item.get("name", item.get("title", "N/A"))
        slug = item.get("slug", item.get("hackathon_slug", ""))
        reg_link = f"https://devfolio.co/hackathons/{slug}" if slug else "https://devfolio.co/hackathons"

        # Extract themes
        themes = item.get("themes", []) or item.get("tags", [])
        if isinstance(themes, list):
            theme_str = ", ".join(
                t.get("name", str(t)) if isinstance(t, dict) else str(t)
                for t in themes
            )
        else:
            theme_str = str(themes) if themes else "Open Theme"

        # Extract prize
        prize_amount = item.get("prize_amount", item.get("total_prize", ""))
        prize_currency = item.get("prize_currency", "USD")
        if prize_amount:
            if isinstance(prize_amount, (int, float)):
                prize_str = f"{prize_currency} {prize_amount:,.0f}"
            else:
                prize_str = f"{prize_currency} {prize_amount}"
        else:
            prize_str = "Not Specified"

        # Team size
        min_t = item.get("min_team_size", "")
        max_t = item.get("max_team_size", "")
        team = f"Team: {min_t}-{max_t} members" if min_t and max_t else "Check Event Page"

        # Location
        is_online = item.get("is_online", True)
        location_raw = item.get("location", "")
        if is_online:
            mode = "Online"
            location = "Online"
        elif "hybrid" in str(location_raw).lower():
            mode = "Hybrid"
            location = str(location_raw)
        else:
            mode = "Offline"
            location = str(location_raw) if location_raw else "Offline"

        hackathons.append({
            "Hackathon Name": name,
            "Platform": "Devfolio",
            "Theme / Category": theme_str or "Open Theme",
            "Organizer": item.get("org_name", item.get("organizer_name", "N/A")),
            "Prize Pool": prize_str,
            "Mode": mode,
            "Team Eligibility": team,
            "Registration Link": reg_link,
            "Source URL": reg_link,
            "External Source ID": item.get("id", slug),
            "Image URL": extract_image_url(item, "https://devfolio.co"),
            "Description": item.get("description", item.get("about", "")),
            "Participation Restriction": item.get("eligibility", "Open to All"),
            "Location": location,
            "Start Date": _parse_timestamp(item.get("starts_at", item.get("start_date", ""))),
            "End Date": _parse_timestamp(item.get("ends_at", item.get("end_date", ""))),
            "Registration Deadline": _parse_timestamp(
                item.get("application_closing_date", item.get("reg_deadline", ""))
            ),
            "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
        })

    return hackathons


def _extract_from_html_cards(html_text):
    """Fallback: parse hackathon cards from raw HTML."""
    hackathons = []
    soup = BeautifulSoup(html_text, "html.parser")

    # Devfolio renders hackathon cards as links with slugs
    # Filter out navigation links (applied, open, upcoming, etc.)
    EXCLUDED_SLUGS = {"applied", "open", "upcoming", "past", "hackathons", ""}

    cards = soup.find_all("a", href=re.compile(r"/(hackathons?|h)/[a-z0-9-]+"))

    seen_links = set()
    for card in cards:
        href = card.get("href", "")
        if not href:
            continue

        # Extract slug and skip nav links
        slug = href.rstrip("/").split("/")[-1]
        if slug in EXCLUDED_SLUGS:
            continue
        if href in seen_links:
            continue
        seen_links.add(href)

        # Build full URL
        link = href if href.startswith("http") else f"https://devfolio.co{href}"

        # Try to extract text from the card
        text_content = card.get_text(separator="|", strip=True)
        parts = [p.strip() for p in text_content.split("|") if p.strip()]

        name = parts[0] if parts else slug.replace("-", " ").title()

        # Skip very short names that are likely nav items
        if len(name) < 3:
            continue

        hackathons.append({
            "Hackathon Name": name,
            "Platform": "Devfolio",
            "Theme / Category": "Open Theme",
            "Organizer": "N/A",
            "Prize Pool": "Check Event Page",
            "Mode": "Online",
            "Team Eligibility": "Check Event Page",
            "Registration Link": link,
            "Source URL": link,
            "External Source ID": slug,
            "Image URL": image_from_html(card, "https://devfolio.co"),
            "Participation Restriction": "Open to All",
            "Location": "Online",
            "Start Date": "Check Event Page",
            "End Date": "Check Event Page",
            "Registration Deadline": "Check Event Page",
            "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
        })

    return hackathons


def fetch_hackathons(max_pages=5):
    """
    Fetch upcoming hackathons from Devfolio.

    Returns:
        list[dict]: List of hackathon dictionaries with standardized fields.
    """
    all_hackathons = []
    seen_links = set()
    successful_pages = 0

    for page_url in DEVFOLIO_URLS:
        try:
            logger.info(f"Fetching Devfolio page: {page_url}")
            resp = SESSION.get(page_url, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            successful_pages += 1
            html = resp.text

            # Method 1: Try __NEXT_DATA__
            page_hackathons = _extract_from_next_data(html)
            if page_hackathons:
                logger.info(f"Extracted {len(page_hackathons)} from __NEXT_DATA__ at {page_url}")
            else:
                # Method 2: Parse HTML cards
                page_hackathons = _extract_from_html_cards(html)
                if page_hackathons:
                    logger.info(f"Extracted {len(page_hackathons)} from HTML cards at {page_url}")

            # Deduplicate across pages
            for h in page_hackathons:
                link = h.get("Registration Link", "")
                if link and link not in seen_links:
                    seen_links.add(link)
                    all_hackathons.append(h)

        except requests.RequestException as e:
            logger.error(f"Failed to fetch Devfolio page {page_url}: {e}")
        except Exception as e:
            logger.error(f"Devfolio scraper error on {page_url}: {e}", exc_info=True)

    logger.info(f"Total Devfolio hackathons: {len(all_hackathons)}")
    if successful_pages == 0:
        raise RuntimeError("Devfolio listing pages could not be fetched.")
    return all_hackathons
