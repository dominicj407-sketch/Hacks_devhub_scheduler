# 🚀 Hack Tracker — Automated Hackathon Scraper for Engineering Students

Automatically scrapes **upcoming hackathon data** from **5 trusted platforms**, deduplicates entries, and appends them to a **Google Sheet** — deployed globally on **Railway** with a cron schedule (**every 3 days**).

## 🌐 Platforms Scraped

| # | Platform | Method | Typical Count |
|---|----------|--------|---------------|
| 1 | **Unstop** | REST API | ~50 |
| 2 | **Devfolio** | HTML + SSR Data | Variable |
| 3 | **Devpost** | JSON API | ~10–30 |
| 4 | **MLH** | HTML Scraping | ~50 |
| 5 | **HackerEarth** | Chrome Extension API | ~5–15 |

## 📊 Data Collected

| Field | Description |
|-------|-------------|
| Hackathon Name | Name of the hackathon |
| Platform | Source (Unstop / Devfolio / Devpost / MLH / HackerEarth) |
| Theme / Category | Hackathon theme or tracks |
| Organizer | Organization hosting the event |
| Prize Pool | Total prize amount (₹ / $) |
| **Mode** | **Online / Offline / In-Person / Hybrid** |
| Team Eligibility | Team size requirements |
| Registration Link | Direct link to register |
| Participation Restriction | Who can participate |
| Location | City or "Online" |
| Start Date | Event start date |
| End Date | Event end date |
| Registration Deadline | Last date to register |
| Scraped At | Timestamp of data collection |

---

## 🛠️ Setup Instructions

### Step 1: Create a Google Cloud Service Account

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select existing)
3. Enable **Google Sheets API** and **Google Drive API**:
   - APIs & Services → Library → Search & Enable both
4. Create a **Service Account**:
   - APIs & Services → Credentials → Create Credentials → Service Account
   - Name it `hack-tracker-bot` → Done
5. Create a JSON key:
   - Click the service account → Keys tab → Add Key → JSON
   - Download the JSON file

### Step 2: Create & Share a Google Sheet

1. Create a new Google Sheet at [sheets.google.com](https://sheets.google.com)
2. Copy the **Sheet ID** from the URL:
   ```
   https://docs.google.com/spreadsheets/d/YOUR_SHEET_ID_HERE/edit
   ```
3. **Share the sheet** with your service account email:
   - Email looks like: `hack-tracker-bot@your-project.iam.gserviceaccount.com`
   - Give **Editor** access

### Step 3: Deploy to Railway (Global Cloud)

1. **Push to GitHub:**
   ```bash
   cd Hack_Tracker
   git init
   git add .
   git commit -m "Hack Tracker: 5-platform hackathon scraper"
   git remote add origin https://github.com/YOUR_USERNAME/Hack_Tracker.git
   git push -u origin main
   ```

2. **Deploy on Railway:**
   - Go to [railway.com](https://railway.com) → New Project → Deploy from GitHub
   - Select your `Hack_Tracker` repository

3. **Set Environment Variables** on Railway dashboard → Variables:

   | Variable | Value |
   |----------|-------|
   | `GOOGLE_SHEET_ID` | Your Sheet ID from Step 2 |
   | `GOOGLE_CREDENTIALS_JSON` | Entire service account JSON as single line* |
   | `SHEET_NAME` | `Hackathons` (optional) |

   > *Convert JSON to single line:*
   > ```bash
   > cat credentials.json | python -c "import sys,json; print(json.dumps(json.load(sys.stdin)))"
   > ```

### Step 4: Verify Cron Schedule

The `railway.json` configures:
```json
{ "deploy": { "cronSchedule": "0 8 */3 * *" } }
```
This runs **every 3 days at 8:00 AM UTC**. Container spins up → scrapes → appends to sheet → shuts down.

---

## 🏃 Run Locally (Testing)

```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt

export GOOGLE_SHEET_ID="your_sheet_id"
export GOOGLE_CREDENTIALS_JSON='{"type":"service_account",...}'

python main.py
```

---

## 📁 Project Structure

```
Hack_Tracker/
├── main.py                          # Entry point — orchestrates all 5 scrapers
├── src/
│   ├── sheets.py                    # Google Sheets (auth + append + dedup)
│   └── scrapers/
│       ├── unstop_scraper.py        # Unstop API scraper
│       ├── devfolio_scraper.py      # Devfolio HTML/SSR scraper
│       ├── devpost_scraper.py       # Devpost JSON API scraper
│       ├── mlh_scraper.py           # MLH season events scraper
│       └── hackerearth_scraper.py   # HackerEarth chrome-ext API
├── Dockerfile
├── railway.json                     # Railway cron config (every 3 days)
├── requirements.txt
└── README.md
```

## 🔒 Deduplication

Every run checks for duplicates before appending:
- **By Registration Link** (primary key)
- **By Hackathon Name** (secondary key)
- Prevents re-adding the same hackathon across runs

## ⚙️ Architecture

```
┌──────────────┐     ┌──────────────┐     ┌──────────────────────┐
│   Railway     │────▶│  main.py     │────▶│   Google Sheets      │
│   Cron Job    │     │  (Pipeline)  │     │   (Append + Dedup)   │
│   Every 3 days│     └──────┬───────┘     └──────────────────────┘
└──────────────┘             │
              ┌──────────────┼──────────────┐
              │              │              │
      ┌───────▼──┐  ┌───────▼──┐  ┌───────▼────┐
      │  Unstop  │  │ Devfolio │  │  Devpost   │
      └──────────┘  └──────────┘  └────────────┘
              │              │
      ┌───────▼──┐  ┌───────▼──────┐
      │   MLH    │  │ HackerEarth  │
      └──────────┘  └──────────────┘
```

## 📄 License

MIT License — free to use and modify.
