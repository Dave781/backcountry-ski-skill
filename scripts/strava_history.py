#!/usr/bin/env python3
"""strava_history.py - cross-reference your Strava ski history with the tour catalog.

Input : data/strava/*.json  (raw pages saved from the Strava MCP `search_activities`
        call with include_polyline=true; gitignored, never published)
        config/zones.json   (tours with trailhead, objective and strava_kw)
Output: config/strava_history.json - per tour: days skied + last date; per zone:
        backcountry days and unmatched outings; resort days by resort.

Matching, in order:
  1. keyword in the activity name AND the track passes within 12 km of the tour's trailhead
  2. track passes within 0.7 km of the tour's objective AND within 3 km of its trailhead
     (when several match, the objective farthest from its trailhead wins)
  3. otherwise the outing is listed under the nearest zone as "other"
Stdlib only.   python3 scripts/strava_history.py [--print]
"""
import datetime as dt
import glob
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BC_TYPES = {"BackcountrySki"}
RESORT_TYPES = {"AlpineSki", "Snowboard"}
NORDIC_TYPES = {"NordicSki"}
RESORTS = [
    ("Crystal Mountain", 46.935, -121.475, 5.0, "Ikon"),
    ("Alpental", 47.444, -121.428, 2.6, "Ikon"),
    ("Summit at Snoqualmie", 47.405, -121.415, 3.6, "Ikon"),
    ("Stevens Pass", 47.745, -121.089, 5.0, "Epic"),
    ("Mt. Baker Ski Area", 48.857, -121.665, 5.0, "none"),
    ("Mission Ridge", 47.292, -120.399, 5.0, "none"),
    ("White Pass", 46.637, -121.391, 5.0, "none"),
    ("Whistler Blackcomb", 50.090, -122.930, 12.0, "EDGE Card"),
]


def decode(s):
    pts, i, lat, lng = [], 0, 0, 0
    while i < len(s):
        for k in (0, 1):
            shift = res = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                res |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            d = ~(res >> 1) if res & 1 else res >> 1
            if k == 0:
                lat += d
            else:
                lng += d
        pts.append((lat / 1e5, lng / 1e5))
    return pts


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def near(pts, p):
    return min(km(q, p) for q in pts)


