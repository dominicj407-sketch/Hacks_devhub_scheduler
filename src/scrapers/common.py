"""Shared normalization, date, image, eligibility, and trust checks."""

from __future__ import annotations

import html
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


SHEET_HEADERS = [
    "Name",
    "Registration URL",
    "Start Date",
    "End Date",
    "Registration Deadline",
    "Description",
    "Location",
    "Mode",
    "Domains",
    "Organizer",
    "Eligibility",
    "Team Size",
    "Prize Details",
    "Source URL",
    "External Source ID",
    "Image URL",
    "Platform",
    "Scraped At",
]

HEADER_ALIASES = {
    "name": "Name",
    "hackathon name": "Name",
    "title": "Name",
    "registration url": "Registration URL",
    "registration link": "Registration URL",
    "url": "Registration URL",
    "start date": "Start Date",
    "end date": "End Date",
    "registration deadline": "Registration Deadline",
    "deadline": "Registration Deadline",
    "description": "Description",
    "location": "Location",
    "mode": "Mode",
    "domains": "Domains",
    "theme / category": "Domains",
    "theme/category": "Domains",
    "organizer": "Organizer",
    "eligibility": "Eligibility",
    "participation restriction": "Eligibility",
    "team eligibility": "Team Eligibility",
    "team size": "Team Size",
    "prize details": "Prize Details",
    "prize pool": "Prize Details",
    "source url": "Source URL",
    "external source id": "External Source ID",
    "image url": "Image URL",
    "image": "Image URL",
    "platform": "Platform",
    "scraped at": "Scraped At",
}

TRUSTED_DOMAINS = (
    "unstop.com",
    "devfolio.co",
    "devpost.com",
)

PLACEHOLDERS = {
    "n/a", "na", "not specified", "check event page", "tba", "unknown",
    "none", "null", "not available", "open theme",
}

PLACEHOLDER_EVENT_PREFIXES = {"test", "sample", "demo", "example", "dummy", "placeholder", "qa"}

IMAGE_KEYS = (
    "cover_image_url", "cover_image", "banner_image_url", "banner_image",
    "featured_cover_img_v2", "featured_cover_img", "thumbnail_url", "thumbnail",
    "thumb", "image_url", "image", "logo_url", "logo", "cover", "banner",
)


def create_session() -> requests.Session:
    """Build a small GET-only retrying session for transient platform failures."""
    retry = Retry(
        total=3,
        connect=3,
        read=2,
        status=3,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def clean_text(value) -> str:
    """Return readable text and turn common scraper placeholders into blanks."""
    if value is None or isinstance(value, (dict, list, tuple)):
        return ""
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(value)))
    text = re.sub(r"\s+", " ", text).strip()
    if text.casefold() in PLACEHOLDERS:
        return ""
    return text


