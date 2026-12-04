"""
Unstop (formerly Dare2Compete) hackathon scraper.
Uses Unstop's public search API to fetch upcoming hackathons.
"""

import requests
import logging
import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from src.scrapers.common import (
    clean_text, create_session, extract_image_url, image_from_html,
    parse_date as parse_iso_date,
)

logger = logging.getLogger(__name__)
SESSION = create_session()

BASE_API_URL = "https://unstop.com/api/public/opportunity/search-result"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://unstop.com/hackathons",
}
EVENT_HEADERS = {
    **HEADERS,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _parse_date(date_str):
    """Parse Unstop values into ISO dates, leaving unknown values blank."""
    return parse_iso_date(date_str)


def _extract_prize(item):
    """Extract prize pool info from the item."""
    prizes = item.get("prizes")
    if isinstance(prizes, list) and prizes:
        # Sum up all cash prizes to get total pool
        total_cash = 0
        currency_symbol = "₹"
        for p in prizes:
            if isinstance(p, dict):
                cash = p.get("cash")
                if cash and isinstance(cash, (int, float)):
                    total_cash += cash
                curr = p.get("currency", "")
                if "dollar" in str(curr).lower():
                    currency_symbol = "$"
        if total_cash > 0:
            return f"{currency_symbol}{total_cash:,.0f}"
        # If no cash, check for kind prizes
        others = [p.get("others", "") for p in prizes if isinstance(p, dict) and p.get("others")]
        if others:
            return "; ".join(o for o in others if o)

    # Try alternate fields
    prize_detail = item.get("prize_detail") or item.get("prize_amount")
    if prize_detail:
        return str(prize_detail)

    # Check inside regnRequirements or other nested fields
    filters = item.get("filters", {})
    if isinstance(filters, dict):
        p = filters.get("prize")
        if p:
            return str(p)

    return "Not Specified"


def _extract_mode(item):
    """Extract mode: Online / Offline / Hybrid."""
    festival = item.get("festival") if isinstance(item.get("festival"), dict) else {}
    requirements = item.get("regnRequirements") if isinstance(item.get("regnRequirements"), dict) else {}
    address = item.get("address_with_country_logo") if isinstance(item.get("address_with_country_logo"), dict) else {}
    festival_type = item.get("festival_type", festival.get("festival_type", ""))
    location = item.get("location", address.get("address", ""))
    city = item.get("city", address.get("city", ""))
    work_type = requirements.get("work_location_type", "")

    all_text = " ".join(str(x).lower() for x in [festival_type, location, city, work_type] if x)

    if "hybrid" in all_text:
        return "Hybrid"
    if "online" in all_text or "virtual" in all_text:
        return "Online"
    if str(work_type).strip().casefold() in {"city", "offline", "in_person", "in-person", "on_site", "onsite"}:
        return "Offline"
    if "offline" in all_text or (city and str(city).strip()):
        return "Offline"
    return "Online"


def _extract_location(item):
    """Extract human-readable location string."""
    festival = item.get("festival") if isinstance(item.get("festival"), dict) else {}
    address = item.get("address_with_country_logo") if isinstance(item.get("address_with_country_logo"), dict) else {}
    location = item.get("location", address.get("address", ""))
    city = item.get("city", address.get("city", ""))
    region = item.get("region", address.get("state", ""))

    mode = _extract_mode(item)

    if mode == "Online":
        return "Online"

    loc_parts = [
        str(p).strip().title()
        for p in [city, region]
        if p and str(p).strip() and str(p).lower() not in ("offline", "online", "hybrid")
    ]

    if loc_parts:
        return ", ".join(loc_parts)

    if location and str(location).strip().lower() not in ("offline", "online", "hybrid"):
        return str(location).strip().title()

    return mode


def _extract_eligibility(item):
    """Extract eligibility/team info."""
    requirements = item.get("regnRequirements") if isinstance(item.get("regnRequirements"), dict) else {}
    eligible = item.get("eligible", "") or requirements.get("eligibility", "")
    if isinstance(eligible, str) and eligible.strip().startswith("{"):
        try:
            eligible = json.loads(eligible)
        except json.JSONDecodeError:
            pass

    if isinstance(eligible, dict):
        sectors = eligible.get("sector", [])
        sectors = [str(value).casefold() for value in sectors] if isinstance(sectors, list) else [str(sectors).casefold()]
        engineering = eligible.get("engineering", [])
        has_engineering = isinstance(engineering, list) and bool(engineering)
        if any("school" in value for value in sectors) and not has_engineering and "students" not in sectors:
            eligible = "High school students only"
        elif "students" in sectors and has_engineering:
            eligible = "College students; undergraduate engineering students eligible"
        elif "students" in sectors or "fresher" in sectors:
            eligible = "Students and freshers eligible"
        else:
            eligible = "Open to All"

    team_size = requirements.get("team_size", item.get("team_size", ""))
    min_team = requirements.get("min_team_size", item.get("min_team_size", ""))
    max_team = requirements.get("max_team_size", item.get("max_team_size", ""))

    parts = []
    if eligible:
        parts.append(str(eligible))
    if min_team and max_team:
        parts.append(f"Team: {min_team}-{max_team} members")
    elif team_size:
        parts.append(f"Team size: {team_size}")

    return "; ".join(parts) if parts else "Open to All"


def _extract_event_image(item, registration_url: str, start_date: str) -> str:
    """Prefer the event banner from Unstop's public detail page."""
    image_fields = {
        key: item.get(key)
        for key in (
            "cover_image_url", "cover_image", "banner_image_url", "banner_image",
            "thumbnail_url", "thumbnail", "thumb", "image_url", "image",
        )
    }
    image_url = extract_image_url(image_fields, "https://unstop.com")
    if image_url or not start_date:
        return image_url
    india_timezone = timezone(timedelta(hours=5, minutes=30))
    try:
        if date.fromisoformat(start_date) < datetime.now(india_timezone).date():
            return ""
    except ValueError:
        return ""

    path = urlsplit(registration_url).path
    if not path:
        return ""
    detail_url = f"https://api.unstop.com{path}"
    try:
        response = SESSION.get(detail_url, headers=EVENT_HEADERS, timeout=20)
        response.raise_for_status()
        return image_from_html(BeautifulSoup(response.text, "html.parser"), detail_url)
    except requests.RequestException as error:
        logger.debug("Could not fetch Unstop event image for %s: %s", registration_url, error)
        return ""


def _build_link(item):
    """Build the registration URL."""
    seo_url = item.get("seo_url", "")
    public_url = item.get("public_url", "")

    if public_url and str(public_url).startswith("http"):
        return public_url
    if seo_url:
        url = str(seo_url)
        if url.startswith("http"):
            return url
        return f"https://unstop.com{url if url.startswith('/') else '/' + url}"

    opp_id = item.get("id", "")
    if opp_id:
        return f"https://unstop.com/hackathon/{opp_id}"

    return "https://unstop.com/hackathons"


def fetch_hackathons(max_pages=5):
    """
    Fetch upcoming hackathons from Unstop.

    Returns:
        list[dict]: List of hackathon dictionaries with standardized fields.
    """
    all_hackathons = []
    page = 1
    successful_pages = 0

    while page <= max_pages:
        params = {
            "opportunity": "hackathons",
            "oppstatus": "open",
            "per_page": 50,
            "page": page,
        }

        try:
            logger.info(f"Fetching Unstop page {page}...")
            response = SESSION.get(
                BASE_API_URL, params=params, headers=HEADERS, timeout=30
            )
            response.raise_for_status()
            data = response.json()
            successful_pages += 1
        except requests.RequestException as e:
            logger.error(f"Failed to fetch Unstop page {page}: {e}")
            break
        except ValueError as e:
            logger.error(f"Invalid JSON from Unstop: {e}")
            break

        # Unstop nests results inside data -> data
        result_data = data.get("data", {})
        items = result_data.get("data", [])

        if not items:
            logger.info(f"No more results on Unstop page {page}.")
            break

        for item in items:
            festival = item.get("festival") if isinstance(item.get("festival"), dict) else {}
            requirements = item.get("regnRequirements") if isinstance(item.get("regnRequirements"), dict) else {}
            festival_requirements = (
                festival.get("regnRequirements")
                if isinstance(festival.get("regnRequirements"), dict)
                else {}
            )
            registration_url = _build_link(item)
            start_date = _parse_date(item.get("start_date") or festival.get("start_date"))
            end_date = _parse_date(item.get("end_date") or festival.get("end_date"))
            registration_deadline = _parse_date(
                requirements.get("end_regn_dt")
                or festival_requirements.get("end_regn_dt")
                or item.get("regn_close_date")
            )
            hackathon = {
                "Hackathon Name": item.get("title", "N/A"),
                "Platform": "Unstop",
                "Theme / Category": item.get("category", "General"),
                "Organizer": item.get("organisation", {}).get("name", "N/A")
                if isinstance(item.get("organisation"), dict)
                else str(item.get("organisation", "N/A")),
                "Prize Pool": _extract_prize(item),
                "Mode": _extract_mode(item),
                "Team Eligibility": _extract_eligibility(item),
                "Registration Link": registration_url,
                "Source URL": registration_url,
                "External Source ID": item.get("id", ""),
                "Image URL": _extract_event_image(item, registration_url, start_date),
                "Description": clean_text(item.get("description") or item.get("about") or item.get("details"))[:1000],
                "Participation Restriction": _extract_eligibility(item),
                "Location": _extract_location(item),
                "Start Date": start_date,
                "End Date": end_date,
                "Registration Deadline": registration_deadline,
                "Scraped At": datetime.utcnow().strftime("%d %b %Y %H:%M UTC"),
            }
            all_hackathons.append(hackathon)

        # Check if there are more pages
        last_page = result_data.get("last_page", 1)
        if page >= last_page:
            break
        page += 1

    logger.info(f"Fetched {len(all_hackathons)} hackathons from Unstop.")
    if successful_pages == 0:
        raise RuntimeError("Unstop returned no usable API response.")
    return all_hackathons
