"""Fetch open and upcoming hackathons from Devfolio's official explorer."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from bs4 import BeautifulSoup

from src.scrapers.common import (
    create_session,
    extract_image_url,
    image_from_html,
    parse_date,
)

logger = logging.getLogger(__name__)
SESSION = create_session()

DEVFOLIO_EXPLORE_URL = "https://devfolio.co/explore"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _parse_timestamp(value, event_timezone: str = "UTC") -> str:
    """Convert Devfolio timestamps to ISO dates in each event's local timezone."""
    if value in (None, ""):
        return ""
    try:
        local_zone = ZoneInfo(str(event_timezone))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        local_zone = timezone.utc

    if isinstance(value, (int, float)):
        try:
            timestamp = value / 1000 if value > 1_000_000_000_000 else value
            moment = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return ""
    else:
        text = str(value).strip()
        if len(text) == 10:
            return parse_date(text)
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return parse_date(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=local_zone)

    return moment.astimezone(local_zone).date().isoformat()


def _extract_items(html_text: str) -> list[dict]:
    """Read the explorer's server-rendered open/upcoming query data."""
    soup = BeautifulSoup(html_text, "html.parser")
    script = soup.find("script", id="__NEXT_DATA__")
    if not script or not script.string:
        return []
    try:
        props = json.loads(script.string).get("props", {}).get("pageProps", {})
    except json.JSONDecodeError:
        logger.warning("Could not decode Devfolio explorer __NEXT_DATA__.")
        return []

    items: list[dict] = []
    for key in ("open_hackathons", "upcoming_hackathons"):
        values = props.get(key)
        if isinstance(values, list):
            items.extend(item for item in values if isinstance(item, dict))

    dehydrated = props.get("dehydratedState", {})
    for query in dehydrated.get("queries", []) if isinstance(dehydrated, dict) else []:
        data = query.get("state", {}).get("data", {}) if isinstance(query, dict) else {}
        if isinstance(data, dict):
            for key in ("open_hackathons", "upcoming_hackathons"):
                values = data.get(key)
                if isinstance(values, list):
                    items.extend(item for item in values if isinstance(item, dict))
            # Older explorer payloads used a single list.
            if not any(isinstance(data.get(key), list) for key in ("open_hackathons", "upcoming_hackathons")):
                for key in ("hackathons", "results"):
                    values = data.get(key)
                    if isinstance(values, list):
                        items.extend(item for item in values if isinstance(item, dict))
                        break
        elif isinstance(data, list):
            items.extend(item for item in data if isinstance(item, dict))

    unique: dict[str, dict] = {}
    for item in items:
        key = str(item.get("uuid") or item.get("slug") or item.get("name") or "").strip()
        if key:
            unique[key] = item
    return list(unique.values())


def _page_image_and_description(event_url: str) -> tuple[str, str]:
    """Read the official event page's banner and summary when the API omits them."""
    try:
        response = SESSION.get(event_url, headers=HEADERS, timeout=20)
        response.raise_for_status()
    except requests.RequestException as error:
        logger.debug("Could not fetch Devfolio event page %s: %s", event_url, error)
        return "", ""

    soup = BeautifulSoup(response.text, "html.parser")
    image = image_from_html(soup, event_url)
    description_tag = (
        soup.find("meta", attrs={"name": "description"})
        or soup.find("meta", attrs={"property": "og:description"})
    )
    description = description_tag.get("content", "").strip() if description_tag else ""
    return image, description


def _themes(item: dict) -> str:
    values = item.get("themes") or item.get("tags") or []
    result = []
    for value in values if isinstance(values, list) else [values]:
        if isinstance(value, dict):
            value = value.get("theme", value)
            value = value.get("name", "") if isinstance(value, dict) else value
        if value:
            result.append(str(value))
    return ", ".join(dict.fromkeys(result)) or "Open Theme"


def _normalize_item(item: dict) -> dict:
    settings = item.get("settings") if isinstance(item.get("settings"), dict) else {}
    slug = str(item.get("slug") or item.get("hackathon_slug") or "").strip()
    if not slug:
        return {}

    event_url = f"https://{slug}.devfolio.co/"
    external_apply = settings.get("external_apply_url")
    registration_url = external_apply if isinstance(external_apply, str) and external_apply.startswith("http") else event_url
    event_timezone = item.get("timezone") or "UTC"

    image = extract_image_url(settings) or extract_image_url(item)
    description = str(item.get("description") or item.get("about") or "").strip()
    if not image or not description:
        page_image, page_description = _page_image_and_description(event_url)
        image = image or page_image
        description = description or page_description

    is_online = item.get("is_online", True)
    location = str(item.get("location") or settings.get("location") or "").strip()
    if is_online:
        mode, location = "Online", "Online"
    elif "hybrid" in location.casefold():
        mode = "Hybrid"
    else:
        mode = "In Person"
        location = location or "In Person"

    min_team = item.get("min_team_size") or settings.get("min_team_size")
    max_team = item.get("max_team_size") or settings.get("max_team_size")
    team_size = f"{min_team}-{max_team}" if min_team and max_team else ""

    return {
        "Hackathon Name": item.get("name") or item.get("title") or "",
        "Platform": "Devfolio",
        "Theme / Category": _themes(item),
        "Organizer": item.get("organizer_name") or item.get("org_name") or "",
        "Prize Pool": item.get("prize_amount") or item.get("total_prize") or "",
        "Mode": mode,
        "Team Size": team_size,
        "Registration Link": registration_url,
        "Source URL": event_url,
        "External Source ID": item.get("uuid") or slug,
        "Image URL": image,
        "Description": description,
        "Participation Restriction": item.get("eligibility") or settings.get("eligibility") or "Open to All",
        "Location": location,
        "Start Date": _parse_timestamp(item.get("starts_at") or item.get("start_date"), event_timezone),
        "End Date": _parse_timestamp(item.get("ends_at") or item.get("end_date"), event_timezone),
        "Registration Deadline": _parse_timestamp(
            settings.get("reg_ends_at")
            or item.get("application_closing_date")
            or item.get("reg_deadline"),
            event_timezone,
        ),
        "Scraped At": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }


def fetch_hackathons(max_pages: int = 1) -> list[dict]:
    """Fetch date-rich open/upcoming events from Devfolio's official explorer."""
    del max_pages  # The current explorer hydrates its open and upcoming lists in one page.
    try:
        response = SESSION.get(DEVFOLIO_EXPLORE_URL, headers=HEADERS, timeout=30)
        response.raise_for_status()
    except requests.RequestException as error:
        logger.error("Devfolio explorer request failed: %s", error)
        raise RuntimeError("Devfolio explorer could not be fetched.") from error

    items = _extract_items(response.text)
    events = [_normalize_item(item) for item in items]
    events = [event for event in events if event.get("Hackathon Name") and event.get("Registration Link")]
    if not events:
        logger.warning("Devfolio explorer loaded but contained no parsable open/upcoming events.")
    logger.info("Fetched %d open/upcoming hackathons from Devfolio.", len(events))
    return events
