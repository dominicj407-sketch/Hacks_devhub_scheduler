"""Fetch upcoming student hackathons and refresh a Google Sheets tracker."""

from __future__ import annotations

import logging
import os
import sys
from collections import Counter
from datetime import datetime, timezone

from dotenv import load_dotenv

from src.scrapers.common import (
    is_placeholder_event,
    is_student_suitable,
    is_verified_registration,
    is_upcoming_event,
    normalize_event,
)

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("hack_tracker")

SCRAPERS = (
    ("Unstop", "src.scrapers.unstop_scraper", "fetch_hackathons"),
    ("Devfolio", "src.scrapers.devfolio_scraper", "fetch_hackathons"),
    ("Devpost", "src.scrapers.devpost_scraper", "fetch_hackathons"),
    ("MLH", "src.scrapers.mlh_scraper", "fetch_hackathons"),
    ("HackerEarth", "src.scrapers.hackerearth_scraper", "fetch_hackathons"),
)


def run_scraper() -> int:
    """Run every trusted source, refresh the sheet, and return a cron exit code."""
    force = os.environ.get("FORCE_SCRAPE_ONCE", "").strip().casefold() in {"1", "true", "yes"}
    try:
        from src.sheets import should_run_scrape

        if not should_run_scrape(force=force):
            try:
                from src.sheets import append_hackathons

                append_hackathons([])
            except Exception:
                logger.exception("Daily cleanup of expired or placeholder events failed.")
                return 1
            logger.info(
                "Skipping the full scrape because the previous successful run was less than 12 hours ago; "
                "expired and placeholder rows were cleaned up."
            )
            return 0
    except Exception:
        logger.exception("Could not check the persisted daily scrape schedule.")
        return 1

    now = datetime.now(timezone.utc).replace(microsecond=0)
    logger.info("Hackathon refresh started at %s", now.isoformat().replace("+00:00", "Z"))

    events = []
    excluded_events = []
    failures = []
    rejected = Counter()
    for platform, module_name, function_name in SCRAPERS:
        try:
            module = __import__(module_name, fromlist=[function_name])
            fetch = getattr(module, function_name)
            raw_events = fetch()
        except Exception as error:
            failures.append(platform)
            logger.exception("%s scraper failed: %s", platform, error)
            continue

        accepted = []
        for raw in raw_events:
            event = normalize_event(raw, platform)
            if not event["Name"] or not event["Registration URL"]:
                rejected["missing name or event URL"] += 1
                continue
            if is_placeholder_event(event):
                rejected["test, sample, or demo listing"] += 1
                continue
            if not is_verified_registration(event):
                rejected["outside trusted platform domains"] += 1
                continue
            if not is_upcoming_event(event):
                rejected["not verifiably upcoming or deadline passed"] += 1
                continue
            if not is_student_suitable(event):
                rejected["published rules exclude undergraduates"] += 1
                excluded_events.append(event)
                continue
            accepted.append(event)
        events.extend(accepted)
        logger.info("%s: %d upcoming events accepted from %d listings.", platform, len(accepted), len(raw_events))

    if rejected:
        for reason, count in rejected.items():
            logger.info("Filtered %d listings: %s.", count, reason)
    counts = Counter(event.get("Platform", "Unknown") for event in events)
    logger.info("Accepted %d events: %s", len(events), dict(counts))

    if len(failures) == len(SCRAPERS):
        logger.error("Every source failed. The sheet was not refreshed.")
        return 1

    try:
        from src.sheets import append_hackathons, mark_scrape_successful

        append_hackathons(events, excluded_events=excluded_events)
    except Exception:
        logger.exception("Google Sheets refresh failed.")
        return 1

    if failures:
        logger.error("Sheet refreshed from available sources; failed sources: %s", ", ".join(failures))
        return 1
    try:
        mark_scrape_successful()
    except Exception:
        logger.exception("Could not persist the successful scrape timestamp.")
        return 1
    logger.info("Hackathon refresh completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_scraper())
