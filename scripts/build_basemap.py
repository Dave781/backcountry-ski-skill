#!/usr/bin/env python3
"""build_basemap.py - one-off: fetch US Census cartographic state outlines (public domain)
and store simplified WA / OR / ID rings for the report map in config/basemap.json.
Road lines and peaks are hand-entered approximations for orientation only. Stdlib only."""
import json, os, sys, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URLS = ["https://eric.clst.org/assets/wiki/uploads/Stuff/gz_2010_us_040_00_5m.json",
        "https://eric.clst.org/assets/wiki/uploads/Stuff/gz_2010_us_040_00_20m.json"]
BBOX = (-125.2, 45.6, -119.5, 49.4)   # west, south, east, north (padded)
WANT = {"Washington": "WA", "Oregon": "OR", "Idaho": "ID"}

def main():
    gj = None
    for u in URLS:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            gj = json.loads(urllib.request.urlopen(req, timeout=60).read().decode("latin-1"))
            src = u
            break
        except Exception as e:  # noqa: BLE001
            print("WARN", u, e, file=sys.stderr)
    if not gj:
        sys.exit("could not fetch state outlines")
    states = {}
    for f in gj["features"]:
        name = f["properties"].get("NAME")
        if name not in WANT:
            continue
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = []
        for poly in polys:
            ring = poly[0]
            if not any(BBOX[0] <= x <= BBOX[2] and BBOX[1] <= y <= BBOX[3] for x, y in ring):
                continue
            out, last = [], None
            for x, y in ring:
                p = (round(x, 3), round(y, 3))
                if p != last:
                    out.append(p)
                    last = p
            if len(out) >= 4:
                rings.append(out)
        states[WANT[name]] = rings
    roads = {
        "I-5": [(-122.67,45.95),(-122.90,46.15),(-122.95,46.72),(-122.90,47.04),(-122.44,47.25),(-122.33,47.61),(-122.20,47.98),(-122.33,48.42),(-122.48,48.75),(-122.75,49.00)],
        "I-90": [(-122.33,47.60),(-122.03,47.53),(-121.79,47.49),(-121.41,47.42),(-120.94,47.19),(-120.55,47.00),(-119.90,46.95)],
        "US 2": [(-122.20,47.98),(-121.97,47.86),(-121.36,47.71),(-121.09,47.75),(-120.66,47.60),(-120.31,47.42)],
        "SR 410": [(-122.20,47.20),(-121.99,47.20),(-121.64,47.14),(-121.52,46.95),(-121.52,46.87)],
        "SR 542": [(-122.48,48.77),(-122.14,48.89),(-121.94,48.89),(-121.68,48.86)],
        "US 12": [(-122.90,46.53),(-122.27,46.56),(-121.67,46.62),(-121.39,46.64),(-120.80,46.70)],
        "US 97": [(-120.72,47.20),(-120.58,47.34),(-120.66,47.55)],
        "SR 706": [(-122.44,47.25),(-122.20,46.76),(-122.03,46.75),(-121.81,46.75),(-121.735,46.786)],
        "US 101": [(-122.90,47.04),(-123.10,47.40),(-122.90,47.82),(-123.10,48.08),(-123.43,48.12),(-123.50,47.97)],
        "SR 20": [(-122.33,48.47),(-121.75,48.53),(-121.25,48.67),(-120.65,48.52),(-120.18,48.48)],
    }
    peaks = [("Mt Rainier", -121.760, 46.853), ("Mt Baker", -121.814, 48.777), ("Glacier Peak", -121.113, 48.112),
             ("Mt St Helens", -122.190, 46.190), ("Mt Adams", -121.490, 46.200), ("Mt Olympus", -123.710, 47.800)]
    out = {"_source": src, "_note": "State outlines: US Census cartographic boundary file (public domain), rounded to 0.001 deg. Roads and peaks are hand-entered approximations for orientation, not navigation.",
           "view": {"west": -124.9, "east": -119.9, "south": 45.95, "north": 49.15},
           "states": states, "roads": roads, "peaks": peaks}
    path = os.path.join(ROOT, "config", "basemap.json")
    json.dump(out, open(path, "w"), separators=(",", ":"))
    print(path, {k: (len(v), sum(len(r) for r in v)) for k, v in states.items()}, os.path.getsize(path), "bytes")

if __name__ == "__main__":
    main()
