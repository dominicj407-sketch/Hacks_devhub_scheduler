"""
Hack Tracker - Main Entry Point
Scrapes hackathon data from Unstop, Devfolio, Devpost, MLH & HackerEarth,
then pushes to Google Sheets with deduplication.
Designed to run as a scheduled cron job (every 3 days) on Railway.
"""

import logging
import sys
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("hack_tracker")


def run_scraper():
    """Main scraping pipeline — scrapes 5 platforms and pushes to Google Sheets."""
    logger.info("=" * 60)
    logger.info(f"🚀 Hack Tracker started at {datetime.utcnow().strftime('%d %b %Y %H:%M UTC')}")
    logger.info("Platforms: Unstop, Devfolio, Devpost, MLH, HackerEarth")
    logger.info("=" * 60)

    all_hackathons = []

    # --- 1. Scrape Unstop ---
    try:
        from src.scrapers.unstop_scraper import fetch_hackathons as fetch_unstop
        unstop_data = fetch_unstop(max_pages=5)
        all_hackathons.extend(unstop_data)
        logger.info(f"✅ Unstop: {len(unstop_data)} hackathons fetched.")
    except Exception as e:
        logger.error(f"❌ Unstop scraper failed: {e}", exc_info=True)

    # --- 2. Scrape Devfolio ---
    try:
        from src.scrapers.devfolio_scraper import fetch_hackathons as fetch_devfolio
        devfolio_data = fetch_devfolio(max_pages=5)
        all_hackathons.extend(devfolio_data)
        logger.info(f"✅ Devfolio: {len(devfolio_data)} hackathons fetched.")
    except Exception as e:
        logger.error(f"❌ Devfolio scraper failed: {e}", exc_info=True)

    # --- 3. Scrape Devpost ---
    try:
        from src.scrapers.devpost_scraper import fetch_hackathons as fetch_devpost
        devpost_data = fetch_devpost(max_pages=5)
        all_hackathons.extend(devpost_data)
        logger.info(f"✅ Devpost: {len(devpost_data)} hackathons fetched.")
    except Exception as e:
        logger.error(f"❌ Devpost scraper failed: {e}", exc_info=True)

    # --- 4. Scrape MLH ---
    try:
        from src.scrapers.mlh_scraper import fetch_hackathons as fetch_mlh
        mlh_data = fetch_mlh(max_pages=5)
        all_hackathons.extend(mlh_data)
        logger.info(f"✅ MLH: {len(mlh_data)} hackathons fetched.")
    except Exception as e:
        logger.error(f"❌ MLH scraper failed: {e}", exc_info=True)

    # --- 5. Scrape HackerEarth ---
    try:
        from src.scrapers.hackerearth_scraper import fetch_hackathons as fetch_hackerearth
        he_data = fetch_hackerearth(max_pages=5)
        all_hackathons.extend(he_data)
        logger.info(f"✅ HackerEarth: {len(he_data)} hackathons fetched.")
    except Exception as e:
        logger.error(f"❌ HackerEarth scraper failed: {e}", exc_info=True)

    # --- Summary ---
    logger.info("=" * 60)
    logger.info(f"📊 Total hackathons scraped: {len(all_hackathons)}")

    # Breakdown by platform
    from collections import Counter
    platform_counts = Counter(h.get("Platform", "Unknown") for h in all_hackathons)
    for platform, count in platform_counts.items():
        logger.info(f"   {platform}: {count}")
    logger.info("=" * 60)

    if not all_hackathons:
        logger.warning("⚠️  No hackathons were scraped from any platform. Exiting.")
        return

    # --- Push to Google Sheets ---
    try:
        from src.sheets import append_hackathons
        new_count = append_hackathons(all_hackathons)
        logger.info(f"✅ Google Sheets: {new_count} NEW hackathons added (duplicates skipped).")
    except Exception as e:
        logger.error(f"❌ Google Sheets update failed: {e}", exc_info=True)
        # Print data to stdout as fallback
        logger.info("\n📋 Scraped data (fallback output — first 10):")
        for h in all_hackathons[:10]:
            logger.info("-" * 40)
            for k, v in h.items():
                logger.info(f"  {k}: {v}")

    logger.info("=" * 60)
    logger.info("✅ Hack Tracker run complete.")
    logger.info("=" * 60)


if __name__ == "__main__":
    run_scraper()