def parse_date(value) -> str:
    """Parse a date or timestamp and return an ISO date, or an empty string."""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        try:
            seconds = value / 1000 if value > 1_000_000_000_000 else value
            return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return ""

    text = clean_text(value)
    if not text:
        return ""
    text = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", text, flags=re.IGNORECASE)
    text = text.replace("Z", "+00:00") if text.endswith("Z") else text

    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError:
        pass

    formats = (
        "%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d",
        "%d %b %Y", "%d %B %Y", "%d-%m-%Y", "%d/%m/%Y",
        "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def parse_date_range(value) -> tuple[str, str]:
    """Parse common event date ranges, including abbreviated day ranges."""
    text = clean_text(value)
    if not text:
        return "", ""
    text = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", text, flags=re.IGNORECASE)
    parts = re.split(r"\s+(?:-|–|—)\s+", text, maxsplit=1)
    if len(parts) != 2:
        single = parse_date(text)
        return single, single

    start_text, end_text = (part.strip() for part in parts)
    year_match = re.search(r"\b(20\d{2})\b", end_text) or re.search(r"\b(20\d{2})\b", start_text)
    year = year_match.group(1) if year_match else ""

    if year and not re.search(r"\b20\d{2}\b", start_text):
        start_text = f"{start_text}, {year}"
    if year and not re.search(r"\b20\d{2}\b", end_text):
        end_text = f"{end_text}, {year}"

    month_match = re.search(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b", start_text, re.IGNORECASE)
    if month_match and re.match(r"^\d{1,2}(?:,|\s|$)", end_text):
        end_text = f"{month_match.group(1)} {end_text}"

    return parse_date(start_text), parse_date(end_text)


def canonicalize_url(value) -> str:
    """Normalize an event URL for display and duplicate matching."""
    text = clean_text(value)
    if not text:
        return ""
    if text.startswith("//"):
        text = "https:" + text
    if not re.match(r"^https?://", text, re.IGNORECASE):
        return ""
    try:
        parts = urlsplit(text)
        hostname = (parts.hostname or "").lower().rstrip(".")
        if not hostname:
            return ""
        port = parts.port
        netloc = hostname if port is None or port == 443 else f"{hostname}:{port}"
        path = re.sub(r"/{2,}", "/", parts.path or "/")
        if path != "/":
            path = path.rstrip("/")
        query = [(key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True)
                 if not key.lower().startswith("utm_") and key.lower() not in {"ref", "source", "fbclid", "gclid"}]
        return urlunsplit(("https", netloc, path, urlencode(query, doseq=True), ""))
    except ValueError:
        return ""


def is_trusted_source_url(value) -> bool:
    """Accept URLs hosted by one of the known first-party platforms."""
    url = canonicalize_url(value)
    if not url:
        return False
    parts = urlsplit(url)
    host = parts.hostname or ""
    return any(host == domain or host.endswith("." + domain) for domain in TRUSTED_DOMAINS)


def is_trusted_event_url(value) -> bool:
    """Accept event-specific pages, excluding generic listing pages."""
    url = canonicalize_url(value)
    if not url or not is_trusted_source_url(url):
        return False
    parts = urlsplit(url)
    host = parts.hostname or ""
    path = parts.path.rstrip("/").casefold()
    listing_paths = {
        "", "/", "/hackathons", "/hackathons/open", "/hackathons/upcoming",
        "/challenges/hackathon", "/challenges/hackathon/", "/events",
        "/events/", "/seasons", "/seasons/current/events",
    }
    if path in listing_paths:
        if host.endswith(".devpost.com") and host not in {"www.devpost.com", "api.devpost.com"}:
            return True
        # Each Devfolio event is hosted at its own official *.devfolio.co root URL.
        if host.endswith(".devfolio.co") and host not in {"www.devfolio.co"}:
            return True
        return False
    return True


def is_placeholder_event(event: dict) -> bool:
    """Reject obvious test, sample, and demo listings from trusted platforms."""
    name = clean_text(event.get("Name", ""))
    if not name:
        return False

    # Split CamelCase too, so titles like TestSubmissionHackathon are rejected.
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    words = re.findall(r"[a-z0-9]+", separated.casefold())
    if words and words[0] in PLACEHOLDER_EVENT_PREFIXES:
        return True

    # Also handle all-lowercase or all-uppercase compound placeholder names.
    compact = re.sub(r"[^a-z0-9]+", "", name.casefold())
    return any(
        compact.startswith(prefix + suffix)
        for prefix in PLACEHOLDER_EVENT_PREFIXES
        for suffix in ("submission", "hackathon", "event", "challenge")
    )


def is_verified_registration(event: dict) -> bool:
    """Accept a first-party event page or a registration link sourced from one."""
    registration_url = canonicalize_url(event.get("Registration URL", ""))
    source_url = canonicalize_url(event.get("Source URL", ""))
    if is_trusted_event_url(registration_url):
        return True
    return bool(registration_url and source_url and registration_url != source_url
                and is_trusted_source_url(source_url))


def extract_image_url(value, base_url: str = "") -> str:
    """Find a first-party listing image URL in nested API data."""
    if isinstance(value, dict):
        for key in IMAGE_KEYS:
            if key in value:
                found = extract_image_url(value[key], base_url)
                if found:
                    return found
        for child in value.values():
            if isinstance(child, (dict, list)):
                found = extract_image_url(child, base_url)
                if found:
                    return found
        return ""
    if isinstance(value, (list, tuple)):
        for child in value:
            found = extract_image_url(child, base_url)
            if found:
                return found
        return ""
    text = clean_text(value)
    if not text:
        return ""
    text = text.split(",", 1)[0].strip().split(" ", 1)[0]
    if text.startswith("//"):
        text = "https:" + text
    elif base_url and text.startswith("/"):
        text = urljoin(base_url, text)
    if not re.match(r"^https?://", text, re.IGNORECASE):
        return ""
    return text


def image_from_html(node, base_url: str) -> str:
    """Read a card image or social preview from a BeautifulSoup node."""
    if node is None:
        return ""
    for selector in ("meta[property='og:image']", "meta[name='twitter:image']"):
        tag = node.select_one(selector) if hasattr(node, "select_one") else None
        if tag:
            found = extract_image_url(tag.get("content", ""), base_url)
            if found:
                return found
    tags = node.find_all("img") if hasattr(node, "find_all") else []
    for tag in tags:
        for attr in ("data-src", "data-lazy-src", "data-original", "src", "srcset"):
            found = extract_image_url(tag.get(attr, ""), base_url)
            if found:
                return found
    return ""


def _first(record: dict, *keys):
    for key in keys:
        value = record.get(key)
        if value not in (None, "", [], {}):
            return value
    return ""


def normalize_event(record: dict, platform: str = "") -> dict:
    """Map legacy scraper keys to the stable import schema."""
    platform_name = clean_text(platform or _first(record, "Platform", "platform"))
    registration_url = canonicalize_url(_first(
        record, "Registration URL", "Registration Link", "registration_url", "url", "public_url"
    ))
    source_url = canonicalize_url(_first(record, "Source URL", "source_url")) or registration_url
    team_size = _first(record, "Team Size", "team_size")
    if not team_size:
        old_team = clean_text(_first(record, "Team Eligibility", "team_eligibility"))
        if re.search(r"\bteam\b|\b\d+\s*[-–to]+\s*\d+\b", old_team, re.IGNORECASE):
            team_size = old_team

    eligibility = _first(
        record, "Eligibility", "Participation Restriction", "eligibility", "eligibility_requirement_label",
        "Team Eligibility", "team_eligibility"
    )
    domains = _first(record, "Domains", "Theme / Category", "themes", "tags", "category")
    if isinstance(domains, list):
        domains = ", ".join(clean_text(item.get("name", "") if isinstance(item, dict) else item) for item in domains)

    scraped_at = clean_text(_first(record, "Scraped At", "scraped_at"))
    if not scraped_at:
        scraped_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    return {
        "Name": clean_text(_first(record, "Name", "Hackathon Name", "Title", "name", "title")),
        "Registration URL": registration_url,
        "Start Date": parse_date(_first(record, "Start Date", "start_date", "starts_at", "start_tz")),
        "End Date": parse_date(_first(record, "End Date", "end_date", "ends_at", "end_tz")),
        "Registration Deadline": parse_date(_first(
            record, "Registration Deadline", "registration_deadline", "deadline", "submission_deadline", "reg_deadline"
        )),
        "Description": clean_text(_first(record, "Description", "description", "summary")),
        "Location": clean_text(_first(record, "Location", "location", "venue")),
        "Mode": clean_text(_first(record, "Mode", "mode")),
        "Domains": clean_text(domains),
        "Organizer": clean_text(_first(record, "Organizer", "organization_name", "org_name", "organiser")),
        "Eligibility": clean_text(eligibility),
        "Team Size": clean_text(team_size),
        "Prize Details": clean_text(_first(record, "Prize Details", "Prize Pool", "prize_details", "prize_amount")),
        "Source URL": source_url,
        "External Source ID": clean_text(_first(
            record, "External Source ID", "external_source_id", "id", "opportunity_id", "slug", "hackathon_slug"
        )),
        "Image URL": extract_image_url(_first(
            record, "Image URL", "image_url", "cover_image", "banner_image", "thumbnail", "image", "logo"
        )),
        "Platform": platform_name,
        "Scraped At": scraped_at,
    }


def is_upcoming_event(event: dict, today: date | None = None) -> bool:
    """Keep only events with a parseable future start and an open deadline."""
    # This tracker serves students on India time, while Railway runs in UTC.
    india_timezone = timezone(timedelta(hours=5, minutes=30))
    today = today or datetime.now(india_timezone).date()
    start_date = date.fromisoformat(event["Start Date"]) if event.get("Start Date") else None
    end_date = date.fromisoformat(event["End Date"]) if event.get("End Date") else None
    deadline = date.fromisoformat(event["Registration Deadline"]) if event.get("Registration Deadline") else None
    if start_date is None or start_date < today:
        return False
    if end_date is not None and end_date < start_date:
        return False
    if end_date is not None and end_date < today:
        return False
    if deadline is not None and deadline < today:
        return False
    return True


def is_student_suitable(event: dict) -> bool:
    """Reject events whose published rules explicitly exclude undergraduate students."""
    text = clean_text(event.get("Eligibility", "")).casefold()
    undergrad_is_explicit = re.search(
        r"\b(?:undergraduates?|bachelor'?s?|college students?|university students?|"
        r"first[- ]year|second[- ]year|third[- ]year|fourth[- ]year)\b",
        text,
    )
    if undergrad_is_explicit:
        return True
    if re.search(r"\b(?:high[- ]school|school) students? only\b", text):
        return False
    if re.search(
        r"\b(?:graduate|postgraduate|post-graduate|doctoral|ph\.?d|master'?s|mba)"
        r" students?(?: only)?\b",
        text,
    ):
        return False
    if re.search(r"\b(?:working professionals?|employees?|faculty|teachers?) only\b", text):
        return False
    if re.search(r"\bprofessionals? only\b", text):
        return False
    return True


def duplicate_keys(event: dict) -> set[tuple[str, ...]]:
    """Build conservative keys that do not drop same-name events without dates."""
    keys: set[tuple[str, ...]] = set()
    value = canonicalize_url(event.get("Registration URL", ""))
    if value:
        keys.add(("url", value))
    platform = clean_text(event.get("Platform", "")).casefold()
    external_id = clean_text(event.get("External Source ID", "")).casefold()
    if platform and external_id:
        keys.add(("id", platform, external_id))
    name = unicodedata.normalize("NFKD", clean_text(event.get("Name", "")).casefold())
    name = "".join(char for char in name if not unicodedata.combining(char))
    name = re.sub(r"[^a-z0-9]+", " ", name).strip()
    start = parse_date(event.get("Start Date", ""))
    if len(name) >= 5 and start:
        location = unicodedata.normalize("NFKD", clean_text(event.get("Location", "")).casefold())
        location = "".join(char for char in location if not unicodedata.combining(char))
        location = re.sub(r"[^a-z0-9]+", " ", location).strip()
        keys.add(("event", name, start, location))
    return keys
