#!/usr/bin/env python3
"""refresh_parking.py - cache the mapped parking lot for every tour trailhead.

  python3 scripts/refresh_parking.py [--radius 1200]

Queries OpenStreetMap (Overpass API) once for amenity=parking within --radius meters of each
trailhead in config/zones.json and config/northwest.json, keeps the nearest lot, and writes
config/tour_parking.json keyed by "lat,lon" of the trailhead. The weekly run reads the cache;
it never calls Overpass. Parking data (c) OpenStreetMap contributors, ODbL.
Stdlib only. Run again after adding tours or each fall.
"""
import argparse
import json
import math
import os
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERPASS = "https://overpass-api.de/api/interpreter"


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111.0, (a[1] - b[1]) * 111.0 * math.cos(math.radians(a[0])))


def key(th):
    return f"{round(th[0], 4)},{round(th[1], 4)}"


def trailheads():
    out = {}
    for z in json.load(open(os.path.join(ROOT, "config", "zones.json")))["zones"]:
        for t in z.get("tours", []):
            out[key(t["trailhead"])] = (round(t["trailhead"][0], 4), round(t["trailhead"][1], 4))
    nw = os.path.join(ROOT, "config", "northwest.json")
    if os.path.exists(nw):
        for r in json.load(open(nw)).get("road_trips", []):
            for t in r.get("tours", []):
                out[key(t["trailhead"])] = (round(t["trailhead"][0], 4), round(t["trailhead"][1], 4))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--radius", type=int, default=1200)
    a = ap.parse_args()
    ths = trailheads()
    around = "".join(f'nwr["amenity"="parking"](around:{a.radius},{p[0]},{p[1]});' for p in ths.values())
    q = f"[out:json][timeout:180];({around});out tags center;"
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": "backcountry-ski-skill (personal project)"})
    lots = [e for e in json.load(urllib.request.urlopen(req, timeout=200)).get("elements", []) if "center" in e]
    cache = {}
    for k, th in sorted(ths.items()):
        best = None
        for e in lots:
            c = (e["center"]["lat"], e["center"]["lon"])
            d = km(th, c)
            if d * 1000 <= a.radius and (best is None or d < best[0]):
                best = (d, e, c)
        if best:
            d, e, c = best
            tags = e.get("tags", {})
            cache[k] = {"name": tags.get("name"), "lat": round(c[0], 5), "lon": round(c[1], 5),
                        "dist_m": round(d * 1000), "fee": tags.get("fee"),
                        "osm": f"https://www.openstreetmap.org/{e['type']}/{e['id']}"}
        else:
            cache[k] = None
    out = {"_source": "OpenStreetMap amenity=parking via Overpass API, nearest lot to each trailhead",
           "_license": "(c) OpenStreetMap contributors, ODbL", "radius_m": a.radius, "trailheads": cache}
    path = os.path.join(ROOT, "config", "tour_parking.json")
    json.dump(out, open(path, "w"), indent=1)
    found = sum(1 for v in cache.values() if v)
    print(f"{path}: parking found for {found} of {len(cache)} trailheads")


if __name__ == "__main__":
    main()
