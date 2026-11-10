"""Full integration test of all scrapers."""
import logging, sys
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", handlers=[logging.StreamHandler(sys.stdout)])

from collections import Counter

all_data = []

# 1. Unstop
print("\n" + "="*60 + "\n  UNSTOP\n" + "="*60)
from src.scrapers.unstop_scraper import fetch_hackathons as f1
d = f1(max_pages=1)
print(f"  Count: {len(d)}")
if d:
    h = d[0]
    for k, v in h.items(): print(f"  {k}: {v}")
all_data.extend(d)

# 2. Devfolio
print("\n" + "="*60 + "\n  DEVFOLIO\n" + "="*60)
from src.scrapers.devfolio_scraper import fetch_hackathons as f2
d = f2(max_pages=1)
print(f"  Count: {len(d)}")
if d:
    h = d[0]
    for k, v in h.items(): print(f"  {k}: {v}")
all_data.extend(d)

# 3. Devpost
print("\n" + "="*60 + "\n  DEVPOST\n" + "="*60)
from src.scrapers.devpost_scraper import fetch_hackathons as f3
d = f3(max_pages=1)
print(f"  Count: {len(d)}")
if d:
    h = d[0]
    for k, v in h.items(): print(f"  {k}: {v}")
all_data.extend(d)

# 4. MLH
print("\n" + "="*60 + "\n  MLH\n" + "="*60)
from src.scrapers.mlh_scraper import fetch_hackathons as f4
d = f4(max_pages=1)
print(f"  Count: {len(d)}")
if d:
    h = d[0]
    for k, v in h.items(): print(f"  {k}: {v}")
all_data.extend(d)

# 5. HackerEarth
print("\n" + "="*60 + "\n  HACKEREARTH\n" + "="*60)
from src.scrapers.hackerearth_scraper import fetch_hackathons as f5
d = f5(max_pages=1)
print(f"  Count: {len(d)}")
if d:
    h = d[0]
    for k, v in h.items(): print(f"  {k}: {v}")
all_data.extend(d)

# Summary
print("\n" + "="*60 + "\n  SUMMARY\n" + "="*60)
print(f"  Total: {len(all_data)} hackathons")
counts = Counter(h.get("Platform", "?") for h in all_data)
for p, c in counts.items():
    print(f"    {p}: {c}")

# Check all entries have Mode field
modes = Counter(h.get("Mode", "MISSING") for h in all_data)
print(f"\n  Mode breakdown: {dict(modes)}")
