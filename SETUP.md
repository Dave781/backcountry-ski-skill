# Setup guide

This repo is a Claude Code skill that writes a short backcountry ski report a few times a week. It ranks tours by the avalanche center's danger rating, adds the snow forecast, snowpack, road status and first-hand field reports from Facebook groups, publishes the report as a private page, can update a public web page, and texts you a summary.

It was built for the Washington Cascades and the NWAC forecast. Sections 6 and 7 cover setting it up for yourself and for another region.

## 1. How it works

| When | What runs | What it does |
|---|---|---|
| Every morning, 5:00 AM | Muse (Meta's personal AI agent, muse.ai), a scheduled task | Reads your Facebook groups (last 72 hours, read only) and appends first-hand field reports to a shared Google Sheet |
| Wed 7 PM, Thu to Sun 6 AM | Two Claude Code scheduled tasks on your Mac | Each follows `SCHEDULED-RUN.md`, steps below |
| Step 1 | `scripts/fetch_conditions.py` | Pulls the avalanche forecast, NWS snow forecast and discussions, SNOTEL snow depth, OpenSnow, trip reports, road status and the sheet's field reports into `data/<date>-conditions.md` (the digest) |
| Step 2 | Claude | Ranks tours by avalanche danger (digest section 1a), removes tours that can't be skied, and writes `reports/<date>-picks.json` |
| Step 3 | `scripts/render_report.py` | Builds `reports/<date>-weekly.html` (danger table, charts, tour list, links) |
| Step 4 | Claude | Republishes the HTML to the same private claude.ai artifact URL every run |
| Step 5 (optional) | `scripts/publish_site.sh` | Exports a public subset and deploys it to your website |
| Step 6 | Claude | Sends you a six-line iMessage with the top pick, the danger and the report link |

## 2. What is in git and what stays on your computer

| In git (shareable) | Local only (gitignored) |
|---|---|
| `SKILL.md`, `SCHEDULED-RUN.md`, `SETUP.md`, `README.md` | `.env`: API tokens and keys |
| `scripts/` | `config/profile.md`: your home, passes, experience, schedule |
| `config/zones.json`: zones, stations, tours (home is a generic city center) | `config/sources.json`: your groups, sheet ID, phone number, report URL |
| `config/sources.example.json`, `config/profile.example.md`, `.env.example` | `config/strava_history.json`: your activity history |
| `config/northwest.json`, `basemap.json`, `nwac_zones.geojson`, `tour_parking.json`, `tour_lengths.json` | `config/muse-prompt.md`: your exact Muse prompt |
| | `config/onx_zones.json`, `scripts/refresh_onx_zones.py`: the original owner's onX zone catalog (optional; the report works without it) |
| | `data/` (raw snapshots, Strava exports) and `reports/` (they carry field-report themes) |
| | `BUILD-NOTES.md`, `REFERENCE.md`, `SOURCES.md`: the original owner's build log and notes |

Before you push, run this from the repo folder. It should print nothing:

```bash
git grep -nIE '\b[2-9][0-9]{9}\b|@gmail\.com|spreadsheets/d/[A-Za-z0-9_-]{20,}|claude\.ai/artifact/[A-Za-z0-9]{10,}|TOKEN=.+' -- ':!SETUP.md'
```

## 3. The shared field reports sheet and Muse

Facebook groups are where people post same-day conditions. Claude never opens Facebook. Instead, Muse reads the groups every morning and writes what it finds to a Google Sheet, and the report reads the sheet.

### The sheet

| Tab | Written by | Holds |
|---|---|---|
| Field Reports | Muse, one row per post | Logged (MM/DD/YYYY), Zone, Route/area, Date skied, Elevation (ft), Snow/surface, Avalanche obs, Access, Post link, Group, Aspect |
| Recent by Zone | Formulas only | Rows logged in the last N days (N is in cell B2), sorted by zone |
| Daily Summary | Muse, one row per day | Date, Posts logged, Avalanche obs reported?, Summary |
| Guide | You | What each column holds, the rules for new rows, and the Zone and Group dropdown lists. This tab is Muse's contract |

Rules that keep it working:

1. Muse only appends rows at the bottom. Inserting rows under the header shifts the Recent by Zone formulas.
2. Muse skips a post whose link is already logged. The 72-hour window overlaps from day to day.
3. On a day with nothing new, Muse adds only a Daily Summary row ("No new field reports.").
4. New columns go at the right end. The reader finds columns by header name, so order changes on the left would break Muse, not the reader.
5. The weekly report uses themes only: no member names, quotes or post links leave the sheet.

### How the report reads it

`scripts/field_reports.py` (called by `fetch_conditions.py`) downloads both tabs through Google's CSV export, `https://docs.google.com/spreadsheets/d/<id>/export?format=csv&gid=<tab id>`, keeps rows logged in the last 7 days, maps each Zone to a zone id with `zone_keywords` in `config/sources.json`, skips repeated post links, and writes digest section 7. The CSV export works only while the sheet is shared as "Anyone with the link can view". If you restrict sharing, the export fails and the scheduled run reads the same tabs with the Google Sheets connector instead. Link sharing is easier but means anyone with the link can see the post links from private groups, so keep the link private.

Check it any time:

```bash
python3 scripts/field_reports.py --date 2026-12-18
```

### Setting up the sheet

1. Make a copy of an existing tracker (File > Make a copy) or create the four tabs above with the same headers.
2. Fill the Guide tab: your zone names (one per area you ski, plus Other) and your group names and links.
3. Put the sheet ID, the tab ids (`gid=` in the URL; the first tab is 0) and a `zone_keywords` map in `config/sources.json` under `field_reports_sheet`.

### Setting up Muse

1. Sign up at muse.ai and connect Facebook (Muse reads groups you are a member of) and Google Sheets.
2. In the Muse chat, paste the template below with your values. Muse turns it into a scheduled task. Change it later by chatting ("Edit in chat" on the task).
3. Keep your filled-in copy in `config/muse-prompt.md` (local only).

### Muse task prompt (template)

```
Daily backcountry ski intel for <YOUR NAME>. Run every morning at 5:00 AM <YOUR TIME ZONE>.

DESTINATION: Google Sheet "<SHEET NAME>", spreadsheetId <SHEET ID>. Follow the Guide tab in that sheet. It is authoritative for columns, zones, groups and rules. Do not create a Google Doc.

TABS
- Field Reports: one row per post. Header row 1: Logged (MM/DD/YYYY) | Zone | Route/area | Date skied | Elevation (ft) | Snow/surface | Avalanche obs | Access | Post link | Group | Aspect
- Daily Summary: one row per day. Header row 1: Date | Posts logged | Avalanche obs reported? | Summary
- Recent by Zone and Guide: formulas and the owner's guide only. Never edit, reorder, delete or write to those tabs, and never change column order or formatting on any tab.

TASK, GROUPS (read only: never post, comment, react or join anything)
Check all of these every run, posts from the last 72 hours only, using `facebook-cli groups posts --group-id <id> --sort-by NEW_POSTS --limit 20` with `--min-timestamp` set to the run time minus 72 hours (Unix seconds). Use the IDs, not names from memory:
- <Group name> (<numeric group id>)
- <Group name> (<numeric group id>)
Skip gear swap and classifieds groups. Each run, also check for any other <REGION> mountaineering or backcountry ski group I am a member of that carries first-hand field reports and is not listed. If you find one, check it too, add it to the list in this job's working notes, and message me that day naming it.

TASK, FILTER
Keep only posts with first-hand field info: trip reports, snow depth, surface conditions, avalanche observations (cracking, whumpfing, recent slides), road, gate and trailhead status, and access issues. Exclude questions, gear for sale, stoke with no conditions, old videos, and posts outside the zones below.

ZONE: write exactly one of: <ZONE NAMES FROM THE GUIDE TAB>, Other. Use Other for anywhere else in <YOUR MOUNTAIN RANGES>, and name the place in Route/area.

DEDUPLICATION
Read the Field Reports Post link column first and skip a post whose link is already there. The 72-hour window overlaps from day to day, so the same post can come up on three runs.

WRITING (append at the bottom only)
- Add new rows at the bottom of Field Reports and Daily Summary. Never insert rows under the header: the Recent by Zone tab sorts them and its formulas break when rows go in at the top.
- Only add rows. Do not edit, reorder or delete existing rows, and do not backfill blank cells in older rows.
- Field Reports columns, in order: Logged (today, MM/DD/YYYY) | Zone | Route/area | Date skied (MM/DD/YYYY or "not stated") | Elevation (ft) (or "not stated") | Snow/surface (paraphrased) | Avalanche obs (or "not stated") | Access | Post link | Group (name as listed above) | Aspect (N, NE, E, SE, S, SW, W, NW, comma-separated if several, or "not stated").
- Daily Summary columns, in order: Date | Posts logged (new Field Reports rows that day) | Avalanche obs reported? (Yes or No) | Summary (one or two sentences).
- If a run finds nothing new, add only a Daily Summary row: today's date, 0, No, "No new field reports."
- Write "not stated" instead of leaving a cell blank. Paraphrase the post, with no member names, quotes or photos.
- Use `sheets spreadsheets values append` with valueInputOption USER_ENTERED. Verify by reading the rows back.

RUN LOG
Keep a run log in this job's working notes (date, groups checked, post links included) so later runs can deduplicate.

RULES
- Report what the post says. Do not add your own guesses.
- No member names or personal details, just the post link.
- Never post, comment, react or join.
- If Google Sheets is not connected, message me that the check could not be saved and include the connect link, then stop for that day.

DELIVERY
No routine message on a successful run; the sheet is the deliverable. Message me only if a run is blocked or you added a new group.
```

## 4. How it publishes to the website

The original setup publishes to https://daverosenberg.us/skiing/, a static page served by a Cloudflare Worker from a separate private site repo. This step is optional.

1. `scripts/export_site_data.py` writes `site/skiing/data/week.json` and `nwac-map.svg` in the site repo from the latest snapshot and picks: ranked tours, resort picks, roads, the avalanche map and a "Last updated" time. It never includes Facebook field reports, Strava history or your home location.
2. `scripts/publish_site.sh <date>` runs the export, then stops with exit code 2 if the output contains any word in `PRIVATE_TERMS` (default `facebook|strava`; add your neighborhood in `.env`).
3. It deploys the site repo's `site/` folder with `npx wrangler@4.160.0 deploy`, using `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` from `.env` and the site repo's `wrangler.jsonc` (Worker name, routes, static assets).
4. It checks that the live `week.json` at `$SITE_URL/skiing/data/week.json` carries this run's `generated` time. Exit code 3 means the deploy failed, 4 means the live check failed.
5. Nothing is committed unless you pass `--commit`.

For your own site, set `SITE_REPO` (local folder of your site repo) and `SITE_URL` in `.env`. The site repo needs a `wrangler.jsonc` and a `site/skiing/` page that reads `data/week.json`. To skip publishing, remove step 9 from `SCHEDULED-RUN.md`.

## 5. How it runs as a scheduled task

The runs are Claude Code desktop app scheduled tasks (sidebar > Scheduled). They run while the app is open and the Mac is awake and online. A run that was due while the app was closed runs on the next launch.

| Task | Cron (Mac clock) | Runs when it prints |
|---|---|---|
| `weekly-backcountry-ski-report` | `0 19,20,21 * * 3` | `Wed 19` |
| `morning-backcountry-ski-report` | `0 6,7,8 * * 0,4,5,6` | `Thu 06`, `Fri 06`, `Sat 06` or `Sun 06` |

Cron times follow the Mac's clock, and local scheduled tasks do not accept a time zone. If you travel, a 6 AM cron fires at the wrong home time. So each task fires at three clock hours, and its first step checks the home time zone (`TZ=America/Los_Angeles date '+%a %H'`). Only the run that lands on the right home hour continues; the other two reply "Skipped" and stop. One run per slot works whether the Mac is on Pacific, Arizona, Mountain or Central time.

The task prompts stay short. They do the time check, then read and follow `SCHEDULED-RUN.md`, so you change the run in one place. Template for a task prompt:

```
Backcountry ski report, <SLOT NAME> slot.

0. Time check. This task fires at several hours on the Mac's clock, because the Mac is not always on home time. Run: TZ=<HOME TIME ZONE> date '+%a %H'
   Continue only if it prints "<DAY HH>". Otherwise reply with one line, "Skipped: <what it printed>", and stop. Do nothing else on a skipped run.

1. Read <PATH TO REPO>/SCHEDULED-RUN.md in full and follow it exactly. If the file is missing, iMessage me "Ski report: SCHEDULED-RUN.md not found" and stop.
```

"Run now" on a task skips unless it is the right hour. For an on-demand report, ask Claude for one in any session.

## 6. Set it up for yourself (same region)

1. Clone the repo and link the skill into Claude Code:
   ```bash
   ln -s "$PWD" ~/.claude/skills/backcountry-ski
   ```
2. Copy the templates and fill them in: `.env.example` to `.env`, `config/sources.example.json` to `config/sources.json`, `config/profile.example.md` to `config/profile.md`.
3. Python 3.11 or newer; the scripts use the standard library only. Test the data pull:
   ```bash
   python3 scripts/fetch_conditions.py --print
   ```
4. Set up the field reports sheet and Muse (section 3).
5. Ask Claude "run my weekly ski report" once. Publish the HTML as a new private artifact and put its URL in `report_artifact_url`.
6. Create the two scheduled tasks (section 5) with your home time zone and the repo path.
7. Optional: your own website (section 4), and a Strava history (`scripts/strava_history.py`, instructions in `SKILL.md`).

## 7. Set it up for a different region

The pipeline is the same everywhere. What changes is the avalanche center, the zones and tours, and a few Washington-only sources. Work through this table.

| Piece | Washington setup | What to do for another region |
|---|---|---|
| Avalanche center | NWAC via api.avalanche.org | 29 centers publish through the same API (checked 12/18/2026), among them BTAC, CAIC, GNFAC, SAC, SNFAC, UAC. Zone ids and names: `https://api.avalanche.org/v2/public/products/map-layer/<CENTER>`. The center id is written as `NWAC` in `fetch_nwac` and `fetch_nwac_weather` in `scripts/fetch_conditions.py`; change it there. The Mountain Weather Forecast fetch is written for NWAC; skip it with `--skip nwac_weather` if your center has no equivalent. Outside the US, Avalanche Canada has a point API (`fetch_avcan`). |
| Elevation bands | `nwac_bands_ft` per zone | Copy the below/near/above treeline elevations from your center's forecast pages |
| Zones and tours | `config/zones.json` | One entry per forecast zone you ski: drive time from home, avalanche zone id, NWS grid, SNOTEL stations, skiable depth, OpenSnow slugs, and tours (trailhead, objective, aspects, elevation range, terrain rating, hazards) |
| NWS forecast | `nws.office`, `x`, `y` per zone | `https://api.weather.gov/points/<lat>,<lon>` returns `gridId`, `gridX`, `gridY` (US only) |
| NWS alerts | `alerts/active?area=WA` in `fetch_alerts` | Change `WA` to your state code |
| SNOTEL | Station triplets such as `672:WA:SNTL` | `https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/stations?stationTriplets=*:CO:SNTL` lists a state's stations (western US). Pick stations near your trailheads and set `skiable_depth_in` |
| OpenSnow | `opensnow.com/dailysnow/washington` in `fetch_opensnow` | Your region's Daily Snow page and location slugs from `opensnow.com/location/<slug>` |
| Trip reports | Turns All Year (`tay_region_id`) | Use it if it covers your region; otherwise `--skip tay` |
| Roads and gates | WSDOT passes (`.env` code), NPS Rainier and Hurricane Ridge pages | Your state DOT feed or park pages, or `--skip wsdot,rainier,hurricane` |
| Local forecasters | Cliff Mass, Cascade Mountain Weather | Your region's forecasters, or `--skip cliffmass,cmw` |
| Terrain ratings | `ates` (1 simple, 2 challenging, 3 complex) on each tour in `zones.json` | Set `ates` by hand from a guidebook or the ATES rating your mapping app shows |
| Parking | OpenStreetMap (`scripts/refresh_parking.py`) | Works anywhere; rerun after editing tours |
| Field reports | PNW Facebook groups, PNW zone names | Your groups, your zone names on the Guide tab, `zone_keywords` in `sources.json` |
| Report text | "Washington Daily Snow" and a few labels in `scripts/render_report.py` | Search for Washington and NWAC and change the labels |
| Run times | Wed 7 PM, Thu to Sun 6 AM Pacific, after NWAC's 6 PM forecast | Check when your center publishes and set the run times after it. Update the table in `SCHEDULED-RUN.md` step 3 and the time check in each task |

Then run `python3 scripts/fetch_conditions.py --print` and fix whatever the digest reports as an error before you schedule anything.
