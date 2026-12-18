#!/usr/bin/env python3
"""export_site_data.py - write the public JSON that daverosenberg.us/skiing reads.

  python3 scripts/export_site_data.py [--date YYYY-MM-DD] --out ~/github/personal/daverosenberg.us/site/skiing/data/week.json

Inputs : data/<date>-conditions.json, reports/<date>-picks.json, config/zones.json,
         config/onx_zones.json.
Public page rules: no Facebook beta (private groups), no Strava history, no home address.
Stdlib only.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import render_report as rr  # noqa: E402
import site_extras as sx  # noqa: E402

MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


DROP = {"read it", "full forecast", "check nwac"}


def plain(text):
    t = MD_LINK.sub(lambda m: "" if m.group(1).strip().lower() in DROP else m.group(1), text or "")
    t = re.sub(r"\s+([.,])", r"\1", re.sub(r"\s{2,}", " ", t))
    return re.sub(r"\.{2,}", ".", t).strip()


def first_link(text):
    m = MD_LINK.search(text or "")
    return {"text": m.group(1), "url": m.group(2)} if m else None


def links_for(z, t, st_row, regions, snap):
    # onX live map and CalTopo, both opened on the tour (Dave 11/25/2026)
    out = sx.map_links(t["trailhead"], t.get("objective"))
    out.append({"label": "NWAC", "url": z.get("nwac_url", "https://nwac.us")})
    out.append({"label": "NWS", "url": f'https://forecast.weather.gov/MapClick.php?lat={z["nws"]["lat"]}&lon={z["nws"]["lon"]}'})
    if st_row.get("triplet"):
        out.append({"label": "SNOTEL", "url": "https://wcc.sc.egov.usda.gov/nwcc/site?sitenum=" + st_row["triplet"].split(":")[0]})
    if t.get("peak"):
        out.append({"label": "Peakbagger", "url": "https://www.peakbagger.com/search.aspx?tid=S&ss=" + t["peak"].replace(" ", "+")})
    for extra in t.get("links") or []:
        if "uphill" not in extra["label"].lower():
            out.append({"label": extra["label"], "url": extra["url"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.date:
        snap_path = os.path.join(ROOT, "data", f"{a.date}-conditions.json")
    else:
        snap_path = sorted(glob.glob(os.path.join(ROOT, "data", "*-conditions.json")))[-1]
    snap = json.load(open(snap_path, encoding="utf-8"))
    date = snap["date"]
    cfg = json.load(open(os.path.join(ROOT, "config", "zones.json"), encoding="utf-8"))
    zcfg = {z["id"]: z for z in cfg["zones"]}
    picks_path = os.path.join(ROOT, "reports", f"{date}-picks.json")
    picks = json.load(open(picks_path, encoding="utf-8")) if os.path.exists(picks_path) else {}
    onx_path = os.path.join(ROOT, "config", "onx_zones.json")
    regions = {r["slug"]: r for r in json.load(open(onx_path))["regions"]} if os.path.exists(onx_path) else {}

    rk = snap.get("avalanche_ranking") or {}
    fcs = (snap.get("nwac") or {}).get("forecasts") or {}
    sn = {s["triplet"]: s for s in (snap.get("snotel") or []) if isinstance(s, dict) and s.get("triplet")}
    locs = (snap.get("opensnow") or {}).get("locations") or {}
    rows = rr.weekend_rows(snap, zcfg)
    proj = {(x["z"]["id"]): x["proj"] for x in rows}
    sat = rows[0]["sat"] if rows else rr.d(date)

    any_f = next(iter(fcs.values()), {})
    nwac = {"rated": bool(rk.get("any_rated")), "product": any_f.get("product_type"),
            "published": any_f.get("published"), "expires": any_f.get("expires"),
            "url": "https://nwac.us/forecasts/avalanche"}
    days = rr.nwac_days(fcs)
    if days:
        nwac["day1"], nwac["day2"] = days[1].isoformat(), days[2].isoformat()

    zones = []
    for r in rk.get("zones", []):
        z = zcfg[r["zone_id"]]
        thr = z.get("skiable_depth_in") or {}
        st = sn.get(thr.get("station")) or {}
        daily = (snap.get("nws") or {}).get(z["id"], {}).get("daily") or []
        os_loc = next((locs[s] for s in z.get("opensnow_slugs", []) if s in locs), None)
        zones.append({
            "id": z["id"], "name": z["name"], "short": z.get("short", z["name"]), "tier": z["tier"],
            "lat": z["nws"]["lat"], "lon": z["nws"]["lon"], "drive_h": z["drive_hours"],
            "rank": r["rank"], "nwac_zone": r.get("nwac_zone"), "nwac_url": z.get("nwac_url"),
            "danger": {"d1": r.get("by_band_today"), "d2": r.get("by_band_tomorrow")},
            "problems": r.get("problems") or [],
            "base": {"station": st.get("name"), "elev_ft": st.get("elev_ft"), "depth_in": st.get("depth_in"),
                     "change_7d_in": st.get("depth_7d_change_in"), "min_in": thr.get("min"), "good_in": thr.get("good"),
                     "projected_sat_in": round(proj.get(z["id"], st.get("depth_in") or 0), 1)},
            "snow7": [{"date": x["date"], "dow": x["dow"], "in": x["snow_in"],
                       "level_lo": x.get("snowlevel_min_ft"), "level_hi": x.get("snowlevel_max_ft")} for x in daily],
            "trailhead_ft": z.get("trailhead_ft"),
            "opensnow": {"next_1_5": os_loc.get("next_1_5_in"), "next_6_10": os_loc.get("next_6_10_in"),
                         "url": os_loc.get("url"), "opening": os_loc.get("opening")} if os_loc else None,
        })

    tours, top5 = [], {"1": [], "2": [], "3": []}
    for i, x in enumerate(rows):
        z, t = x["z"], x["t"]
        ob = t.get("objective") or t["trailhead"]
        tid = f'{z["id"]}-{i}'
        tours.append({
            "id": tid, "name": t["name"], "zone": z["id"], "zone_short": z.get("short", z["name"]),
            "lat": ob[0], "lon": ob[1], "th_lat": t["trailhead"][0], "th_lon": t["trailhead"][1],
            "terrain": x["cls"], "terrain_est": not t.get("ates"), "aspects": t.get("aspects", []),
            "elev_ft": t.get("elev_ft"), "drive_h": z["drive_hours"], "nwac_rank": x["r"]["rank"],
            "status": x["status"], "status_class": x["scls"], "in_play": x["grp"] == 0,
            "_danger": x["r"].get("sort_danger", 2.5), "_grp": x["grp"],
            "_ratio": (x["proj"] / (z.get("skiable_depth_in") or {}).get("min", 1)) if (z.get("skiable_depth_in") or {}).get("min") else 0,
            "danger_today": x["r"].get("danger_today"), "danger_tomorrow": x["r"].get("danger_tomorrow"),
            "region": "wa",
            "best": t.get("best"), "links": links_for(z, t, x["st"], regions, snap),
        })
        if x["cls"] in (1, 2, 3) and len(top5[str(x["cls"])]) < 5:
            top5[str(x["cls"])].append(tid)

    # ---- Northwest: favorite lifts, road trips, and roads to the trailheads
    nw_path = os.path.join(ROOT, "config", "northwest.json")
    nw = json.load(open(nw_path, encoding="utf-8")) if os.path.exists(nw_path) else {}
    lifts = []
    for f in nw.get("favorites", []):
        if not f.get("nw"):
            continue
        L = locs.get(f["slug"]) or {}
        lifts.append({"name": f["name"], "short": f["short"], "pass": f["pass"], "drive_h": f["drive_h"],
                      "role": f.get("role", "day"), "fallback_order": f.get("fallback_order", 9),
                      "role_label": {"trip": "Trip", "stretch": "Weekend stretch"}.get(f.get("role"), ""),
                      "status": L.get("status"), "last_24h": L.get("last_24h_in"), "next_1_5": L.get("next_1_5_in"),
                      "next_6_10": L.get("next_6_10_in"), "url": L.get("url") or f"https://opensnow.com/location/{f['slug']}"})
    nwml = snap.get("nw_map_layer") or {}
    av = snap.get("avcan") if isinstance(snap.get("avcan"), dict) else None
    trips = []
    for r in nw.get("road_trips", []):
        t = {"id": r["id"], "name": r["name"], "near": r["near"], "center": r["center"], "lat": r["lat"], "lon": r["lon"],
             "drive_h": r["drive_h"], "url": r["url"], "note": r.get("note"), "rated": False, "level": None, "bands": None}
        if r.get("source") == "avcan" and av:
            rat = (av.get("ratings") or [])
            pick = next((x for x in rat if x.get("day") == "Saturday"), rat[-1] if rat else None)
            if pick:
                def lv(v):
                    m = re.match(r"\s*(\d)", v or "")
                    return int(m.group(1)) if m else None
                bands = {"lower": lv(pick.get("below_treeline")), "middle": lv(pick.get("treeline")), "upper": lv(pick.get("alpine"))}
                t.update({"bands": bands, "day": pick.get("day"), "rated": any(bands.values()),
                          "level": max([v for v in bands.values() if v] or [0]) or None})
        elif r.get("map_id"):
            m = nwml.get(str(r["map_id"])) or {}
            lvl = m.get("danger_level")
            t.update({"rated": isinstance(lvl, int) and lvl > 0, "level": lvl if isinstance(lvl, int) and lvl > 0 else None})
        if r.get("opensnow") and locs.get(r["opensnow"]):
            t["snow_next_5"] = locs[r["opensnow"]].get("next_1_5_in")
        trips.append(t)

    PASS_ZONE = {"Snoqualmie Pass": "snoqualmie", "Stevens Pass": "stevens", "Crystal to Greenwater": "crystal",
                 "Chinook Pass": "crystal", "Cayuse Pass": "rainier_paradise", "Mt. Baker Hwy": "baker",
                 "White Pass": "white_pass", "Blewett Pass": "blewett_mission", "North Cascade Hwy": "washington_pass"}
    rank_of = {z["id"]: z["rank"] for z in zones}
    access = []
    for w in snap.get("wsdot") or [] if isinstance(snap.get("wsdot"), list) else []:
        name = re.sub(r"\s+", " ", w.get("pass") or "").strip()
        zid = next((v for k, v in PASS_ZONE.items() if name.startswith(k)), None)
        txt = " ".join([w.get("road") or ""] + (w.get("restrictions") or [])).lower()
        if "closed" in txt:
            st = "closed"
        elif "chain" in txt:
            st = "chains"
        elif "traction" in txt:
            st = "traction"
        else:
            st = "open"
        if st == "closed" and name.startswith(("North Cascade Hwy", "Chinook Pass", "Cayuse Pass")):
            continue  # Dave, 12/09/2026: these close all winter; list them only once they open
        road = re.split(r"(?<=[.!])\s", (w.get("road") or "").strip())[0].strip().rstrip(".")
        access.append({"route": name, "zone": zid, "status": st, "road": road[:70], "temp_f": w.get("temp_f"),
                       "updated": w.get("updated"), "source": "WSDOT", "url": "https://wsdot.com/travel/real-time/mountainpasses"})
    rn = (snap.get("rainier") or {}).get("roads") or {}
    if rn.get("Longmire -> Paradise"):
        v = rn["Longmire -> Paradise"]
        access.append({"route": "Paradise road (Longmire gate)", "zone": "rainier_paradise",
                       "status": "open" if v.upper().startswith("OPEN") else "closed",
                       "road": "Gate can close any day; check NPS alerts" if v.upper().startswith("OPEN") else v[:70],
                       "source": "NPS", "url": "https://www.nps.gov/mora/planyourvisit/road-status.htm"})
    hr = snap.get("hurricane") if isinstance(snap.get("hurricane"), dict) else None
    if hr:
        note = hr.get("season_note") or ""
        m = re.search(r"Winter operations will begin ([A-Z][a-z]+ \d{1,2})", note)
        access.append({"route": "Hurricane Ridge Road", "zone": "hurricane_ridge", "status": "traction",
                       "road": (f"Winter schedule starts {m.group(1)}; open days vary" if m else "Open days vary with weather"),
                       "source": "NPS", "url": "https://www.nps.gov/olym/planyourvisit/hurricane-ridge-in-winter.htm"})
    access.sort(key=lambda x: (rank_of.get(x["zone"], 99), x["route"]))

    sat_iso = sat.isoformat()
    lo = [d_["level_lo"] for z in zones if z["tier"] in ("core", "mid") for d_ in z["snow7"] if d_["date"] == sat_iso and d_.get("level_lo")]
    hi = [d_["level_hi"] for z in zones if z["tier"] in ("core", "mid") for d_ in z["snow7"] if d_["date"] == sat_iso and d_.get("level_hi")]
    snow_level_sat = {"lo": min(lo), "hi": max(hi)} if lo and hi else None

    # ---- road-trip tours (3 to 6 hours), same schema as the Washington tours
    snr = {s_["triplet"]: s_ for s_ in (snap.get("snotel") or []) if isinstance(s_, dict) and s_.get("triplet")}
    for r in nw.get("road_trips", []):
        trip = next((t for t in trips if t["id"] == r["id"]), {})
        bands = trip.get("bands") or {}
        st_row = snr.get((r.get("snotel") or {}).get("triplet")) or {}
        os_loc = locs.get(r.get("opensnow") or "") or {}
        for j, t in enumerate(r.get("tours", [])):
            if bands:
                vals = [bands.get(b) for b in t.get("bands", []) if bands.get(b)]
                dz = max(vals) if vals else None
            else:
                dz = trip.get("level")
            if r.get("snotel"):
                depth = st_row.get("depth_in")
                proj_b = (depth or 0) + 0
                ratio = proj_b / r["min_in"] if r.get("min_in") else 0
                thin = depth is None or proj_b < r["min_in"]
                base_txt = f'too thin: {depth if depth is not None else "?"} of {r["min_in"]} in at {st_row.get("name", "the station")}'
            else:
                open_now = (os_loc.get("status") or "").startswith("Open")
                ratio, thin = (1.0, False) if open_now else (0.0, True)
                base_txt = "no snow-depth station; Whistler is open" if open_now else "no snow-depth station; lifts closed"
            grp, status, scls = 0, "in play", "ok"
            if dz and dz >= 4:
                grp, status, scls = 2, f"do not tour: {r['center']} High or above", "bad"
            elif thin:
                grp, status, scls = 1, base_txt, "bad"
            elif dz and dz >= 3 and t["terrain"] > 1:
                grp, status, scls = 1, f"{r['center']}: Considerable where this tour goes", "warn"
            elif not dz:
                status, scls = f"{base_txt if not r.get('snotel') else 'enough snow'}; {r['center']} has no rating yet", "warn"
            th, ob = t["trailhead"], t["objective"]
            links = sx.map_links(th, ob) + [
                     {"label": r["center"].replace("Central Oregon Avalanche Center", "COAC"), "url": r["url"]}]
            if os_loc.get("url"):
                links.append({"label": "OpenSnow", "url": os_loc["url"]})
            if t.get("peak"):
                links.append({"label": "Peakbagger", "url": "https://www.peakbagger.com/search.aspx?tid=S&ss=" + t["peak"].replace(" ", "+")})
            tours.append({
                "id": f'{r["id"]}-{j}', "name": t["name"], "zone": r["id"], "zone_short": r["name"],
                "lat": ob[0], "lon": ob[1], "th_lat": th[0], "th_lon": th[1], "terrain": t["terrain"], "terrain_est": True,
                "aspects": t["aspects"], "elev_ft": t["elev_ft"], "drive_h": t["drive_h"], "nwac_rank": None,
                "status": status, "status_class": scls, "in_play": grp == 0, "best": t.get("best"), "links": links,
                "lift": t.get("lift"), "hazards": t.get("hazards"), "center": r["center"],
                "_danger": dz if dz else 2.5, "_grp": grp, "_ratio": ratio, "region": "trip",
                "danger_today": dz, "danger_tomorrow": dz,
            })

    # ---- re-apply the Considerable rule to Washington tours, then rank everything
    for t in tours:
        if t["region"] == "wa" and t["_grp"] == 0 and t["_danger"] >= 3 and (t["terrain"] or 2) > 1:
            t.update({"_grp": 1, "in_play": False, "status": "Considerable: low-angle terrain only", "status_class": "warn"})

    def key(t):
        if t["_grp"] == 0:
            return (0, t["_danger"], t["drive_h"], t["terrain"] or 2)
        return (t["_grp"], -round(t["_ratio"], 2), t["_danger"], t["drive_h"])
    ranked = [t for t in sorted(tours, key=key) if t["_grp"] < 2 and t["drive_h"] <= 6]
    # drive bands do not overlap, matching the weekly report: under 1.5 h, 1.5 to 3 h, 3 to 6 h.
    # Five per band (Dave, 12/09/2026: "make that top 5 for each category").
    pick_lists = {"overall": [t["id"] for t in ranked[:5]]}
    for k, lo, hi in (("h1_5", 0, 1.5), ("h3", 1.5, 3.0), ("h6", 3.0, 6.0)):
        pick_lists[k] = [t["id"] for t in ranked if lo < t["drive_h"] <= hi][:5]
    for t in tours:
        for k in ("_danger", "_grp", "_ratio"):
            t.pop(k, None)

    # ---- resort picks from Dave's Northwest favorites
    import datetime as _dt
    MON = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
    def weekend_state(st):
        st = st or ""
        if st.startswith("Open (") or st == "Open":
            pct = re.search(r"\((\d+)%\)", st)
            return 0, "Open now" + (f", {pct.group(1)}% of terrain" if pct else "")
        m = re.match(r"Opening ([A-Z][a-z]{2}) (\d{1,2})", st)
        if m:
            od = _dt.date(sat.year if MON[m.group(1)] >= 8 or sat.month < 8 else sat.year + 1, MON[m.group(1)], int(m.group(2)))
            if od <= sat:
                return 1, f"Opens {od.strftime('%a')} {od.month}/{od.day}"
            return 3, f"Opens {od.month}/{od.day}, after the weekend"
        return 4, "Closed, no opening date yet"
    resort_picks = []
    for L in lifts:
        score, txt = weekend_state(L.get("status"))
        L["weekend"] = txt
        L["open_by_sat"] = score <= 1
        # Dave's order (11/25/2026): day fallbacks Crystal, Alpental / Summit, Stevens; then Ikon trips;
        # Whistler last as a weekend stretch. Open by Saturday first inside each group.
        role_rank = {"day": 0, "trip": 1, "stretch": 2}.get(L.get("role"), 1)
        resort_picks.append((role_rank, 0 if score <= 1 else 1, L.get("fallback_order", 9),
                             -((L.get("next_1_5") or 0) + (L.get("last_24h") or 0)), L))
    resort_picks = [x[4] for x in sorted(resort_picks, key=lambda x: x[:4])]

    # ---- parking (OpenStreetMap lot within 300 m of the trailhead) and driving directions; no GPX files
    out_dir = os.path.dirname(os.path.abspath(os.path.expanduser(a.out)))
    os.makedirs(out_dir, exist_ok=True)
    import shutil
    if os.path.isdir(os.path.join(out_dir, "gpx")):
        shutil.rmtree(os.path.join(out_dir, "gpx"))
    if os.path.exists(os.path.join(out_dir, "tours.gpx")):
        os.remove(os.path.join(out_dir, "tours.gpx"))
    pk_path = os.path.join(ROOT, "config", "tour_parking.json")
    pk_cache = json.load(open(pk_path, encoding="utf-8")) if os.path.exists(pk_path) else {}
    len_path = os.path.join(ROOT, "config", "tour_lengths.json")
    len_cache = json.load(open(len_path, encoding="utf-8")) if os.path.exists(len_path) else {}
    n_park = 0
    for t in tours:
        lot = sx.parking_for((t["th_lat"], t["th_lon"]), pk_cache)
        t["parking"] = lot
        t["length"] = sx.tour_length(t["zone"], t["name"], len_cache)  # from the parking lot (Dave, 12/09/2026)
        n_park += bool(lot)
        dest = (lot["lat"], lot["lon"]) if lot else (t["th_lat"], t["th_lon"])
        t["links"].insert(0, sx.directions_link(dest[0], dest[1], approximate=not lot))
    ml = (snap.get("nwac") or {}).get("map_layer") or {}
    nwac_map = None
    try:
        svg, used = sx.nwac_map_svg(snap, ROOT)
        with open(os.path.join(out_dir, "nwac-map.svg"), "w", encoding="utf-8") as fh:
            fh.write(svg)
        first = next(iter(ml.values()), {})
        nwac_map = {"svg": "data/nwac-map.svg", "levels": used,
                    "issued": first.get("start_date"), "expires": first.get("end_date")}
    except Exception as e:  # noqa: BLE001 - the page hides the image when this is missing
        print("nwac map skipped:", e, file=sys.stderr)

    bl = {b.get("label"): b.get("text") for b in picks.get("bottom_line") or []}
    resort = (picks.get("resort") or [{}])[0]
    out = {
        "generated": dt.datetime.now(rr.TZ).strftime("%Y-%m-%dT%H:%M"),
        "date": date, "weekend_sat": sat.isoformat(),
        "call": {"tour": plain(bl.get("Tour call")), "nwac": plain(bl.get("NWAC")),
                 "snow": plain(bl.get("Next snow")), "resort": plain(bl.get("Resort")),
                 "no_pick_reason": plain(picks.get("no_pick_reason")), "any_in_play": any(t["in_play"] for t in tours),
                 "resort_name": resort.get("name"), "resort_url": resort.get("url")},
        "nwac": nwac, "nwac_map": nwac_map,
        "nwac_weather": plain(picks.get("nwac_weather_note")),
        "zones": zones, "tours": tours, "top5": top5, "picks": pick_lists, "resort_picks": resort_picks,
        "snow_level_sat": snow_level_sat, "access": access, "road_trips": trips, "lifts": lifts,
        "sources": [
            {"name": "Northwest Avalanche Center", "url": "https://nwac.us"},
            {"name": "National Weather Service", "url": "https://www.weather.gov/sew/"},
            {"name": "NRCS SNOTEL", "url": "https://www.nrcs.usda.gov/wps/portal/wcc/home/"},
            {"name": "OpenSnow", "url": "https://opensnow.com/dailysnow/washington"},
            {"name": "onX Backcountry and Beacon Guidebooks", "url": "https://www.onxmaps.com/backcountry/skiing/washington"},
            {"name": "Cascade Mountain Weather", "url": "https://www.cascademountainweather.com"},
            {"name": "Turns All Year", "url": "https://turns-all-year.com/trip-reports"},
            {"name": "National Park Service", "url": "https://www.nps.gov/mora/planyourvisit/road-status.htm"},
            {"name": "CalTopo", "url": "https://caltopo.com"},
            {"name": "WSDOT mountain passes", "url": "https://wsdot.com/travel/real-time/mountainpasses"},
            {"name": "Avalanche Canada", "url": "https://avalanche.ca/forecasts/sea-to-sky"},
            {"name": "Central Oregon Avalanche Center", "url": "https://coavalanche.org"},
            {"name": "OpenTopoMap", "url": "https://opentopomap.org"},
            {"name": "OpenStreetMap parking data", "url": "https://www.openstreetmap.org/copyright"},
            {"name": "Windy live weather", "url": "https://www.windy.com"},
        ],
    }
    with open(os.path.expanduser(a.out), "w", encoding="utf-8") as fh:
        json.dump(out, fh, separators=(",", ":"), ensure_ascii=False)
    print(os.path.expanduser(a.out), f"{len(zones)} zones, {len(tours)} tours, parking for {n_park}, NWAC map {'ok' if nwac_map else 'skipped'}")


if __name__ == "__main__":
    main()
