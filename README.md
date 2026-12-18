# backcountry-ski-skill

A Claude Code skill that writes a short backcountry ski report for the Washington Cascades a few times a week. It ranks tours by NWAC avalanche danger, adds the snow forecast, snowpack, roads and first-hand field reports, publishes a private report page, updates a public web page, and texts a summary.

New here? Read [SETUP.md](SETUP.md). It covers setting it up for yourself and for another region.

## Safety

This tool summarizes public forecasts and other people's reports. It does not assess terrain or snowpack, and it can be wrong, late or incomplete. Read the full NWAC forecast, check conditions yourself, carry rescue gear and know how to use it, and make your own decisions in the field. Use it at your own risk; it comes with no warranty.

## How it fits together

1. **Field reports (5:00 AM daily).** Muse, Meta's personal AI agent, reads a list of Facebook groups (read only, last 72 hours) and appends first-hand reports to a shared Google Sheet: one row per post on Field Reports, one row per day on Daily Summary. The sheet's Guide tab is Muse's contract: columns, zone names, groups and rules. Claude never opens Facebook; it reads the sheet.
2. **Report runs (Wednesday 7 PM and Thursday to Sunday 6 AM Pacific).** Two Claude Code scheduled tasks check the Pacific time, then follow [SCHEDULED-RUN.md](SCHEDULED-RUN.md): pull the data, rank tours, write the picks, render the HTML report, republish the private report page, and send an iMessage.
3. **Website.** `scripts/publish_site.sh` exports a public subset (no field reports, no activity history, no home location) and deploys it to a Cloudflare Worker site. The original setup publishes to https://daverosenberg.us/skiing/.

## Files

| File | What it is |
|---|---|
| `SKILL.md` | The skill: protocol, ranking rubric, report format, rules |
| `SCHEDULED-RUN.md` | The steps every scheduled run follows |
| `SETUP.md` | Setup, the sheet and Muse (with a prompt template), website publishing, scheduled tasks, new regions |
| `scripts/fetch_conditions.py` | Pulls every source into `data/<date>-conditions.{md,json}` |
| `scripts/field_reports.py` | Reads the field reports sheet (last 7 days, by zone) |
| `scripts/render_report.py` | Builds the HTML report from a snapshot and a picks file |
| `scripts/export_site_data.py`, `scripts/site_extras.py`, `scripts/publish_site.sh` | Public website data and deploy |
| `scripts/refresh_parking.py`, `scripts/refresh_lengths.py`, `scripts/strava_history.py`, `scripts/build_basemap.py` | Occasional refreshers for the tour catalog and history |
| `config/zones.json` | Zones, stations, tours |
| `config/*.example.*`, `.env.example` | Templates for the local-only files |

## Local only, never committed

`.env` (tokens), `config/profile.md` (personal profile), `config/sources.json` (groups, sheet ID, phone, report URL), `config/strava_history.json`, `config/muse-prompt.md`, the onX zone catalog (`config/onx_zones.json` and its refresher), `data/`, `reports/`, and the original owner's notes (`BUILD-NOTES.md`, `REFERENCE.md`, `SOURCES.md`).

```bash
python3 scripts/fetch_conditions.py --print
```

## Data credits

Avalanche forecasts from NWAC via avalanche.org. Weather from the National Weather Service. Snowpack from USDA NRCS SNOTEL. Parking and trail data (c) OpenStreetMap contributors, ODbL. Elevation from open-meteo.com. State outlines from the US Census Bureau.
