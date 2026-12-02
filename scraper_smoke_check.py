"""Optional live-source smoke check. Does not read or write Google Sheets."""

import importlib
import logging

from src.scrapers.common import is_verified_registration, normalize_event

SOURCES = (
    ("Unstop", "src.scrapers.unstop_scraper"),
    ("Devfolio", "src.scrapers.devfolio_scraper"),
    ("Devpost", "src.scrapers.devpost_scraper"),
    ("MLH", "src.scrapers.mlh_scraper"),
    ("HackerEarth", "src.scrapers.hackerearth_scraper"),
)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    failures = 0
    for platform, module_name in SOURCES:
        try:
            fetch = getattr(importlib.import_module(module_name), "fetch_hackathons")
            events = fetch(max_pages=1)
            genuine = sum(
                bool(event["Name"] and is_verified_registration(event))
                for event in (normalize_event(item, platform) for item in events)
            )
            print(f"{platform}: {len(events)} listings fetched, {genuine} with trusted event URLs")
        except Exception as error:
            failures += 1
            logging.exception("%s source failed: %s", platform, error)
    return 1 if failures == len(SOURCES) else 0


if __name__ == "__main__":
    raise SystemExit(main())
