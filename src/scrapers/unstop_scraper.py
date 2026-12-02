"""
Unstop (formerly Dare2Compete) hackathon scraper.
Uses Unstop's public search API to fetch upcoming hackathons.
"""

import requests
import logging
from datetime import datetime
from src.scrapers.common import create_session, extract_image_url, parse_date as parse_iso_date

logger = logging.getLogger(__name__)
SESSION = create_session()

BASE_API_URL = "https://unstop.com/api/public/opportunity/search-result"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://unstop.com/hackathons",
}


def _parse_date(date_str):
    """Parse date string from Unstop API into a readable format."""
    if not date_str:
        return "N/A"
    if isinstance(date_str, (int, float)):
        return parse_iso_date(date_str)
    try:
        s = str(date_str).strip()
        # Unstop dates can come in multiple formats, including ISO with timezone
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
            "%d %b %Y",
            "%d-%m-%Y",
        ):
            try:
                return datetime.strptime(s, fmt).strftime("%d %b %Y")
            except ValueError:
                continue
        # If nothing matched, try stripping timezone suffix like +05:30
        if "+" in s or s.endswith("Z"):
            clean = s.split("+")[0].split("Z")[0].strip()
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d"):
                try:
                    return datetime.strptime(clean, fmt).strftime("%d %b %Y")
                except ValueError:
                    continue
        return s
    except Exception:
        return str(date_str)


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
    festival_type = item.get("festival_type", "")
    location = item.get("location", "")
    city = item.get("city", "")

    all_text = " ".join(str(x).lower() for x in [festival_type, location, city] if x)

    if "hybrid" in all_text:
        return "Hybrid"
    if "online" in all_text or "virtual" in all_text:
        return "Online"
    if "offline" in all_text or (city and str(city).strip()):
        return "Offline"
    return "Online"


def _extract_location(item):
    """Extract human-readable location string."""
    festival_type = item.get("festival_type", "")
    location = item.get("location", "")
    city = item.get("city", "")
    region = item.get("region", "")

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
    eligible = item.get("eligible", "")
    team_size = item.get("team_size", "")
    min_team = item.get("min_team_size", "")
    max_team = item.get("max_team_size", "")

    parts = []
    if eligible:
        parts.append(str(eligible))
    if min_team and max_team:
        parts.append(f"Team: {min_team}-{max_team} members")
    elif team_size:
        parts.append(f"Team size: {team_size}")

    return "; ".join(parts) if parts else "Open to All"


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
                "Registration Link": _build_link(item),
                "Source URL": _build_link(item),
                "External Source ID": item.get("id", ""),
                "Image URL": extract_image_url(item, "https://unstop.com"),
                "Description": item.get("description", item.get("about", "")),
                "Participation Restriction": item.get("eligibility", "Open to All"),
                "Location": _extract_location(item),
                "Start Date": _parse_date(item.get("start_date", "")),
                "End Date": _parse_date(item.get("end_date", "")),
                "Registration Deadline": _parse_date(
                    item.get("regnRequirements", {}).get("end_regn_dt", "")
                    if isinstance(item.get("regnRequirements"), dict)
                    else item.get("regn_close_date", "")
                ),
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
