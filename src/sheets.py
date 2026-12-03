"""Google Sheets output with safe schema migration and refreshable deduplication."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Iterable

import gspread
from google.oauth2.service_account import Credentials

from src.scrapers.common import (
    HEADER_ALIASES,
    SHEET_HEADERS,
    canonicalize_url,
    duplicate_keys,
    is_placeholder_event,
    is_student_suitable,
    is_verified_registration,
    is_upcoming_event,
    normalize_event,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_credentials():
    """Load a Google service account from an environment value or file."""
    creds_json = os.environ.get("GOOGLE_CREDENTIALS_JSON", "").strip()
    if creds_json:
        creds_info = json.loads(creds_json)
    else:
        creds_file = os.environ.get("GOOGLE_CREDENTIALS_FILE", "credentials.json")
        if not os.path.isfile(creds_file):
            raise ValueError(
                "Set GOOGLE_CREDENTIALS_JSON, or provide GOOGLE_CREDENTIALS_FILE "
                "(defaults to credentials.json)."
            )
        with open(creds_file, "r", encoding="utf-8") as stream:
            creds_info = json.load(stream)
    return Credentials.from_service_account_info(creds_info, scopes=SCOPES)


def _get_worksheet(client, sheet_id: str, sheet_name: str):
    spreadsheet = client.open_by_key(sheet_id)
    try:
        return spreadsheet.worksheet(sheet_name)
    except gspread.WorksheetNotFound:
        logger.info("Creating worksheet %r", sheet_name)
        return spreadsheet.add_worksheet(title=sheet_name, rows=1000, cols=len(SHEET_HEADERS))


def _get_schedule_worksheet(client, sheet_id: str):
    spreadsheet = client.open_by_key(sheet_id)
    try:
        return spreadsheet.worksheet("_Scheduler")
    except gspread.WorksheetNotFound:
        return spreadsheet.add_worksheet(title="_Scheduler", rows=10, cols=2)


def _get_client_and_id():
    sheet_id = os.environ.get("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id:
        raise ValueError("GOOGLE_SHEET_ID environment variable is not set.")
    credentials = _get_credentials()
    return gspread.authorize(credentials), sheet_id


def should_run_scrape(force: bool = False, interval_hours: int = 12) -> bool:
    """Use persistent sheet metadata to enforce a minimum gap between scrapes."""
    if force:
        logger.info("Scrape interval bypassed by FORCE_SCRAPE_ONCE.")
        return True
    client, sheet_id = _get_client_and_id()
    worksheet = _get_schedule_worksheet(client, sheet_id)
    values = worksheet.get("A1:B1")
    if not values or len(values[0]) < 2:
        return True
    last_value = values[0][1].strip()
    if not last_value:
        return True
    try:
        last_run = datetime.fromisoformat(last_value.replace("Z", "+00:00"))
        if last_run.tzinfo is None:
            last_run = last_run.replace(tzinfo=timezone.utc)
    except ValueError:
        logger.warning("Ignoring invalid persisted scrape timestamp %r.", last_value)
        return True

    elapsed = datetime.now(timezone.utc) - last_run.astimezone(timezone.utc)
    if elapsed < timedelta(hours=interval_hours) and elapsed >= timedelta(0):
        next_run = last_run.astimezone(timezone.utc) + timedelta(hours=interval_hours)
        logger.info("Next scrape due at %s.", next_run.isoformat().replace("+00:00", "Z"))
        return False
    return True


def mark_scrape_successful() -> None:
    """Persist the last successful full scrape for the rolling interval guard."""
    client, sheet_id = _get_client_and_id()
    worksheet = _get_schedule_worksheet(client, sheet_id)
    successful_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    worksheet.update("A1:B1", [["Last Successful Scrape UTC", successful_at]], value_input_option="RAW")


def _header_mapping(headers: list[str]) -> dict[str, int]:
    """Map recognized current or legacy header names to canonical schema names."""
    mapping: dict[str, int] = {}
    for index, header in enumerate(headers):
        normalized = " ".join(str(header).strip().casefold().split())
        canonical = HEADER_ALIASES.get(normalized)
        if canonical and canonical not in mapping:
            mapping[canonical] = index
    return mapping


def _read_existing(worksheet) -> list[dict]:
    values = worksheet.get_all_values()
    if not values or len(values) < 2:
        return []

    column_map = _header_mapping(values[0])
    if "Name" not in column_map:
        raise ValueError(
            "The existing worksheet has data but no recognized Name header. "
            "Refusing to replace it with the new schema."
        )

    entries = []
    for row in values[1:]:
        raw = {
            key: row[index] if index < len(row) else ""
            for key, index in column_map.items()
        }
        event = normalize_event(raw, raw.get("Platform", ""))
        if not event["Name"] or not event["Registration URL"]:
            continue
        if is_placeholder_event(event):
            continue
        if not is_verified_registration(event):
            continue
        if not is_upcoming_event(event) or not is_student_suitable(event):
            continue
        entries.append(event)
    return entries


def _merge_events(existing: Iterable[dict], fresh: Iterable[dict]) -> list[dict]:
    """Upsert by URL/source ID/event fingerprint; fresh non-empty fields win."""
    merged: list[dict] = []
    key_to_index: dict[tuple[str, ...], int] = {}

    for candidate in [*existing, *fresh]:
        keys = duplicate_keys(candidate)
        matching = {key_to_index[key] for key in keys if key in key_to_index}
        if not matching:
            index = len(merged)
            merged.append(dict(candidate))
        else:
            index = min(matching)
            base = dict(merged[index])
            for matched_index in sorted(matching - {index}, reverse=True):
                for field, value in merged[matched_index].items():
                    if not base.get(field) and value:
                        base[field] = value
                merged.pop(matched_index)
                for key, stored_index in list(key_to_index.items()):
                    if stored_index == matched_index:
                        key_to_index.pop(key, None)
                    elif stored_index > matched_index:
                        key_to_index[key] = stored_index - 1
                if matched_index < index:
                    index -= 1
            for field, value in candidate.items():
                if value not in (None, ""):
                    base[field] = value
            merged[index] = base
        for key in duplicate_keys(merged[index]):
            key_to_index[key] = index

    return merged


def _write_sheet(worksheet, events: list[dict]) -> None:
    """Write headers and rows together, clearing only leftover old data rows."""
    rows = [[event.get(header, "") for header in SHEET_HEADERS] for event in events]
    matrix = [SHEET_HEADERS, *rows]

    # Keep the header and data in one bounded Sheets request.
    worksheet.update("A1", matrix, value_input_option="RAW")
    # Clear leftovers before shrinking. Keep one blank data row because Sheets
    # does not allow a sheet with only its frozen header row.
    clear_from_row = len(matrix) + 1
    if worksheet.row_count >= clear_from_row:
        worksheet.batch_clear([f"A{clear_from_row}:R{worksheet.row_count}"])
    worksheet.resize(rows=max(2, len(matrix)), cols=len(SHEET_HEADERS))
    worksheet.freeze(rows=1)
    worksheet.format("A1:R1", {
        "backgroundColor": {"red": 0.137, "green": 0.231, "blue": 0.314},
        "textFormat": {
            "bold": True,
            "foregroundColor": {"red": 1, "green": 1, "blue": 1},
        },
        "horizontalAlignment": "CENTER",
        "verticalAlignment": "MIDDLE",
        "wrapStrategy": "WRAP",
    })


def append_hackathons(
    hackathons: list[dict],
    excluded_events: list[dict] | None = None,
) -> int:
    """Refresh the upcoming-events sheet, migrating legacy headers when needed."""
    sheet_name = os.environ.get("SHEET_NAME", "Hackathons").strip() or "Hackathons"
    client, sheet_id = _get_client_and_id()
    worksheet = _get_worksheet(client, sheet_id, sheet_name)

    # Do not suppress read/write errors: Railway must report failed persistence.
    existing = _read_existing(worksheet)
    excluded_keys = set()
    for raw in excluded_events or []:
        event = normalize_event(raw, raw.get("Platform", ""))
        excluded_keys.update(duplicate_keys(event))
    if excluded_keys:
        existing = [
            event for event in existing
            if not duplicate_keys(event).intersection(excluded_keys)
        ]

    fresh = []
    rejected = 0
    for raw in hackathons:
        event = normalize_event(raw, raw.get("Platform", ""))
        if not event["Name"] or not event["Registration URL"]:
            rejected += 1
            continue
        if is_placeholder_event(event):
            rejected += 1
            continue
        if not is_verified_registration(event):
            rejected += 1
            continue
        if not is_upcoming_event(event) or not is_student_suitable(event):
            rejected += 1
            continue
        fresh.append(event)

    if rejected:
        logger.info("Filtered %d records that were incomplete, expired, untrusted, or unsuitable.", rejected)
    updated = _merge_events(existing, fresh)
    _write_sheet(worksheet, updated)
    logger.info(
        "Refreshed worksheet %r with %d upcoming events (%d scanned, %d prior upcoming retained).",
        sheet_name, len(updated), len(fresh), len(existing),
    )
    return len(fresh)
