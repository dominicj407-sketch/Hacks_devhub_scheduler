"""
Google Sheets integration module.
Handles authentication, appending data, and deduplication.
"""

import gspread
from google.oauth2.service_account import Credentials
import json
import os
import logging

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Standard column headers for the sheet (with Mode column)
COLUMN_HEADERS = [
    "Hackathon Name",
    "Platform",
    "Theme / Category",
    "Organizer",
    "Prize Pool",
    "Mode",
    "Team Eligibility",
    "Registration Link",
    "Participation Restriction",
    "Location",
    "Start Date",
    "End Date",
    "Registration Deadline",
    "Scraped At",
]


def _get_credentials():
    """Load Google service account credentials from environment."""
    creds_json = os.environ.get("GOOGLE_CREDENTIALS_JSON", "")

    if not creds_json:
        # Try loading from a file path
        creds_file = os.environ.get("GOOGLE_CREDENTIALS_FILE", "credentials.json")
        if os.path.exists(creds_file):
            with open(creds_file, "r") as f:
                creds_info = json.load(f)
        else:
            raise ValueError(
                "No Google credentials found. Set GOOGLE_CREDENTIALS_JSON env var "
                "or provide a credentials.json file."
            )
    else:
        creds_info = json.loads(creds_json)

    credentials = Credentials.from_service_account_info(creds_info, scopes=SCOPES)
    return credentials


def _get_or_create_sheet(client, sheet_id, sheet_name):
    """Open the spreadsheet and get/create the target worksheet."""
    spreadsheet = client.open_by_key(sheet_id)

    try:
        worksheet = spreadsheet.worksheet(sheet_name)
    except gspread.WorksheetNotFound:
        logger.info(f"Worksheet '{sheet_name}' not found. Creating it...")
        worksheet = spreadsheet.add_worksheet(
            title=sheet_name, rows=1000, cols=len(COLUMN_HEADERS)
        )

    # Ensure headers exist
    existing_values = worksheet.get_all_values()
    if not existing_values or existing_values[0] != COLUMN_HEADERS:
        if not existing_values:
            worksheet.append_row(COLUMN_HEADERS, value_input_option="RAW")
            logger.info("Added column headers to sheet.")
        elif existing_values[0] != COLUMN_HEADERS:
            worksheet.update("A1", [COLUMN_HEADERS], value_input_option="RAW")
            logger.info("Updated column headers.")

    return worksheet


def _get_existing_entries(worksheet):
    """
    Get existing entries for deduplication.
    Uses a composite key of (Hackathon Name, Registration Link) to detect duplicates.
    """
    try:
        all_values = worksheet.get_all_values()
        if len(all_values) <= 1:
            return set()

        headers = all_values[0]

        # Find column indices
        try:
            name_idx = headers.index("Hackathon Name")
        except ValueError:
            name_idx = 0

        try:
            link_idx = headers.index("Registration Link")
        except ValueError:
            link_idx = -1

        existing = set()
        for row in all_values[1:]:
            # Create composite key for stronger deduplication
            name = row[name_idx].strip().lower() if len(row) > name_idx else ""
            link = row[link_idx].strip().lower() if link_idx >= 0 and len(row) > link_idx else ""

            if link:
                existing.add(link)  # Primary dedup: by URL
            if name:
                existing.add(name)  # Secondary dedup: by name

        return existing
    except Exception as e:
        logger.warning(f"Error fetching existing entries: {e}")
        return set()


def append_hackathons(hackathons):
    """
    Append hackathon data to Google Sheets, skipping duplicates.
    Deduplicates by both registration link AND hackathon name.

    Args:
        hackathons: List of hackathon dictionaries.

    Returns:
        int: Number of new hackathons added.
    """
    sheet_id = os.environ.get("GOOGLE_SHEET_ID", "")
    sheet_name = os.environ.get("SHEET_NAME", "Hackathons")

    if not sheet_id:
        raise ValueError("GOOGLE_SHEET_ID environment variable is not set.")

    # Authenticate
    creds = _get_credentials()
    client = gspread.authorize(creds)
    logger.info("Authenticated with Google Sheets.")

    # Get worksheet
    worksheet = _get_or_create_sheet(client, sheet_id, sheet_name)

    # Get existing entries for deduplication
    existing = _get_existing_entries(worksheet)
    logger.info(f"Found {len(existing)} existing dedup keys in sheet.")

    # Filter out duplicates
    new_hackathons = []
    for h in hackathons:
        link = str(h.get("Registration Link", "")).strip().lower()
        name = str(h.get("Hackathon Name", "")).strip().lower()

        # Skip if link OR name already exists
        if link and link in existing:
            continue
        if name and name in existing:
            continue

        new_hackathons.append(h)

        # Add to seen set to prevent intra-batch duplicates too
        if link:
            existing.add(link)
        if name:
            existing.add(name)

    if not new_hackathons:
        logger.info("No new hackathons to add (all duplicates).")
        return 0

    # Prepare rows
    rows = []
    for h in new_hackathons:
        row = [str(h.get(col, "N/A")) for col in COLUMN_HEADERS]
        rows.append(row)

    # Batch append (max 500 at a time to avoid API limits)
    batch_size = 500
    total_added = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        worksheet.append_rows(batch, value_input_option="USER_ENTERED")
        total_added += len(batch)
        logger.info(f"Appended batch of {len(batch)} rows (total: {total_added})")

    logger.info(f"✅ Appended {total_added} new hackathons to Google Sheets.")
    return total_added
