#!/usr/bin/env python3
"""refresh_lengths.py - cache each tour's length from its parking lot.

  python3 scripts/refresh_lengths.py

For every tour in config/zones.json and config/northwest.json: start at the mapped parking lot
(config/tour_parking.json, else the catalog trailhead), follow OpenStreetMap trails, ski-tour
lines and unplowed roads as far as they help, then go cross-country to the objective
(straight line x OFF_TRAIL). Writes config/tour_lengths.json keyed "zone::tour":
  one_way_mi, round_trip_mi, climb_ft (top of the tour's elev_ft band minus the lot's elevation;
  the band itself when only an approximate trailhead is known), from ("lot" | "trailhead"),
  off_trail_pct, lift (true when lifts usually cut the climb).
A skin track switchbacks, so no tour averages steeper than FT_PER_MI; checked 12/09/2026 against
20 tours in Dave's own tracks (never published), which it matches for single-lap days.
These are estimates: catalog objectives are approximate and skin tracks vary.
The weekly run reads the cache and never calls the network. Run again after adding tours.
Map data (c) OpenStreetMap contributors, ODbL. Elevation from open-meteo.com. Stdlib only.
"""
import heapq
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import site_extras as sx  # noqa: E402

OVERPASS = "https://overpass-api.de/api/interpreter"
UA = {"User-Agent": "backcountry-ski-skill (personal project)"}
OFF_TRAIL = 1.3       # a skin track wanders about this much more than a straight line
MI = 1.609344
FT_PER_MI = 1100      # steepest average climb of a skin track
LIFT = ("East Peak", "Pigtail Peak", "Mission Ridge sidecountry", "Flute Bowl", "Spearhead Col")
WAYS = "path|footway|track|bridleway|steps|cycleway|service|unclassified|residential|tertiary"


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111.2, (a[1] - b[1]) * 111.2 * math.cos(math.radians((a[0] + b[0]) / 2)))


def get(url, data=None, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=UA)
            return json.load(urllib.request.urlopen(req, timeout=200))
        except Exception:  # noqa: BLE001 - Overpass throttles; wait and retry
            if i == tries - 1:
                raise
            time.sleep(20 * (i + 1))


def tours(parking):
    groups = [(z["id"], z.get("tours", [])) for z in json.load(open(os.path.join(ROOT, "config/zones.json")))["zones"]]
    nw = json.load(open(os.path.join(ROOT, "config/northwest.json")))
    groups += [(r["id"], r.get("tours", [])) for r in nw.get("road_trips", [])]
    for zid, ts in groups:
        for t in ts:
            lot = sx.parking_for(t["trailhead"], parking)
            start = (lot["lat"], lot["lon"]) if lot else tuple(t["trailhead"])
            yield zid, t, start, "lot" if lot else "trailhead", tuple(t.get("objective") or t["trailhead"])


def graph(bbox):
    b = ",".join(f"{x:.4f}" for x in bbox)
    q = f'[out:json][timeout:170];(way["highway"~"^({WAYS})$"]({b});way["piste:type"="skitour"]({b}););out geom;'
    pos, adj = {}, {}
    for w in get(OVERPASS, urllib.parse.urlencode({"data": q}).encode())["elements"]:
        ns = w.get("nodes") or []
        for i, n in enumerate(ns):
            g = w["geometry"][i]
            pos[n] = (g["lat"], g["lon"])
            if i:
                d = km(pos[ns[i - 1]], pos[n])
                adj.setdefault(n, []).append((ns[i - 1], d))
                adj.setdefault(ns[i - 1], []).append((n, d))
    return pos, adj


def route(start, end, pos, adj):
    """(total km, off-trail km): cheapest of going straight or using the trail network."""
    direct = km(start, end) * OFF_TRAIL
    best = (direct, direct)
    dist, off = {}, {}
    heap = []
    for n, p in pos.items():
        d = km(start, p)
        if d <= 0.6:                      # join the network near the lot
            heapq.heappush(heap, (d * OFF_TRAIL, n, d * OFF_TRAIL))
    while heap:
        c, n, o = heapq.heappop(heap)
        if n in dist:
            continue
        dist[n], off[n] = c, o
        leave = km(pos[n], end) * OFF_TRAIL
        # off-trail travel costs extra when choosing, so mapped trails win when they are close
        if c + leave + 0.35 * (o + leave) < best[0] + 0.35 * best[1]:
            best = (c + leave, o + leave)
        for m, d in adj.get(n, []):
            if m not in dist:
                heapq.heappush(heap, (c + d, m, o))
    return best


def main():
    parking = json.load(open(os.path.join(ROOT, "config/tour_parking.json")))
    rows = list(tours(parking))
    starts = sorted({s for _, _, s, _, _ in rows})
    url = "https://api.open-meteo.com/v1/elevation?latitude=" + ",".join(str(s[0]) for s in starts) + \
          "&longitude=" + ",".join(str(s[1]) for s in starts)
    elev = dict(zip(starts, get(url)["elevation"]))
    out = {}
    for zid in dict.fromkeys(r[0] for r in rows):
        sub = [r for r in rows if r[0] == zid]
        pts = [p for r in sub for p in (r[2], r[4])]
        pad = 0.02
        pos, adj = graph((min(p[0] for p in pts) - pad, min(p[1] for p in pts) - pad,
                          max(p[0] for p in pts) + pad, max(p[1] for p in pts) + pad))
        for _, t, s, frm, ob in sub:
            total, off = route(s, ob, pos, adj)
            lot_ft = elev[s] * 3.28084
            base_ft = lot_ft if frm == "lot" else t["elev_ft"][0]
            climb = max(0, round((t["elev_ft"][1] - base_ft) / 100) * 100)
            one_way = max(total / MI, climb / FT_PER_MI)
            out[f"{zid}::{t['name']}"] = {
                "one_way_mi": round(one_way, 1), "round_trip_mi": round(2 * one_way, 1),
                "climb_ft": climb, "lot_ft": round(lot_ft), "lift": t["name"].startswith(LIFT),
                "from": frm, "off_trail_pct": round(100 * off / total) if total else 0,
                "straight_mi": round(km(s, ob) / MI, 1)}
        print(zid, len(pos), "trail nodes", file=sys.stderr)
        time.sleep(4)
    json.dump({"_source": __doc__.split("\n\n")[1].strip(), "tours": out},
              open(os.path.join(ROOT, "config/tour_lengths.json"), "w"), indent=1)
    for k, v in out.items():
        print(f"{k[:62]:62} rt {v['round_trip_mi']:5} mi  up {v['climb_ft']:5}  off {v['off_trail_pct']:3}%  straight {v['straight_mi']}  lot {v['lot_ft']} {v['from']}")


if __name__ == "__main__":
    main()