def main():
    cfg = json.load(open(os.path.join(ROOT, "config", "zones.json"), encoding="utf-8"))
    acts, seen = [], set()
    files = sorted(glob.glob(os.path.join(ROOT, "data", "strava", "*.json")))
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"WARN {os.path.basename(f)}: {e}", file=sys.stderr)
            continue
        for a in d.get("activities", []):
            if a.get("id") not in seen:
                seen.add(a.get("id"))
                acts.append(a)
    if not acts:
        sys.exit("no Strava pages in data/strava/ - export them with the Strava MCP first")
    acts.sort(key=lambda a: a.get("start_local", ""))

    tours = []
    for z in cfg["zones"]:
        for t in z["tours"]:
            tours.append((z, t))
    anchors = []
    for z in cfg["zones"]:
        anchors.append((z["id"], (z["nws"]["lat"], z["nws"]["lon"])))
        for t in z["tours"]:
            anchors.append((z["id"], tuple(t["trailhead"])))

    out = {"generated": dt.date.today().isoformat(),
           "source": f"Strava MCP export: {len(acts)} ski activities, {acts[0]['start_local'][:10]} to {acts[-1]['start_local'][:10]}",
           "tours": {}, "zones": {}, "resorts": {}, "outside_radius": {}, "totals": {}}
    tot = {"backcountry_days_in_zones": 0, "resort_days_in_radius": 0, "nordic_days_in_zones": 0, "activities": len(acts)}

    for a in acts:
        date = a.get("start_local", "")[:10]
        st = a.get("sport_type")
        pts = decode(a["reduced_polyline"]) if a.get("reduced_polyline") else []
        loc = (a.get("location_summary") or "unknown").split(",")[-1].strip()
        if not pts:
            out["outside_radius"][loc] = out["outside_radius"].get(loc, 0) + 1
            continue
        zid, zd = min(((zid, km(pts[0], p)) for zid, p in anchors), key=lambda x: x[1])
        if st in RESORT_TYPES:
            hit = min(((n, km(pts[0], (la, lo)), r, pa) for n, la, lo, r, pa in RESORTS), key=lambda x: x[1])
            if hit[1] <= hit[2]:
                r = out["resorts"].setdefault(hit[0], {"days": 0, "last": None, "pass": hit[3]})
                r["days"] += 1
                r["last"] = max(r["last"] or "", date)
                tot["resort_days_in_radius"] += 1
            else:
                out["outside_radius"][loc] = out["outside_radius"].get(loc, 0) + 1
            continue
        if zd > 35:
            out["outside_radius"][loc] = out["outside_radius"].get(loc, 0) + 1
            continue
        zrec = out["zones"].setdefault(zid, {"backcountry_days": 0, "nordic_days": 0, "last_backcountry": None, "other": []})
        if st in NORDIC_TYPES:
            zrec["nordic_days"] += 1
            tot["nordic_days_in_zones"] += 1
            continue
        if st not in BC_TYPES:
            continue
        zrec["backcountry_days"] += 1
        zrec["last_backcountry"] = max(zrec["last_backcountry"] or "", date)
        tot["backcountry_days_in_zones"] += 1
        name = (a.get("name") or "").lower()
        match, how = None, None
        kws = []
        for z, t in tours:
            for kw in t.get("strava_kw") or []:
                if kw in name and near(pts, tuple(t["trailhead"])) <= 12:
                    kws.append((len(kw), z, t))
        if kws:
            _, z, t = max(kws, key=lambda x: x[0])
            match, how = (z, t), "name"
        else:
            cands = []
            for z, t in tours:
                if t.get("strava_geo") is False or not t.get("objective"):
                    continue
                if near(pts, tuple(t["objective"])) <= 0.7 and near(pts, tuple(t["trailhead"])) <= 3.0:
                    cands.append((km(tuple(t["objective"]), tuple(t["trailhead"])), z, t))
            if cands:
                _, z, t = max(cands, key=lambda x: x[0])
                match, how = (z, t), "track"
        if match:
            key = f"{match[0]['id']}::{match[1]['name']}"
            rec = out["tours"].setdefault(key, {"zone": match[0]["id"], "tour": match[1]["name"], "days": 0, "last": None, "dates": [], "matched_by": []})
            rec["days"] += 1
            rec["last"] = max(rec["last"] or "", date)
            rec["dates"].append(date)
            if how not in rec["matched_by"]:
                rec["matched_by"].append(how)
        else:
            s = a.get("summary") or {}
            zrec["other"].append({"date": date, "name": a.get("name"), "miles": s.get("distance"), "gain_ft": s.get("elevation_gain")})
    out["totals"] = tot
    path = os.path.join(ROOT, "config", "strava_history.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(path)
    if "--print" in sys.argv:
        print(out["source"], "|", tot)
        for k, r in sorted(out["tours"].items(), key=lambda x: -x[1]["days"]):
            print(f"  {r['days']:2d}x last {r['last']}  {r['tour']}  [{','.join(r['matched_by'])}]")
        for zid, zr in out["zones"].items():
            print(f"zone {zid}: {zr['backcountry_days']} bc days, {zr['nordic_days']} nordic; unmatched:")
            for o in zr["other"]:
                print(f"     {o['date']} {o['name']} ({o['miles']} mi, {o['gain_ft']} ft)")
        for n, r in sorted(out["resorts"].items(), key=lambda x: -x[1]["days"]):
            print(f"resort {n}: {r['days']} days, last {r['last']} ({r['pass']})")
        print("outside radius:", out["outside_radius"])


if __name__ == "__main__":
    main()
