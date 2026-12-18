"""site_extras.py - extra public files for daverosenberg.us/skiing (stdlib only).

tour_length(zone, name, c)  Round trip and climb from the parking lot (config/tour_lengths.json).
map_links(th, ob)          CalTopo and onX live-map links centered on a tour.
parking_for(th, cache)     Nearest mapped parking lot (OpenStreetMap, cached in config/tour_parking.json
                           by scripts/refresh_parking.py), only when it is within 300 m of the trailhead.
directions_link(lat, lon)  Google Maps driving directions to the parking lot or trailhead.
No GPX files: onX and CalTopo routes are licensed or user content and are not republished
(Dave 11/25/2026: "find real gpx files on onx,caltopo or dont include them").
nwac_map_svg(snap, root)   NWAC forecast zones colored by the snapshot's map-layer danger.
                           Zone shapes come from NWAC's public map layer, cached in
                           config/nwac_zones.geojson (fetched once, refreshed with --refresh-nwac-zones).
"""
import json
import math
import os
import urllib.request
from xml.sax.saxutils import escape  # noqa: F401  (NWAC map labels)

NWAC_LAYER = "https://api.avalanche.org/v2/public/products/map-layer/NWAC"

# North American danger scale, same colors as the page's --d0..--d5 tokens
DANGER = {
    -1: ("No rating", "#3a3f46", "#eef2f0"), 0: ("No rating", "#3a3f46", "#eef2f0"),
    1: ("Low", "#50b848", "#121417"), 2: ("Moderate", "#fff200", "#121417"),
    3: ("Considerable", "#f7941e", "#121417"), 4: ("High", "#ed1c24", "#ffffff"),
    5: ("Extreme", "#111111", "#ffffff"),
}

# Short on-map names. (name, dx, dy, anchor): dx/dy move the label from the zone's centroid in
# viewBox units; an anchor of "end"/"start" puts a small zone's label outside it with a leader line.
SHORT = {
    "3020": ("Olympics", 0, 0, None), "3021": ("West North", 0, 0, None), "3022": ("West Central", 0, -6, None),
    "3023": ("West South", -14, 22, None), "3024": ("Stevens", -128, 0, "end"), "3028": ("Snoqualmie", -92, 6, "end"),
    "3029": ("East North", 0, 0, None), "3030": ("East Central", 6, 46, None), "3031": ("East South", 12, -34, None),
    "3032": ("Mt Hood", 44, 0, "start"),
}


def _zoom_for(km):
    return 14 if km < 2.5 else 13 if km < 6 else 12 if km < 12 else 11


def map_links(th, ob):
    """CalTopo and onX links that open on the tour: centered between trailhead and objective."""
    ob = ob or th
    lat, lon = round((th[0] + ob[0]) / 2, 4), round((th[1] + ob[1]) / 2, 4)
    km = math.hypot((ob[0] - th[0]) * 111.0, (ob[1] - th[1]) * 111.0 * math.cos(math.radians(lat)))
    z = _zoom_for(km)
    return [
        {"label": "onX map", "url": f"https://backcountry.onxmaps.com/backcountry/map#{z}/{lat}/{lon}"},
        {"label": "CalTopo", "url": f"https://caltopo.com/map.html#ll={lat},{lon}&z={z}&b=mbt"},
    ]


PARKING_MAX_M = 300  # farther lots may belong to another trailhead, so they are not shown


def parking_for(th, cache):
    """Nearest OpenStreetMap parking lot to a trailhead, from config/tour_parking.json, or None."""
    lot = ((cache or {}).get("trailheads") or {}).get(f"{round(th[0], 4)},{round(th[1], 4)}")
    if not lot or lot.get("dist_m", 9999) > PARKING_MAX_M:
        return None
    name = (lot.get("name") or "").strip()
    if not name:
        name = "Parking lot"
    elif len(name) <= 2:
        name = f"Lot {name}"
    return {"name": name, "lat": lot["lat"], "lon": lot["lon"], "osm": lot.get("osm")}


def directions_link(lat, lon, approximate=False):
    """Google Maps driving directions to a point (Google Maps URLs, api=1)."""
    return {"label": "Directions", "approximate": approximate,
            "url": f"https://www.google.com/maps/dir/?api=1&destination={lat},{lon}&travelmode=driving"}


def tour_length(zone_id, name, cache):
    """Length of a tour from its parking lot (Dave, 12/09/2026), from config/tour_lengths.json
    (built by scripts/refresh_lengths.py), or None when the tour is not in the cache."""
    v = ((cache or {}).get("tours") or {}).get(f"{zone_id}::{name}")
    if not v:
        return None
    return {"mi": v["round_trip_mi"], "climb_ft": v["climb_ft"], "from": v["from"], "lift": bool(v.get("lift"))}


def length_text(L):
    """'about 5.8 mi round trip from the lot, 3,200 ft up' for the report."""
    if not L:
        return "length not mapped"
    return (f'about {L["mi"]:g} mi round trip from the {L["from"]}, {L["climb_ft"]:,} ft up'
            + (" (less with the lift)" if L.get("lift") else ""))


# ---------------------------------------------------------------- NWAC zone map

