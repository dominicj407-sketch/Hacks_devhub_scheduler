# Hackathon Tracker

Collects upcoming hackathons for undergraduate engineering students and refreshes a Google Sheet. The scheduled sources are Unstop, Devfolio, Devpost, Major League Hacking (MLH), and HackerEarth. Each is an established event platform with a first-party API or listing page.

## What gets added

The `Hackathons` worksheet uses this import schema:

| Column | Meaning |
| --- | --- |
| Name | Published event name |
| Registration URL | First-party event or registration page |
| Start Date | Event start date, `YYYY-MM-DD` |
| End Date | Event end date, `YYYY-MM-DD` |
| Registration Deadline | Last known registration date, `YYYY-MM-DD` |
| Description | Event summary when provided by its source |
| Location | Published location or online mode |
| Mode | Online, in-person, or hybrid when known |
| Domains | Themes or event tracks |
| Organizer | Event organizer when provided by its source |
| Eligibility | Published participant restrictions |
| Team Size | Team size when provided by the source |
| Prize Details | Prize pool or prize summary |
| Source URL | First-party event page |
| External Source ID | Source event ID or stable event slug |
| Image URL | Public event banner, cover, or thumbnail URL |
| Platform | Source platform |
| Scraped At | UTC timestamp of the latest source update |

The first four headers are required. Dates use ISO format when the source provides enough information to parse them. An event without a verifiable start date is omitted because the job cannot confirm that it is upcoming. No image is invented when a source has none; its `Image URL` cell stays blank.

## Upcoming-event and duplicate rules

- The event must have a name, an event-specific registration URL verified either on a trusted platform or from that platform's published event listing, and a parseable future start date.
- Date-only event dates are compared with India local date. Listings without a parseable start date are excluded rather than guessed.
- Events with an expired registration deadline, a past end date, or a published rule excluding undergraduate students are omitted.
- Duplicate links, source IDs, and matching event names with the same start date and location are merged. Fresh non-empty fields update the stored row.
- Existing upcoming events are retained when one platform temporarily fails. Expired and obvious test/sample listings are removed during the daily sheet cleanup.
- Sheet values are written as raw text. This avoids interpreting scraped text as a spreadsheet formula.

The schedule guard is stored in a separate `_Scheduler` worksheet. It records the last successful complete scrape and enforces a 23-hour minimum between full scrapes, leaving a small margin for the once-daily launch time. Railway runs the job daily at 17:00 Asia/Kolkata (11:30 UTC). If a run is skipped because a successful scrape happened less than 23 hours earlier, the job still removes expired events and placeholder listings from the sheet. A partial run updates available event data, logs the failed source, and exits with an error so Railway reports the failure and retries the next day. If every source fails, the event worksheet is left untouched.

The Google Sheet is the persistent scheduled output. To use an Excel workbook, import the first `Hackathons` tab from `hackathons_import_template.xlsx`, or download the populated Google Sheet as Microsoft Excel (`.xlsx`).

## Run locally

1. Create a Google Cloud service account and enable the Google Sheets API and Google Drive API.
2. Share the target spreadsheet with the service account email as an editor.
3. Copy `.env.example` to `.env` and set `GOOGLE_SHEET_ID` plus `GOOGLE_CREDENTIALS_JSON`. `GOOGLE_CREDENTIALS_FILE` may be used instead of the JSON environment variable.
4. Install and run:

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Set `FORCE_SCRAPE_ONCE=true` to bypass the 23-hour interval for one run. Reset it to `false` afterward.

## Railway deployment

Deploy this repository as a Railway cron service. `.railway/railway.ts` configures the Docker build, start command, and cron schedule. Add these variables in Railway:

| Variable | Value |
| --- | --- |
| `GOOGLE_SHEET_ID` | ID from the Google Sheets URL |
| `GOOGLE_CREDENTIALS_JSON` | Service account JSON on one line |
| `SHEET_NAME` | Optional worksheet name, default `Hackathons` |

Railway runs the script daily at 17:00 Asia/Kolkata (11:30 UTC). The Google Sheet state prevents duplicate full scrapes within 23 hours, leaving enough margin for each daily run. A skipped run only cleans expired and placeholder rows. The Railway schedule is configured in UTC, and Railway requires the process to exit when each run finishes.

## Source and data limitations

Sources can change their public APIs and page markup. A missing field remains blank, and events with unknown dates are excluded rather than guessed. Images are recorded as publicly accessible image URLs; this job does not copy image files into Google Drive. If all sources are temporarily unavailable, Railway records a failed run and the next daily guard retries.

## License

MIT. See `LICENSE`.