def nwac_geometry(root, refresh=False):
    path = os.path.join(root, "config", "nwac_zones.geojson")
    if os.path.exists(path) and not refresh:
        return json.load(open(path, encoding="utf-8"))
    req = urllib.request.Request(NWAC_LAYER, headers={"User-Agent": "backcountry-ski-skill"})
    with urllib.request.urlopen(req, timeout=20) as r:
        layer = json.load(r)
    feats = []
    for f in layer.get("features", []):
        g = f["geometry"]
        rnd = lambda ring: [[round(x, 4), round(y, 4)] for x, y in ring]  # noqa: E731
        if g["type"] == "Polygon":
            coords = [rnd(r) for r in g["coordinates"]]
        else:
            coords = [[rnd(r) for r in poly] for poly in g["coordinates"]]
        feats.append({"type": "Feature", "id": str(f["id"]),
                      "properties": {"name": f["properties"].get("name")},
                      "geometry": {"type": g["type"], "coordinates": coords}})
    geo = {"type": "FeatureCollection", "_source": NWAC_LAYER, "features": feats}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(geo, fh, separators=(",", ":"))
    return geo


def _rings(g):
    return g["coordinates"] if g["type"] == "Polygon" else [r for poly in g["coordinates"] for r in poly]


def nwac_map_svg(snap, root, width=600):
    geo = nwac_geometry(root)
    layer = ((snap.get("nwac") or {}).get("map_layer")) or {}
    pts = [p for f in geo["features"] for r in _rings(f["geometry"]) for p in r]
    lon0, lon1 = min(p[0] for p in pts) - 0.15, max(p[0] for p in pts) + 0.15
    lat0, lat1 = min(p[1] for p in pts) - 0.12, max(p[1] for p in pts) + 0.12
    kx = math.cos(math.radians((lat0 + lat1) / 2))
    s = width / ((lon1 - lon0) * kx)
    height = round((lat1 - lat0) * s)

    def xy(lon, lat):
        return round((lon - lon0) * kx * s, 1), round((lat1 - lat) * s, 1)

    def path(rings):
        return " ".join("M" + " L".join(f"{x},{y}" for x, y in (xy(*p) for p in r)) + "Z" for r in rings if len(r) > 2)

    # state outlines for orientation, from the cached basemap
    base = ""
    bm_path = os.path.join(root, "config", "basemap.json")
    if os.path.exists(bm_path):
        bm = json.load(open(bm_path, encoding="utf-8"))
        def flat(x):  # any nesting of polygons down to rings of [lon, lat]; empty lists drop out
            if not x:
                return []
            if isinstance(x[0], list) and x[0] and isinstance(x[0][0], (int, float)):
                return [x]
            return [r for y in x if isinstance(y, list) for r in flat(y)]
        for _, rings in (bm.get("states") or {}).items():
            d = path(flat(rings))
            if d:
                base += f'<path d="{d}" fill="none" stroke="#eef2f0" stroke-opacity=".22" stroke-width="1.2"/>'

    shapes, labels, used = "", "", set()
    for f in geo["features"]:
        zid = str(f["id"])
        lvl = (layer.get(zid) or {}).get("danger_level")
        lvl = lvl if isinstance(lvl, int) and lvl in DANGER else -1
        name, fill, ink = DANGER[lvl]
        used.add(lvl if lvl > 0 else -1)
        rings = _rings(f["geometry"])
        shapes += (f'<path d="{path(rings)}" fill="{fill}" stroke="#eef2f0" stroke-opacity=".75" '
                   f'stroke-width="1.4" stroke-linejoin="round"><title>{escape(f["properties"]["name"])}: {name}</title></path>')
        # label at the ring's area centroid
        ring = max(rings, key=len)
        P = [xy(*p) for p in ring]
        A = cx = cy = 0.0
        for (x1, y1), (x2, y2) in zip(P, P[1:] + P[:1]):
            c = x1 * y2 - x2 * y1
            A += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c
        if A:
            cx, cy = cx / (3 * A), cy / (3 * A)
        short, dx, dy, anchor = SHORT.get(zid, (f["properties"]["name"], 0, 0, None))
        lx, ly = round(cx + dx), round(cy + dy)
        if anchor:  # outside label on the dark background, with a leader for the far ones
            if abs(dx) > 60:
                gap = 6 if anchor == "end" else -6
                labels += (f'<line x1="{lx + gap}" y1="{ly}" x2="{round(cx) - (14 if dx < 0 else -14)}" y2="{round(cy)}" '
                           f'stroke="#eef2f0" stroke-width="1.6" paint-order="normal"/>')
            labels += (f'<text x="{lx}" y="{ly}" fill="#eef2f0" text-anchor="{anchor}" '
                       f'dominant-baseline="middle">{escape(short)}</text>')
        else:
            labels += (f'<text x="{lx}" y="{ly}" fill="#ffffff" text-anchor="middle" '
                       f'dominant-baseline="middle">{escape(short)}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="NWAC avalanche forecast zones colored by danger">'
            f'<g>{base}</g><g>{shapes}</g>'
            f'<g font-family="Archivo, \'Arial Narrow\', sans-serif" font-weight="800" font-size="27" stroke="#121417" stroke-width="5" paint-order="stroke" stroke-linejoin="round" '
            f'letter-spacing=".02em" style="font-stretch:75%">{labels}</g></svg>'), sorted(used)
