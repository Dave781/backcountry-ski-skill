#!/usr/bin/env python3
"""render_report.py - build the weekly HTML report (charts + links) from a conditions
snapshot and Claude's picks file.

  python3 scripts/render_report.py [--date YYYY-MM-DD] [--snapshot PATH] [--picks PATH] [--out PATH]

Inputs : data/<date>-conditions.json (from fetch_conditions.py), config/zones.json,
         config/sources.json, reports/<date>-picks.json (optional, written by Claude).
Outputs: reports/<date>-weekly.html and a copy at reports/latest.html. Prints the path.

The page is a self-contained fragment (no <html>/<body>), pure ASCII, so the same file
opens locally and publishes as a claude.ai Artifact. Stdlib only.
"""
import argparse
import datetime as dt
import glob
import html
import json
import os
import re
import shutil
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_extras as sx  # noqa: E402  (tour length from the parking lot)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = ZoneInfo("America/Los_Angeles")
E = html.escape
BANDS = ("lower", "middle", "upper")
BAND_HEAD = {"lower": "Lwr", "middle": "Mid", "upper": "Upr"}
DSHORT = {1: "Low", 2: "Mod", 3: "Cons", 4: "High", 5: "Ext"}
DFULL = {1: "Low", 2: "Moderate", 3: "Considerable", 4: "High", 5: "Extreme"}


# ------------------------------------------------------------------ small helpers
def d(s):
    return dt.date.fromisoformat(str(s)[:10])


def mdy(x):
    return x.strftime("%m/%d/%Y")


def md(x):
    return x.strftime("%m/%d")


def dow_md(x):
    return x.strftime("%a %m/%d")


def num(v, nd=0):
    if v is None:
        return "n/a"
    return f"{v:,.{nd}f}"


def link(url, text, cls=""):
    c = f' class="{cls}"' if cls else ""
    return f'<a{c} href="{E(url, quote=True)}" target="_blank" rel="noopener">{E(str(text))}</a>'


def tip(text):
    return f' data-tip="{E(text, quote=True)}" tabindex="0"'


def rich(text):
    """Escape, then turn [label](https://url) into a link."""
    s = E(str(text or ""))
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
                  lambda m: f'<a href="{m.group(2)}" target="_blank" rel="noopener">{m.group(1)}</a>', s)


def chip(level):
    if level in DSHORT:
        return f'<span class="chip d{level}">{DSHORT[level]}</span>'
    return '<span class="chip d0">n/r</span>'


def details(title, head, rows):
    th = "".join(f"<th>{E(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (f'<details class="tv"><summary>{E(title)}</summary><div class="scroll"><table class="plain">'
            f"<thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div></details>")


# ------------------------------------------------------------------------ sections
def nwac_days(fcs):
    pubs = [f.get("published") for f in fcs.values()
            if f.get("product_type", "forecast") == "forecast" and f.get("published")]
    if not pubs:
        return None
    p = dt.datetime.fromisoformat(max(pubs).replace("Z", "+00:00")).astimezone(TZ)
    d1 = p.date() + dt.timedelta(days=1 if p.hour >= 12 else 0)
    return p, d1, d1 + dt.timedelta(days=1)


def sec_danger(snap, zcfg, picks):
    rk = snap.get("avalanche_ranking") or {}
    fcs = (snap.get("nwac") or {}).get("forecasts") or {}
    src = link("https://nwac.us/forecasts/avalanche", "nwac.us")
    wx = picks.get("nwac_weather_note")
    wxline = f'<p class="line"><b>Mountain weather (NWAC):</b> {rich(wx)}</p>' if wx else ""
    note = picks.get("nwac_note")
    noteline = f'<p class="line">{rich(note)}</p>' if note else ""
    if not rk.get("any_rated"):
        f = next(iter(fcs.values()), {})
        bits = []
        if f:
            exp = f.get("expires")
            when = ""
            if exp:
                e = dt.datetime.fromisoformat(exp.replace("Z", "+00:00")).astimezone(TZ)
                when = f", in effect until {e.strftime('%a %m/%d %I:%M %p').replace(' 0', ' ')}"
            bits.append(f"NWAC's current product is a seasonal {E(f.get('product_type', 'statement'))}{when}.")
            txt = (f.get("hazard_discussion") or f.get("bottom_line") or "").strip()
            if txt:
                keep = ""
                for sent in re.split(r"(?<=[.!?])\s+", txt):
                    if len(keep) + len(sent) > 300:
                        break
                    keep = (keep + " " + sent).strip()
                if keep:
                    bits.append("NWAC: " + E(keep))
        return ('<section id="nwac"><h2>Avalanche danger (NWAC)</h2>'
                '<div class="callout"><strong>No danger ratings published yet.</strong> '
                'Every zone is unrated, which is not the same as Low. There is no avalanche ranking this week. '
                + " ".join(bits) + f' <span class="src">Source: {src}</span></div>{noteline}{wxline}</section>')

    days = nwac_days(fcs)
    if days:
        p, d1, d2 = days
        h1, h2 = dow_md(d1), dow_md(d2)
        pub = f"Published {p.strftime('%a %m/%d %I:%M %p').replace(' 0', ' ')}."
    else:
        h1, h2, pub = "Day 1", "Day 2", ""
    rows, plist = [], []
    for r in rk.get("zones", []):
        z = zcfg.get(r["zone_id"], {})
        bands = z.get("nwac_bands_ft") or {}
        cells = []
        for label, lv in ((h1, r.get("by_band_today") or {}), (h2, r.get("by_band_tomorrow") or {})):
            for b in BANDS:
                v = lv.get(b)
                rng = f" ({bands[b][0]:,}-{bands[b][1]:,} ft)" if b in bands else ""
                t = f"{z.get('short', r['zone'])}, {b} elevations{rng}, {label}: {DFULL.get(v, 'no rating')}"
                txt = DSHORT.get(v, "n/r")
                cells.append(f'<td class="dc d{v if v in DSHORT else 0}{" gap" if b == "lower" else ""}"{tip(t)}>{txt}</td>')
        probs = "; ".join(r.get("problems") or []) or "No problems listed"
        plist.append(f'<li><b>{r["rank"]}. {E(z.get("short", r["zone"]))}</b> ({r["drive_hours"]:g} h): {E(probs)}</li>')
        rows.append(
            f'<tr><th scope="row" class="zn"><span class="rk">{r["rank"]}</span>'
            f'<span>{link(z.get("nwac_url", "https://nwac.us"), z.get("short", r["zone"]))}'
            f'<small class="pb">{E(probs)}</small></span></th>{"".join(cells)}'
            f'<td class="drv">{r["drive_hours"]:g} h</td></tr>')
    sub = "".join(f"<th>{BAND_HEAD[b]}</th>" for b in BANDS) * 2
    legend = "".join(f'<span class="chip d{k}">{DFULL[k]}</span>' for k in DSHORT) + '<span class="chip d0">n/r = no rating</span>'
    return (f'<section id="nwac"><h2>Avalanche danger by zone (NWAC)</h2>'
            f'<p class="sub">Ranked lowest danger first. Ties break on avalanche problems, then drive time. '
            f'Columns are NWAC elevation bands. {E(pub)} <span class="src">Source: {src}</span></p>'
            f'<figure class="panel"><div class="scroll"><table class="dz"><thead>'
            f'<tr><th rowspan="2" class="zn">Zone</th><th colspan="3" class="gap">{E(h1)}</th>'
            f'<th colspan="3" class="gap">{E(h2)}</th><th rowspan="2" class="drv">Drive</th></tr><tr>{sub}</tr>'
            f'</thead><tbody>{"".join(rows)}</tbody></table></div>'
            f'<div class="legend">{legend}</div><ul class="dzp plainlist">{"".join(plist)}</ul></figure>{noteline}{wxline}</section>')


def sec_picks(snap, zcfg, picks):
    rk = snap.get("avalanche_ranking") or {}
    tours = {t["tour"]: t for t in rk.get("tours", [])}
    out = ['<section id="picks"><h2>Picks</h2>']
    plist = picks.get("picks") or []
    if not plist:
        out.append(f'<div class="callout"><strong>No tour recommended this week.</strong> {rich(picks.get("no_pick_reason", ""))}</div>')
    else:
        out.append('<ol class="picks">')
        for p in plist:
            name = p.get("tour", "")
            t = tours.get(name) or next((v for k, v in tours.items() if name.lower() in k.lower()), None)
            z = zcfg.get((t or {}).get("zone_id") or p.get("zone_id", ""), {})
            tcfg = next((x for x in z.get("tours", []) if x["name"] == (t or {}).get("tour")), {})
            th = tcfg.get("trailhead")
            title = link(f"https://caltopo.com/map.html#ll={th[0]},{th[1]}&z=14&b=mbt", name) if th else E(name)
            meta = []
            if t:
                meta.append(f'NWAC rank {t["rank"]}')
                meta.append(f'{chip(t.get("danger_today"))} to {chip(t.get("danger_tomorrow"))}')
                meta.append(E(", ".join(t.get("bands", [])) + " bands"))
            if z:
                meta.append(link(z.get("nwac_url", "#"), z.get("short", "")) + f' {z.get("drive_hours", 0):g} h')
            if tcfg.get("aspects"):
                meta.append(E("/".join(tcfg["aspects"]) + f', {tcfg["elev_ft"][0]:,}-{tcfg["elev_ft"][1]:,} ft'))
            if th:
                meta.append(tour_len(z, tcfg))
            lines = "".join(f"<li><b>{lab}:</b> {rich(p[k])}</li>" for k, lab in
                            (("why", "Why"), ("snow", "Snow"), ("avalanche", "Avalanche"), ("watch", "Watch")) if p.get(k))
            out.append(f'<li><div class="pt">{title}</div><div class="pm">{" &middot; ".join(meta)}</div><ul>{lines}</ul></li>')
        out.append("</ol>")
    rem = picks.get("removed") or []
    if rem:
        out.append('<p class="line"><b>Removed:</b> ' + "; ".join(f'{E(r.get("what", ""))} ({rich(r.get("why", ""))})' for r in rem) + "</p>")
    out.append("</section>")
    return "".join(out)


ATES_LABEL = {1: "Simple", 2: "Challenging", 3: "Complex"}
# where each zone's label sits relative to its marker: (dx, dy, text-anchor)
MAP_LABEL = {"snoqualmie": (-10, 4, "end"), "stevens": (10, -3, "start"), "blewett_mission": (-10, 12, "end"),
             "crystal": (10, 2, "start"), "rainier_paradise": (-10, 6, "end"), "white_pass": (10, 9, "start"),
             "baker": (10, 4, "start"), "hurricane_ridge": (0, 21, "middle"), "washington_pass": (-10, -6, "end")}


def sec_map(snap, zcfg, picks, basemap, home):
    """Self-contained SVG map: state outlines, sketch roads, peaks, home, one numbered marker
    per zone (NWAC rank, danger color) and a dot per tour trailhead."""
    if not basemap:
        return ""
    import math
    v = basemap["view"]
    W = 400.0
    kx = W / ((v["east"] - v["west"]) * math.cos(math.radians((v["south"] + v["north"]) / 2)))
    cosl = math.cos(math.radians((v["south"] + v["north"]) / 2))
    H = (v["north"] - v["south"]) * kx

    def xy(lon, lat):
        return (lon - v["west"]) * cosl * kx, (v["north"] - lat) * kx

    def path(pts, close=False):
        d_ = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in (xy(lo, la) for lo, la in pts))
        return d_ + ("Z" if close else "")

    g = []
    for st in ("OR", "WA"):
        for ring in basemap["states"].get(st, []):
            g.append(f'<path class="land" d="{path(ring, True)}"/>')
    for name, pts in basemap["roads"].items():
        g.append(f'<path class="road" d="{path(pts)}"><title>{E(name)} (approximate)</title></path>')
    for name, lo, la in basemap["peaks"]:
        x, y = xy(lo, la)
        g.append(f'<path class="peak" d="M{x:.1f},{y - 5:.1f} L{x + 4.5:.1f},{y + 3:.1f} L{x - 4.5:.1f},{y + 3:.1f}Z"{tip(name)}/>')
    rk = snap.get("avalanche_ranking") or {}
    zrank = {r["zone_id"]: r for r in rk.get("zones", [])}
    sn = {s_["triplet"]: s_ for s_ in (snap.get("snotel") or []) if isinstance(s_, dict) and s_.get("triplet")}
    pick_names = [p.get("tour") for p in (picks.get("picks") or [])]
    dots, marks, pins = [], [], []
    for zid, z in zcfg.items():
        thr = z.get("skiable_depth_in") or {}
        dep = (sn.get(thr.get("station")) or {}).get("depth_in")
        thin = dep is not None and thr and dep < thr["min"]
        for t in z.get("tours", []):
            ob = t.get("objective") or t["trailhead"]
            x, y = xy(ob[1], ob[0])
            ates = f', {ATES_LABEL[t["ates"]].lower()} terrain' if t.get("ates") in ATES_LABEL else ""
            dots.append(f'<circle class="td{" off" if thin or z.get("tier") == "spring_only" else ""}" cx="{x:.1f}" cy="{y:.1f}" r="2.6"'
                        + tip(f'{t["name"]} ({z.get("short", "")}{ates})') + "/>")
            if t["name"] in pick_names:
                n = pick_names.index(t["name"]) + 1
                pins.append(f'<g{tip(f"Pick {n}: " + t["name"])}><circle class="pin" cx="{x:.1f}" cy="{y:.1f}" r="8"/>'
                            f'<text class="pint" x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="middle">{n}</text></g>')
        r = zrank.get(zid) or {}
        lv = r.get("danger_tomorrow") if r.get("danger_tomorrow") is not None else r.get("danger_today")
        x, y = xy(z["nws"]["lon"], z["nws"]["lat"])
        dx, dy, anchor = MAP_LABEL.get(zid, (10, 4, "start"))
        nm = z.get("short", z["name"])
        tp = (f'{nm}: NWAC rank {r.get("rank", "n/a")}, {DFULL.get(lv, "no rating")}; {z.get("drive_hours", 0):g} h drive; '
              f'{len(z.get("tours", []))} tours' + (f'; {dep:g} in at the zone station' if dep is not None else ""))
        marks.append(f'<g{tip(tp)}><circle class="zm d{lv if lv in DSHORT else 0}" cx="{x:.1f}" cy="{y:.1f}" r="7.5"/>'
                     f'<text class="zn{" lt" if lv in (4, 5) else ""}" x="{x:.1f}" y="{y + 3.5:.1f}" text-anchor="middle">{r.get("rank", "")}</text>'
                     f'<text class="zl" x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{anchor}">{E(nm)}</text></g>')
    # close-up per zone: trailhead (square) to objective (numbered by NWAC tour rank)
    trank = {(r["zone_id"], r["tour"]): r["rank"] for r in rk.get("tours", [])}
    insets = []
    order = [r["zone_id"] for r in rk.get("zones", []) if r["zone_id"] in zcfg] or list(zcfg)
    for zid in order:
        z = zcfg[zid]
        pts = [(t["trailhead"], t.get("objective") or t["trailhead"], t) for t in z.get("tours", [])]
        if not pts:
            continue
        lats = [p[0] for a, b, _ in pts for p in (a, b)]
        lons = [p[1] for a, b, _ in pts for p in (a, b)]
        clat = math.cos(math.radians(sum(lats) / len(lats)))
        span_km = max((max(lats) - min(lats)) * 111.0, (max(lons) - min(lons)) * 111.0 * clat, 2.0)
        size, pad = 170.0, 20.0
        k = (size - 2 * pad) / span_km
        mlat, mlon = (max(lats) + min(lats)) / 2, (max(lons) + min(lons)) / 2

        def q(pt, k=k, mlat=mlat, mlon=mlon, clat=clat, size=size):
            return (size / 2 + (pt[1] - mlon) * 111.0 * clat * k, size / 2 - (pt[0] - mlat) * 111.0 * k)

        body = []
        for a, b, t in pts:
            (x1, y1), (x2, y2) = q(a), q(b)
            body.append(f'<line class="il" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"/>')
        for a in {tuple(a) for a, _, _ in pts}:
            x1, y1 = q(a)
            body.append(f'<rect class="ith" x="{x1 - 3:.1f}" y="{y1 - 3:.1f}" width="6" height="6"{tip("Trailhead")}/>')
        for a, b, t in sorted(pts, key=lambda p: -trank.get((zid, p[2]["name"]), 0)):
            x2, y2 = q(b)
            n = trank.get((zid, t["name"]), "")
            ates = f', {ATES_LABEL[t["ates"]].lower()} terrain' if t.get("ates") in ATES_LABEL else ""
            body.append(f'<g{tip(f"{n}. " + t["name"] + ates)}><circle class="io a{t.get("ates") or 0}" cx="{x2:.1f}" cy="{y2:.1f}" r="7.5"/>'
                        f'<text class="in" x="{x2:.1f}" y="{y2 + 3.2:.1f}" text-anchor="middle">{n}</text></g>')
        mi = next(m for m in (10, 5, 2, 1, 0.5) if m * 1.609 * k <= 60)
        bar = mi * 1.609 * k
        body.append(f'<line class="isb" x1="8" y1="{size - 8:.0f}" x2="{8 + bar:.1f}" y2="{size - 8:.0f}"/>'
                    f'<text class="ist" x="{12 + bar:.1f}" y="{size - 5:.0f}">{mi:g} mi</text>')
        insets.append(f'<figure class="inset"><svg class="imap" viewBox="0 0 {size:.0f} {size:.0f}" role="img" aria-label="{E(z.get("short", ""))} tours">'
                      f'{"".join(body)}</svg><figcaption>{E(z.get("short", z["name"]))} &middot; {z.get("drive_hours", 0):g} h</figcaption></figure>')
    hx, hy = xy(home["lon"], home["lat"])
    homeg = (f'<g{tip(home.get("name", "Home"))}><rect class="home" x="{hx - 4:.1f}" y="{hy - 4:.1f}" width="8" height="8" transform="rotate(45 {hx:.1f} {hy:.1f})"/>'
             f'<text class="zl" x="{hx - 9:.1f}" y="{hy + 4:.1f}" text-anchor="end">{E(home.get("name", "Home"))}</text></g>')
    bx, by = xy(-121.9, 49.08)
    svg = (f'<svg class="map" viewBox="0 0 {W:.0f} {H:.0f}" role="img" aria-label="Map of western Washington with the ski touring zones and tour trailheads">'
           f'{"".join(g)}<text class="geo" x="{bx:.1f}" y="{by:.1f}" text-anchor="middle">British Columbia</text>'
           f'{"".join(dots)}{homeg}{"".join(marks)}{"".join(pins)}</svg>')
    legend = ('<span class="key"><i class="k zk"></i>zone, numbered by NWAC rank and colored by danger '
              '<i class="k tk"></i>tour trailhead <i class="k tk off"></i>not in play <i class="k rd"></i>highway sketch</span>')
    rated = "".join(f'<span class="chip d{k}">{DFULL[k]}</span>' for k in DSHORT) + '<span class="chip d0">no rating</span>'
    trows = [[E(z.get("short", "")), E(t["name"]), f'{t["trailhead"][0]:.4f}, {t["trailhead"][1]:.4f}']
             for z in zcfg.values() for t in z.get("tours", [])]
    return (f'<section id="map"><h2>Map</h2><p class="sub">Every tour in the catalog, by trailhead. Hover or tap a marker for details. '
            f'Trailhead positions are approximate.{legend}</p>'
            f'<figure class="panel">{svg}<div class="legend">{rated}</div>'
            f'<p class="sub">Close-ups by zone, north up. Numbers match the Recommended tours list. '
            f'<span class="key"><i class="k ith"></i>trailhead <span class="ates a1">Simple</span> <span class="ates a2">Challenging</span> '
            f'<span class="ates a3">Complex</span> <i class="k zk"></i>no terrain rating</span></p>'
            f'<div class="insets">{"".join(insets)}</div>'
            f'{details("Table: trailhead coordinates", ["Zone", "Tour", "Lat, lon"], trows)}</figure></section>')


def sec_tours(snap, zcfg, strava, onxcat, show=12):
    """Every catalog tour in NWAC rank order, in-play tours first, with terrain rating,
    Strava history and planning links."""
    rk = snap.get("avalanche_ranking") or {}
    rows = rk.get("tours") or []
    if not rows:
        return ""
    sn = {s["triplet"]: s for s in (snap.get("snotel") or []) if isinstance(s, dict) and s.get("triplet")}
    month = d(snap["date"]).month
    hist = (strava or {}).get("tours") or {}
    regions = {r["slug"]: r for r in (onxcat or {}).get("regions", [])}
    items = []
    for r in rows:
        z = zcfg.get(r["zone_id"]) or {}
        t = next((x for x in z.get("tours", []) if x["name"] == r["tour"]), None)
        if not t:
            continue
        thr = z.get("skiable_depth_in") or {}
        st_row = sn.get(thr.get("station"))
        dep = st_row.get("depth_in") if st_row else None
        lv = max([v for v in (r.get("danger_today"), r.get("danger_tomorrow")) if v] or [0])
        blocked = road_block(snap, z, t, month)
        if blocked:
            status = (blocked, "off", 3)
        elif lv >= 4:
            status = ("do not tour", "bad", 2)
        elif dep is not None and thr and dep < thr["min"]:
            status = ("too thin", "bad", 2)
        elif dep is not None and thr and dep < thr["good"]:
            status = ("thin base", "warn", 0)
        else:
            status = ("in play", "ok", 0)
        items.append((status[2], r["rank"], r, z, t, status))
    items.sort(key=lambda x: (x[0], x[1]))

    def row(r, z, t, status):
        th = t["trailhead"]
        name = link(f"https://caltopo.com/map.html#ll={th[0]},{th[1]}&z=14&b=mbt", t["name"])
        meta = [f'{E(z.get("short", ""))} {z.get("drive_hours", 0):g} h',
                E("/".join(t.get("aspects", [])) + f', {t["elev_ft"][0]:,}-{t["elev_ft"][1]:,} ft'),
                tour_len(z, t)]
        if t.get("ates"):
            ox = t.get("onx") or {}
            tp = (f'Avalanche terrain rating {t["ates"]} of 3: {ATES_LABEL.get(t["ates"], "")}. '
                  f'From the onX Backcountry and Beacon Guidebooks zone {ox.get("zone", "")}.')
            meta.append(f'<span class="ates a{t["ates"]}"{tip(tp)}>{ATES_LABEL.get(t["ates"], "ATES")} terrain</span>')
        if t.get("kind"):
            meta.append(E(t["kind"]))
        if t.get("guide_level"):
            meta.append(E(f'guide level: {t["guide_level"]}'))
        if rk.get("any_rated"):
            meta.append(f'{chip(r.get("danger_today"))} to {chip(r.get("danger_tomorrow"))}')
        if strava is not None:
            h = hist.get(f'{z["id"]}::{t["name"]}')
            if h:
                meta.append(f'<span class="you">you: {h["days"]}x, last {d(h["last"]).strftime("%m/%Y")}</span>')
            else:
                meta.append('<span class="you new">new to you</span>')
        links = []
        ox = t.get("onx")
        if ox and ox.get("region") in regions:
            links.append(link(regions[ox["region"]]["url"], f'onX: {ox["zone"]}'))
        if t.get("peak"):
            links.append(link("https://www.peakbagger.com/search.aspx?tid=S&ss=" + t["peak"].replace(" ", "+"), "Peakbagger"))
        for extra in t.get("links") or []:
            links.append(link(extra["url"], extra["label"]))
        if z.get("kyle_url"):
            links.append(link(z["kyle_url"], "Kyle Miller reports"))
        return (f'<li><div class="t1"><span class="rk">{r["rank"]}</span><span class="tn">{name} '
                f'<span class="st {status[1]}">{status[0]}</span></span></div>'
                f'<div class="t2">{" &middot; ".join(meta)}</div>'
                + (f'<div class="t2">{" &middot; ".join(links)}</div>' if links else "") + "</li>")

    lis = [row(r, z, t, status) for _, _, r, z, t, status in items]
    in_play = sum(1 for it in items if it[0] == 0)
    lead = (f"{in_play} of {len(items)} tours are in play." if in_play else
            "Nothing is in play yet: every zone is below its minimum base. The order shows what ranks first once the snow arrives.")
    you = ""
    if strava:
        tt = strava.get("totals") or {}
        top = sorted(hist.values(), key=lambda x: -x["days"])[:3]
        you = (f' Your Strava history: {tt.get("backcountry_days_in_zones", 0)} backcountry days and '
               f'{tt.get("resort_days_in_radius", 0)} resort days in these zones. Most skied: '
               + ", ".join(f'{x["tour"].split(" (")[0].split(" / ")[0]} {x["days"]}x' for x in top) + ".")
    rest = (f'<details class="tv"><summary>Show the other {len(lis) - show} tours</summary><ul class="tl">{"".join(lis[show:])}</ul></details>'
            if len(lis) > show else "")
    return (f'<section id="tours"><h2>All tours</h2>'
            f'<p class="sub">{E(lead)} NWAC rank order, in-play tours first. Terrain rating is the Avalanche Terrain Exposure Scale '
            f'from {link("https://www.onxmaps.com/backcountry/skiing/washington", "onX Backcountry")} and Beacon Guidebooks: '
            f'<span class="key"><span class="ates a1">Simple</span> <span class="ates a2">Challenging</span> <span class="ates a3">Complex</span></span>. '
            f'{E(LENGTH_NOTE)} {E(you.strip())}</p>'
            f'<figure class="panel"><ul class="tl">{"".join(lis[:show])}</ul>{rest}</figure></section>')


def road_block(snap, z, t, month):
    """None if the tour is reachable, else a short reason. Road-gated zones and tours follow the
    live WSDOT pass status; without the feed they fall back to the spring-only rule."""
    gate = t.get("road_gate") or z.get("road_gate")
    if gate:
        w = snap.get("wsdot")
        if isinstance(w, list):
            hit = next((p for p in w if gate["wsdot_pass"].lower() in (p.get("pass") or "").lower()), None)
            if hit:
                txt = ((hit.get("road") or "") + " " + " ".join(hit.get("restrictions") or [])).lower()
                return "road closed (WSDOT)" if "closed" in txt else None
        return None if month in (4, 5, 6, 7) else "spring only (road status unknown)"
    if (z.get("tier") == "spring_only" or t.get("season") == "spring") and month not in (4, 5, 6, 7):
        return "spring only"
    return None


def tour_geojson_url(zcfg):
    """Link that opens every tour on geojson.io (a real slippy map). The data rides in the URL
    fragment, so nothing is uploaded."""
    import urllib.parse
    feats = []
    for z in zcfg.values():
        for t in z.get("tours", []):
            ob = t.get("objective") or t["trailhead"]
            feats.append({"type": "Feature", "properties": {"name": t["name"], "zone": z.get("short", "")},
                          "geometry": {"type": "Point", "coordinates": [round(ob[1], 4), round(ob[0], 4)]}})
    gj = json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":"))
    return "https://geojson.io/#data=data:application/json," + urllib.parse.quote(gj, safe="")


def write_gpx(zcfg, path):
    w = ['<?xml version="1.0" encoding="UTF-8"?>', '<gpx version="1.1" creator="backcountry-ski-skill" xmlns="http://www.topografix.com/GPX/1/1">']
    for z in zcfg.values():
        for t in z.get("tours", []):
            ob = t.get("objective") or t["trailhead"]
            w.append(f'<wpt lat="{t["trailhead"][0]}" lon="{t["trailhead"][1]}"><name>{E(t["name"])} (trailhead)</name><desc>{E(z.get("short", ""))}. Approximate.</desc></wpt>')
            w.append(f'<wpt lat="{ob[0]}" lon="{ob[1]}"><name>{E(t["name"])}</name><desc>{E(z.get("short", ""))} objective. Approximate. {E(t.get("hazards", ""))}</desc></wpt>')
    w.append("</gpx>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(w) + "\n")


_LENGTHS = None


def tour_len(z, t):
    """'about 5.8 mi round trip from the lot, 3,200 ft up' (Dave, 12/09/2026)."""
    global _LENGTHS
    if _LENGTHS is None:
        path = os.path.join(ROOT, "config", "tour_lengths.json")
        _LENGTHS = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    return E(sx.length_text(sx.tour_length(z.get("id"), t["name"], _LENGTHS)))


LENGTH_NOTE = ("Length is an estimated round trip for one lap from the parking lot (the approximate trailhead when no lot "
               "is mapped), along mapped trails and then cross-country.")


def weekend_rows(snap, zcfg):
    """Per tour: status for the coming Saturday. In-play tours keep NWAC rank order; the rest
    sort by how close the zone's projected base is to its minimum."""
    rk = snap.get("avalanche_ranking") or {}
    sn = {s_["triplet"]: s_ for s_ in (snap.get("snotel") or []) if isinstance(s_, dict) and s_.get("triplet")}
    today = d(snap["date"])
    sat = today + dt.timedelta(days=(5 - today.weekday()) % 7)
    month = today.month
    out = []
    for r in rk.get("tours", []):
        z = zcfg.get(r["zone_id"]) or {}
        t = next((x for x in z.get("tours", []) if x["name"] == r["tour"]), None)
        if not t:
            continue
        thr = z.get("skiable_depth_in") or {}
        st_row = sn.get(thr.get("station")) or {}
        dep = st_row.get("depth_in")
        new = sum(x["snow_in"] for x in ((snap.get("nws") or {}).get(z["id"], {}).get("daily") or []) if d(x["date"]) < sat)
        proj = (dep or 0) + new
        lv = max([v for v in (r.get("danger_today"), r.get("danger_tomorrow")) if v] or [0])
        cls = t.get("ates") or t.get("terrain_est")
        if road_block(snap, z, t, month):
            continue
        if lv >= 4:
            grp, status, scls = 2, "do not tour: NWAC High or above", "bad"
        elif thr and proj < thr["min"]:
            grp, status, scls = 1, f'too thin: about {proj:.0f} of {thr["min"]} in by Sat', "bad"
        elif thr and proj < thr["good"]:
            grp, status, scls = 0, f'thin base: about {proj:.0f} in by Sat', "warn"
        else:
            grp, status, scls = 0, "in play", "ok"
        ratio = proj / thr["min"] if thr else 1
        out.append({"r": r, "z": z, "t": t, "cls": cls, "grp": grp, "status": status, "scls": scls,
                    "key": (grp, r["rank"]) if grp == 0 else (grp, -ratio, r["rank"]), "st": st_row, "proj": proj, "sat": sat})
    out.sort(key=lambda x: x["key"])
    return out


def tour_links(z, t, st_row, regions, snap):
    th = t["trailhead"]
    L = [link(f"https://caltopo.com/map.html#ll={th[0]},{th[1]}&z=14&b=mbt", "CalTopo")]
    ox = t.get("onx")
    if ox and ox.get("region") in regions:
        L.append(link(regions[ox["region"]]["url"], "onX zone"))
    L.append(link(z.get("nwac_url", "https://nwac.us"), "NWAC forecast"))
    L.append(link(f'https://forecast.weather.gov/MapClick.php?lat={z["nws"]["lat"]}&lon={z["nws"]["lon"]}', "NWS forecast"))
    locs = (snap.get("opensnow") or {}).get("locations") or {}
    for slug in z.get("opensnow_slugs", []):
        if slug in locs:
            L.append(link(locs[slug]["url"], "OpenSnow"))
            break
    if st_row.get("triplet"):
        L.append(link("https://wcc.sc.egov.usda.gov/nwcc/site?sitenum=" + st_row["triplet"].split(":")[0], "SNOTEL"))
    if t.get("peak"):
        L.append(link("https://www.peakbagger.com/search.aspx?tid=S&ss=" + t["peak"].replace(" ", "+"), "Peakbagger"))
    for extra in t.get("links") or []:
        L.append(link(extra["url"], extra["label"]))
    if z.get("kyle_url"):
        L.append(link(z["kyle_url"], "Kyle Miller reports"))
    return L


def sec_backcountry(snap, zcfg, strava, onxcat):
    """Backcountry recommendations: top 5 overall, then top 5 in each drive band from Seattle
    (Dave, 12/09/2026: top 5 for each category), each with its length from the parking lot."""
    rows = weekend_rows(snap, zcfg)
    if not rows:
        return ""
    regions = {r["slug"]: r for r in (onxcat or {}).get("regions", [])}
    hist = (strava or {}).get("tours") or {}
    sat = rows[0]["sat"]
    any_play = any(x["grp"] == 0 for x in rows)

    def item(i, x):
        z, t = x["z"], x["t"]
        h = hist.get(f'{z["id"]}::{t["name"]}')
        you = (f'you: {h["days"]}x, last {d(h["last"]).strftime("%m/%Y")}' if h else "new to you") if strava is not None else ""
        c = x["cls"]
        terr = (f'<span class="ates a{c}">{ATES_LABEL[c]} terrain{"" if t.get("ates") else " (est.)"}</span>' if c in ATES_LABEL else "")
        meta = [f'{E(z.get("short", ""))} {z.get("drive_hours", 0):g} h', E("/".join(t.get("aspects", [])) + f', {t["elev_ft"][0]:,}-{t["elev_ft"][1]:,} ft'),
                tour_len(z, t)]
        if terr:
            meta.append(terr)
        meta.append(f'NWAC rank {x["r"]["rank"]}')
        if you:
            meta.append(E(you))
        return (f'<li><div class="t1"><span class="rk">{i}</span><span class="tn">{E(t["name"])} <span class="st {x["scls"]}">{E(x["status"])}</span></span></div>'
                f'<div class="t2">{" &middot; ".join(meta)}</div>'
                f'<div class="t2">{" &middot; ".join(tour_links(z, t, x["st"], regions, snap))}</div></li>')

    def block(title, sel, n):
        items = [x for x in rows if sel(x["z"].get("drive_hours", 99))][:n]
        if not items:
            return f'<h3>{E(title)}</h3><p class="sub">No tours in the catalog for this band.</p>'
        return f'<h3>{E(title)}</h3><ul class="tl">{"".join(item(i, x) for i, x in enumerate(items, 1))}</ul>'

    lead = ("In-play tours come first, in NWAC danger order." if any_play else
            "No tour meets its zone's minimum base yet, so each list runs from closest to skiable to farthest. Treat these as watch lists.")
    return (f'<section id="backcountry"><h2>Backcountry recommendations for Sat {md(sat)}</h2>'
            f'<p class="sub">{E(lead)} Drive times are from Seattle with minimal traffic. Projected base is the zone station depth plus the NWS snow forecast through Friday. '
            f'Terrain is the onX avalanche terrain rating; "est." marks my estimate where onX has none. {E(LENGTH_NOTE)} '
            f'{link(tour_geojson_url(zcfg), "Open all tours on an interactive map")} (positions approximate).</p>'
            f'<figure class="panel">{block("Top 5 overall", lambda h: h <= 6, 5)}'
            f'{block("Top 5 within 1.5 hours", lambda h: h <= 1.5, 5)}'
            f'{block("Top 5 from 1.5 to 3 hours", lambda h: 1.5 < h <= 3, 5)}'
            f'{block("Top 5 from 3 to 6 hours", lambda h: 3 < h <= 6, 5)}</figure></section>')


RESORT_DRIVE = {"crystalmountain": ("Crystal Mountain", "Ikon", 2.0), "summitatsnoqualmiealpental": ("Alpental", "Ikon", 1.0),
                "stevenspass": ("Stevens Pass", "Epic, not held", 1.75), "mtbaker": ("Mt. Baker", "none", 2.75),
                "whitepass": ("White Pass", "none", 2.75), "missionridge": ("Mission Ridge", "none", 2.75),
                "timberline": ("Timberline", "none", 4.0)}


def sec_resorts(snap, picks):
    """Resort recommendations: lift-served options ranked by snow in the next 5 days,
    Dave's passes first."""
    locs = (snap.get("opensnow") or {}).get("locations") or {}
    rows = []
    for slug, (name, pas, hrs) in RESORT_DRIVE.items():
        L = locs.get(slug)
        if not L:
            continue
        rows.append((0 if pas in ("Ikon", "EDGE Card") else 1, -(L.get("next_1_5_in") or 0), name, pas, hrs, L))
    rows.sort()
    trs = "".join(
        f'<tr><td>{link(L["url"], name)}</td><td>{E(pas)}</td><td>{hrs:g} h</td><td>{num(L.get("last_24h_in"))}</td>'
        f'<td>{num(L.get("next_1_5_in"))}</td><td>{num(L.get("next_6_10_in"))}</td><td>{E(L.get("opening") or "n/a")}</td></tr>'
        for _, _, name, pas, hrs, L in rows)
    notes = "".join(
        f'<p class="line"><b>{link(r["url"], r["name"]) if r.get("url") else E(r.get("name", ""))}</b>{" (" + E(r["pass"]) + ")" if r.get("pass") else ""}: {rich(r.get("text", ""))}</p>'
        for r in picks.get("resort") or [])
    if not rows and not notes:
        return ""
    table = (f'<figure class="panel"><div class="scroll"><table class="plain"><thead><tr><th>Resort</th><th>Pass</th><th>Drive</th><th>Last 24 h in</th>'
             f'<th>Next 1-5 d in</th><th>Next 6-10 d in</th><th>Opening</th></tr></thead><tbody>{trs}</tbody></table></div></figure>') if rows else ""
    return (f'<section id="resorts"><h2>Resort recommendations</h2><p class="sub">Your passes first, then by forecast snow in the next 5 days. '
            f'<span class="src">Source: {link("https://opensnow.com/user/favorites/locations/snow-summary", "OpenSnow")}</span></p>{notes}{table}</section>')


def sec_snow(snap, zcfg, order):
    nws = snap.get("nws") or {}
    zs = [z for z in order if (nws.get(z) or {}).get("daily")]
    if not zs:
        return ""
    days = nws[zs[0]]["daily"]
    mx = max([r["snow_in"] for z in zs for r in nws[z]["daily"]] + [1.0])
    we = [r["dow"] in ("Sat", "Sun") for r in days]
    head = "".join(f'<span class="{"we" if w else ""}">{E(r["dow"][:2])}<br>{d(r["date"]).day}</span>' for r, w in zip(days, we))
    rows, trows = [], []
    for zid in zs:
        z = zcfg[zid]
        dly = nws[zid]["daily"]
        top = max(dly, key=lambda r: r["snow_in"])
        cols = []
        for r, w in zip(dly, we):
            v = r["snow_in"]
            sl = (f'{r["snowlevel_min_ft"]:,}-{r["snowlevel_max_ft"]:,} ft' if r.get("snowlevel_min_ft") is not None else "n/a")
            t = (f'{z["short"]}, {dow_md(d(r["date"]))}: {v:.1f} in new snow, snow level {sl}, '
                 f'gusts to {num(r.get("gust_max_mph"))} mph, sky {num(r.get("sky_avg_pct"))}% covered')
            bar = f'<i style="height:{max(v / mx * 72, 3):.1f}%"></i>' if v >= 0.05 else ""
            lab = f'<b style="bottom:calc({v / mx * 72:.1f}% + 2px)">{v:.1f}</b>' if (r is top and v >= 0.5) else ""
            cols.append(f'<span class="col{" we" if w else ""}"{tip(t)}>{bar}{lab}</span>')
        tot = sum(r["snow_in"] for r in dly)
        pt = z["nws"]
        url = f'https://forecast.weather.gov/MapClick.php?lat={pt["lat"]}&lon={pt["lon"]}'
        rows.append(f'<div class="sm-r">{link(url, z["short"], "nm")}<div class="sm-c">{"".join(cols)}</div>'
                    f'<span class="tot">{tot:.1f} in</span></div>')
        trows.append([E(z["short"])] + [f'{r["snow_in"]:.1f}' for r in dly] + [f"{tot:.1f}"])
    tv = details("Table: daily new snow (inches)", ["Zone"] + [dow_md(d(r["date"])) for r in days] + ["7-day"], trows)
    return (f'<section id="snow"><h2>New snow, next 7 days (NWS)</h2>'
            f'<p class="sub">Inches per day at each zone\'s forecast point, one scale for all rows. '
            f'<span class="key"><i class="k a"></i>Sat and Sun <i class="k s"></i>other days</span> '
            f'<span class="src">Source: {link("https://www.weather.gov/sew/", "NWS gridpoint forecast")}</span></p>'
            f'<figure class="panel"><div class="sm"><div class="sm-h"><span></span><div class="sm-c">{head}</div>'
            f'<span class="tot">7-day</span></div>{"".join(rows)}</div>{tv}</figure></section>')


def sec_opensnow(snap, zcfg, order):
    osn = snap.get("opensnow") or {}
    locs = osn.get("locations") or {}
    rows_data = []
    for zid in order:
        for slug in zcfg[zid].get("opensnow_slugs", []):
            L = locs.get(slug)
            if L and (L.get("next_1_5_in") is not None or L.get("next_6_10_in") is not None):
                rows_data.append((zcfg[zid], L))
    if not rows_data:
        return ""
    mx = max([(L.get("next_1_5_in") or 0) + (L.get("next_6_10_in") or 0) for _, L in rows_data] + [1])
    rows, trows = [], []
    for z, L in rows_data:
        a, b = L.get("next_1_5_in") or 0, L.get("next_6_10_in") or 0
        segs = ""
        if a:
            segs += f'<span class="seg a" style="flex:{a} 1 0"{tip(f"{L["name"]}: {a} in forecast for days 1-5")}></span>'
        if b:
            segs += f'<span class="seg b" style="flex:{b} 1 0"{tip(f"{L["name"]}: {b} in forecast for days 6-10")}></span>'
        fill = f'<span class="fill" style="width:calc((100% - 58px) * {(a + b) / mx:.4f})">{segs}</span>' if (a + b) else ""
        opening = f'<small>opens {E(L["opening"])}</small>' if L.get("opening") else ""
        rows.append(f'<div class="hb-r"><span class="nm">{link(L["url"], z["short"])}{opening}</span>'
                    f'<span class="hb-t">{fill}<span class="v">{a + b} in</span></span></div>')
        trows.append([E(L["name"]), num(L.get("last_24h_in")), str(a), str(b), str(a + b), E(L.get("opening") or "")])
    ds = osn.get("daily_snow") or {}
    quote = ""
    if ds.get("headline"):
        quote = (f'<p class="quote">{link(ds.get("url", "https://opensnow.com/dailysnow/washington"), "Washington Daily Snow")}: '
                 f'{E(ds["headline"])}{" (" + E(ds["author"]) + ")" if ds.get("author") else ""}</p>')
    tv = details("Table: OpenSnow totals (inches)", ["Location", "Last 24 h", "Days 1-5", "Days 6-10", "10-day", "Opening"], trows)
    return (f'<section id="outlook"><h2>10-day snow outlook (OpenSnow)</h2>'
            f'<p class="sub">Forecast inches. Days 6-10 are low confidence. '
            f'<span class="key"><i class="k a"></i>days 1-5 <i class="k s"></i>days 6-10</span></p>'
            f'<figure class="panel">{quote}<div class="hb">{"".join(rows)}</div>{tv}</figure></section>')


def sec_snowlevel(snap, zcfg, order):
    nws = snap.get("nws") or {}
    zs = [z for z in order if zcfg[z]["tier"] in ("core", "mid") and (nws.get(z) or {}).get("daily")]
    if not zs:
        return ""
    days = nws[zs[0]]["daily"]
    rng = []
    for i, r in enumerate(days):
        los = [nws[z]["daily"][i]["snowlevel_min_ft"] for z in zs if nws[z]["daily"][i].get("snowlevel_min_ft") is not None]
        his = [nws[z]["daily"][i]["snowlevel_max_ft"] for z in zs if nws[z]["daily"][i].get("snowlevel_max_ft") is not None]
        rng.append((min(los), max(his)) if los and his else None)
    refs = [(zcfg[z]["trailhead_ft"], zcfg[z].get("trailhead_label", zcfg[z]["short"])) for z in order if zcfg[z].get("chart_ref")]
    vals = [v for p in rng if p for v in p] + [r[0] for r in refs]
    lo = min(1000, (min(vals) // 500) * 500)
    hi = max(6500, -(-max(vals) // 500) * 500)

    def y(v):
        return (v - lo) / (hi - lo) * 100

    grid = "".join(f'<i class="g" style="bottom:{y(t):.2f}%"></i><span class="yt" style="bottom:{y(t):.2f}%">{t:,}</span>'
                   for t in range(int(-(-lo // 1000) * 1000), int(hi) + 1, 1000))
    reflines = "".join(f'<i class="ref" style="bottom:{y(ft):.2f}%"></i><span class="rl" style="bottom:{y(ft):.2f}%">{E(lab)} {ft:,}</span>'
                       for ft, lab in refs)
    n = len(days)
    bars, xl, trows = "", "", []
    for i, (r, p) in enumerate(zip(days, rng)):
        w = r["dow"] in ("Sat", "Sun")
        dd = d(r["date"])
        xl += f'<span class="{"we" if w else ""}">{E(r["dow"][:2])}<br>{dd.day}</span>'
        if not p:
            trows.append([dow_md(dd), "n/a", "n/a", ""])
            continue
        rain = [lab for ft, lab in refs if p[1] > ft]
        t = (f'{dow_md(dd)}: snow level {p[0]:,} to {p[1]:,} ft across zones. '
             + ("Above the trailhead at times: " + ", ".join(rain) + "." if rain else "Below every marked trailhead."))
        bars += (f'<span class="rb{" we" if w else ""}" style="left:calc({(i + 0.5) / n * 100:.3f}% - 7px);'
                 f'bottom:{y(p[0]):.2f}%;height:{max(y(p[1]) - y(p[0]), 2):.2f}%"{tip(t)}></span>')
        trows.append([dow_md(dd), f"{p[0]:,}", f"{p[1]:,}", E(", ".join(rain) or "none")])
    tv = details("Table: snow level range (feet)", ["Day", "Lowest", "Highest", "Trailheads it rises above"], trows)
    return (f'<section id="snowlevel"><h2>Snow level vs trailheads (NWS)</h2>'
            f'<p class="sub">Feet. Each bar is the day\'s snow-level range across the {len(zs)} zones within 3 hours. '
            f'A bar that reaches above a line means rain at that trailhead for part of the day. '
            f'<span class="key"><i class="k a"></i>Sat and Sun <i class="k s"></i>other days</span></p>'
            f'<figure class="panel"><div class="sl"><div class="sl-plot">{grid}{reflines}{bars}</div>'
            f'<div class="sl-x">{xl}</div></div>{tv}</figure></section>')


def sec_snowpack(snap, zcfg, order):
    sn = {s["triplet"]: s for s in (snap.get("snotel") or []) if isinstance(s, dict) and s.get("triplet")}
    data = []
    for zid in order:
        z = zcfg[zid]
        thr = z.get("skiable_depth_in") or {}
        s = sn.get(thr.get("station"))
        if s and s.get("depth_in") is not None:
            data.append((z, thr, s))
    if not data:
        return ""
    scale = max([t["good"] for _, t, _ in data] + [s["depth_in"] for _, _, s in data]) * 1.08
    rows, trows = [], []
    for z, thr, s in data:
        dep = s["depth_in"]
        verdict, cls = (("good base", "ok") if dep >= thr["good"] else ("thin", "warn") if dep >= thr["min"] else ("too thin", "bad"))
        num_id = s["triplet"].split(":")[0]
        url = f"https://wcc.sc.egov.usda.gov/nwcc/site?sitenum={num_id}"
        ch = s.get("depth_7d_change_in")
        t = (f'{z["short"]}: {dep:g} in at {s["name"]} ({s.get("elev_ft") or 0:,} ft) on {mdy(d(s["as_of"]))}. '
             f'7-day change {("+" if (ch or 0) >= 0 else "") + format(ch or 0, "g")} in. '
             f'Minimum skiable {thr["min"]} in, good base {thr["good"]} in.')
        rows.append(
            f'<div class="mt-r"><span class="nm">{link(url, z["short"])}<small>{E(s["name"])}, {s.get("elev_ft") or 0:,} ft</small></span>'
            f'<span class="mt-t"{tip(t)}><i class="f" style="width:{min(dep / scale * 100, 100):.2f}%"></i>'
            f'<i class="tk" style="left:{thr["min"] / scale * 100:.2f}%"></i><i class="tk g2" style="left:{thr["good"] / scale * 100:.2f}%"></i></span>'
            f'<span class="fig">{dep:g} in<small class="st {cls}">{verdict}</small></span></div>')
        trows.append([E(z["short"]), E(s["name"]), f'{s.get("elev_ft") or 0:,}', f"{dep:g}",
                      format(ch, "+g") if ch is not None else "n/a", str(thr["min"]), str(thr["good"]), verdict])
    tv = details("Table: snow depth (inches)", ["Zone", "Station", "Elev ft", "Depth", "7-day change", "Min skiable", "Good base", "Verdict"], trows)
    return (f'<section id="snowpack"><h2>Snow depth vs skiable base (SNOTEL)</h2>'
            f'<p class="sub">Inches on the ground at one station per zone. '
            f'<span class="key"><i class="k t"></i>minimum skiable <i class="k t2"></i>good base</span> '
            f'<span class="src">Source: {link("https://www.nrcs.usda.gov/wps/portal/wcc/home/", "NRCS SNOTEL")}</span></p>'
            f'<figure class="panel"><div class="mt">{"".join(rows)}</div>{tv}</figure></section>')


def sec_alerts(snap):
    al = snap.get("alerts")
    if not isinstance(al, list):
        return ""
    src = link("https://alerts.weather.gov/search?area=WA", "NWS alerts")
    if not al:
        return f'<section id="alerts"><h2>Weather alerts (NWS)</h2><p class="line">No winter or mountain alerts active. <span class="src">Source: {src}</span></p></section>'
    rows = []
    for a in al[:8]:
        cls = "bad" if a.get("severity") in ("Severe", "Extreme") else "warn"
        rows.append(f'<li><span class="st {cls}">{E(a["event"])}</span><span><b>{E(a["area"])}</b> &middot; {E(a["onset"] or "")} to {E(a["ends"] or "")}. {E(a["what"])}</span></li>')
    more = f'<p class="sub">{len(al) - 8} more on the NWS site.</p>' if len(al) > 8 else ""
    return (f'<section id="alerts"><h2>Weather alerts (NWS)</h2><ul class="acc alerts">{"".join(rows)}</ul>{more}'
            f'<p class="sub"><span class="src">Source: {src}</span></p></section>')


def sec_forecasters(snap):
    items = []
    for c_ in (snap.get("cliffmass") if isinstance(snap.get("cliffmass"), list) else [])[:3]:
        items.append(f'<li>{link(c_["url"], c_["title"])} ({mdy(d(c_["date"]))}, Cliff Mass Weather Blog)</li>')
    cm = snap.get("cmw")
    if isinstance(cm, dict) and cm.get("title"):
        items.append(f'<li>{link(cm["url"], cm["title"])} ({E(cm.get("posted") or "")}, Cascade Mountain Weather)</li>')
    ds = (snap.get("opensnow") or {}).get("daily_snow") or {}
    if ds.get("headline"):
        items.append(f'<li>{link(ds.get("url", "https://opensnow.com/dailysnow/washington"), ds["headline"])} ({E(ds.get("posted") or "")}, OpenSnow Washington Daily Snow)</li>')
    for a in (snap.get("afd") or []):
        if a.get("issued"):
            off = a["office"]
            items.append(f'<li>{link(f"https://forecast.weather.gov/product.php?site={off}&issuedby={off}&product=AFD", "NWS forecast discussion, " + ("Seattle" if off == "SEW" else "Spokane"))} (issued {mdy(d(a["issued"]))})</li>')
    if not items:
        return ""
    return f'<section id="forecasters"><h2>Forecaster reads</h2><ul class="plainlist">{"".join(items)}</ul></section>'


def sec_passes(snap):
    w = snap.get("wsdot")
    if not isinstance(w, list) or not w:
        return ""
    rows = []
    for p in w:
        res = sorted({r.split(": ", 1)[-1].strip().rstrip(".") for r in p.get("restrictions") or [] if r and "None" not in r})
        rtxt = "; ".join(res) or "n/a"
        low = (rtxt + " " + (p.get("road") or "")).lower()
        if "closed" in low and any(k in (p.get("pass") or "").lower() for k in ("north cascade", "chinook", "cayuse")):
            continue  # Dave, 12/09/2026: these close all winter; list them only once they open
        cls, word = (("bad", "Closed") if "closed" in low else ("warn", "Restricted") if ("required" in low or "advised" in low or "prohibited" in low)
                     else ("ok", "Open"))
        road = (p.get("road") or "").strip()
        road = road if len(road) <= 90 else road[:87].rsplit(" ", 1)[0] + "..."
        rows.append(f'<tr><td>{E(" ".join((p.get("pass") or "").split()))}</td><td><span class="st {cls}">{word}</span></td>'
                    f'<td>{num(p.get("temp_f"))}</td><td class="w">{E(road)}</td><td class="w">{E((p.get("weather") or "").strip() or "n/a")}</td>'
                    f'<td class="w">{E(rtxt)}</td><td>{E(p.get("updated") or "")}</td></tr>')
    return ('<section id="passes"><h2>Pass conditions (WSDOT)</h2>'
            f'<p class="sub">Live road reports at pull time. Temperatures in degrees F. '
            f'<span class="src">Source: {link("https://wsdot.com/travel/real-time/mountainpasses", "WSDOT mountain passes")}</span></p>'
            '<figure class="panel"><div class="scroll"><table class="plain pass"><thead><tr><th>Pass</th><th>Status</th><th>Temp</th>'
            f'<th>Road</th><th>Weather</th><th>Restrictions</th><th>Updated</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></figure></section>')


def sec_access(picks):
    acc = picks.get("access") or []
    if not acc:
        return ""
    lab = {"open": ("ok", "Open"), "closed": ("bad", "Closed"), "caution": ("warn", "Check")}
    rows = []
    for a in acc:
        if a.get("status") == "closed" and any(k in a.get("what", "") for k in ("SR 20", "Chinook", "Cayuse")):
            continue  # same rule as sec_passes
        cls, word = lab.get(a.get("status", "caution"), ("warn", "Check"))
        nm = link(a["url"], a["what"]) if a.get("url") else E(a.get("what", ""))
        rows.append(f'<li><span class="st {cls}">{word}</span><span>{nm}{": " + rich(a["text"]) if a.get("text") else ""}</span></li>')
    return f'<section id="access"><h2>Access and roads</h2><ul class="acc">{"".join(rows)}</ul></section>'


def sec_beta(snap, picks, sources):
    beta = picks.get("beta") or {}
    items = []
    if "facebook" in beta and "field_reports" not in beta:
        # picks files from before 12/08/2026: Claude read each group in the browser
        fb = {g.get("group"): g for g in beta.get("facebook") or []}
        for g in sources.get("facebook_groups", []):
            b = fb.get(g["name"], {})
            status = b.get("status", "not checked")
            themes = "; ".join(b.get("themes") or [])
            items.append(f'<li>{link(g["url"], g["name"])} (Facebook, private): {rich(themes) if themes else E(status)}</li>')
    else:
        # since 12/08/2026: Muse logs the Facebook groups to a Google Sheet; the report shows themes only
        fr = beta.get("field_reports") or {}
        sfr = snap.get("field_reports") or {}
        sheet = sources.get("field_reports_sheet") or {}
        n = fr.get("count", len(sfr.get("rows", [])) if str(sfr.get("status", "")).startswith("read") else None)
        status = fr.get("status") or sfr.get("status") or "not checked"
        themes = "; ".join(fr.get("themes") or [])
        label = link(sheet["url"], "Field reports") if sheet.get("url") else "Field reports"
        where = f"logged by Muse from {len(sources.get('facebook_groups', []))} Facebook groups"
        count = f", {n} in the last 7 days" if isinstance(n, int) else ""
        items.append(f'<li>{label} ({where}{count}): {rich(themes) if themes else E(status)}</li>')
    tay = snap.get("tay")
    if isinstance(tay, list) and tay:
        for t in tay[:5]:
            items.append(f'<li>{link(t["url"], t["title"])} ({mdy(d(t["date"]))}, {E(t.get("region") or "Turns All Year")})</li>')
    else:
        items.append(f'<li>{link("https://turns-all-year.com/trip-reports", "Turns All Year")}: no trip reports in the last 21 days</li>')
    ky = snap.get("kyle")
    if isinstance(ky, dict):
        if ky.get("recent"):
            for p_ in ky["recent"][:3]:
                items.append(f'<li>{link(p_["url"], p_["title"])} ({mdy(d(p_["date"]))}, Kyle Miller)</li>')
        elif ky.get("newest"):
            items.append(f'<li>{link("https://www.whereiskylemiller.com/", "Kyle Miller")}: no new posts; latest is from {mdy(d(ky["newest"]))}. '
                         f'His regional trip reports are linked on each tour.</li>')
    for o in beta.get("other") or []:
        items.append(f"<li>{rich(o)}</li>")
    return f'<section id="beta"><h2>Beta from people</h2><ul class="plainlist">{"".join(items)}</ul></section>'


def sec_sources(snap, zcfg, order, sources=None):
    L = [("NWAC avalanche forecasts", "https://nwac.us/forecasts/avalanche"),
         ("NWAC mountain weather", "https://nwac.us/weather/forecast"),
         ("NWS alerts", "https://alerts.weather.gov/search?area=WA"),
         ("Cliff Mass Weather Blog", "https://cliffmass.blogspot.com/"),
         ("NWS Seattle discussion", "https://forecast.weather.gov/product.php?site=SEW&issuedby=SEW&product=AFD"),
         ("NWS Spokane discussion", "https://forecast.weather.gov/product.php?site=OTX&issuedby=OTX&product=AFD"),
         ("OpenSnow Washington", "https://opensnow.com/dailysnow/washington"),
         ("Cascade Mountain Weather", "https://www.cascademountainweather.com"),
         ("Cascade Snow", "https://cascade-snow.com"),
         ("SNOTEL Washington map", "https://nwcc-apps.sc.egov.usda.gov/imap/"),
         ("WSDOT mountain passes", "https://wsdot.com/travel/real-time/mountainpasses"),
         ("Mount Rainier roads", "https://www.nps.gov/mora/planyourvisit/road-status.htm"),
         ("Hurricane Ridge", "https://www.nps.gov/olym/planyourvisit/hurricane-ridge-in-winter.htm"),
         ("Turns All Year", "https://turns-all-year.com/trip-reports"),
         ("Avalanche Canada Sea to Sky", "https://avalanche.ca/forecasts/sea-to-sky"),
         ("CalTopo", "https://caltopo.com/map.html#ll=47.4448,-121.4245&z=11&b=mbt")]
    tr = (sources or {}).get("tour_resources") or []
    tour_line = ""
    if tr:
        tour_line = ('<p class="links"><b>Tour planning:</b> '
                     + " &middot; ".join(link(x["url"], x["name"].split(":")[0].split(" (")[0]) for x in tr) + "</p>")
    return ('<section id="sources"><h2>Sources</h2><p class="links"><b>Conditions:</b> '
            + " &middot; ".join(link(u, n) for n, u in L) + "</p>" + tour_line + "</section>")


# ---------------------------------------------------------------------------- page
CSS = """
/* layout: one narrow column, bottom line first, NWAC danger table as the centerpiece;
   charts are HTML grids (not scaled SVG) so type stays readable at phone width */
:root{
  --page:#f9f9f7;--surface:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--grid:#e1e0d9;--axis:#c3c2b7;
  --ring:rgba(11,11,11,.10);--accent:#2a78d6;--soft:#86b6ef;--track:#e4eefb;--link:#1c5cab;
  --good:#0ca30c;--warn:#fab219;--crit:#d03b3b;
  --d1:#50b848;--d2:#fff200;--d3:#f7941e;--d4:#ed1c24;--d5:#231f20;--d0:#ecebe6;--d0ink:#52514e;
  --tipbg:#0b0b0b;--tipfg:#fcfcfb;
  --f-text:"Inter",system-ui,-apple-system,"Segoe UI",sans-serif;
  --f-head:"Space Grotesk","Inter",system-ui,-apple-system,"Segoe UI",sans-serif;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --page:#0d0d0d;--surface:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--muted:#898781;--grid:#2c2c2a;--axis:#383835;
    --ring:rgba(255,255,255,.10);--accent:#3987e5;--soft:#1c5cab;--track:#16263a;--link:#6da7ec;
    --d0:#2c2c2a;--d0ink:#c3c2b7;--tipbg:#f0efec;--tipfg:#0b0b0b;color-scheme:dark}
}
:root[data-theme="dark"]{
  --page:#0d0d0d;--surface:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--muted:#898781;--grid:#2c2c2a;--axis:#383835;
  --ring:rgba(255,255,255,.10);--accent:#3987e5;--soft:#1c5cab;--track:#16263a;--link:#6da7ec;
  --d0:#2c2c2a;--d0ink:#c3c2b7;--tipbg:#f0efec;--tipfg:#0b0b0b;color-scheme:dark}
[hidden]{display:none!important}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 var(--f-text)}
.wrap{max-width:820px;margin:0 auto;padding-block:28px 56px;padding-left:max(16px,env(safe-area-inset-left,0px));
  padding-right:max(16px,env(safe-area-inset-right,0px));display:flex;flex-direction:column;gap:30px}
.wrap a{color:var(--link);text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:2px}
.wrap a:focus-visible,.wrap [tabindex]:focus-visible,.wrap summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.wrap h1,.wrap h2{font-family:var(--f-head);font-weight:600;margin:0;text-wrap:balance;letter-spacing:-.01em}
.wrap h1{font-size:30px;line-height:1.12}
.wrap h2{font-size:19px;line-height:1.25}
.wrap p{margin:0}
.wrap section{display:flex;flex-direction:column;gap:10px;min-width:0}
.eyebrow{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);font-weight:600}
.when{color:var(--ink2);font-size:14px}
.wrap header{display:flex;flex-direction:column;gap:6px}
.sub{color:var(--ink2);font-size:13.5px;max-width:68ch}
.src{display:block}
.bl{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px;max-width:70ch}
.bl li{padding-left:14px;border-left:3px solid var(--accent)}
.bl b{font-weight:600}
.callout{background:var(--surface);border:1px solid var(--ring);border-radius:8px;padding:12px 14px;max-width:72ch}
.panel{margin:0;background:var(--surface);border:1px solid var(--ring);border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:12px;min-width:0}
.scroll{overflow-x:auto;min-width:0}
.wrap small{display:block;font-size:12px;color:var(--ink2);font-weight:400;line-height:1.35}
.key{display:block}
.k{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 4px 0 10px;vertical-align:-1px}
.key .k:first-child{margin-left:0}
.k.a{background:var(--accent)}.k.s{background:var(--soft)}
.k.t,.k.t2{width:2px;height:12px;border-radius:0;background:var(--ink2);vertical-align:-2px}.k.t2{background:var(--ink)}
/* danger scale: North American Public Avalanche Danger Scale colors */
.chip{display:inline-block;font-size:12px;font-weight:600;line-height:1;padding:4px 7px;border-radius:4px;box-shadow:inset 0 0 0 1px var(--ring);white-space:nowrap}
.d1{background:var(--d1);color:#0b0b0b}.d2{background:var(--d2);color:#0b0b0b}.d3{background:var(--d3);color:#0b0b0b}
.d4{background:var(--d4);color:#fff}.d5{background:var(--d5);color:#fff;box-shadow:inset 0 0 0 1px var(--d4)}
.d0{background:var(--d0);color:var(--d0ink)}
.legend{display:flex;flex-wrap:wrap;gap:6px}
table.dz{border-collapse:separate;border-spacing:2px;font:inherit;font-size:13px;width:100%;font-variant-numeric:tabular-nums}
.dz th{font-weight:500;color:var(--ink2);font-size:12px;text-align:center;padding:2px 4px;white-space:nowrap}
.dz th.zn{text-align:left}
.dz tbody th.zn{display:flex;gap:8px;align-items:flex-start;font-size:14px;color:var(--ink);font-weight:600;white-space:normal;min-width:150px;padding:6px 4px 6px 0}
.rk{flex:none;width:22px;height:22px;border-radius:50%;background:var(--ink);color:var(--surface);font-size:12px;font-weight:600;display:inline-flex;align-items:center;justify-content:center}
.dz td.dc{width:44px;min-width:40px;text-align:center;font-weight:600;font-size:12px;border-radius:4px;padding:8px 2px;box-shadow:inset 0 0 0 1px var(--ring)}
.dz .gap{border-left:8px solid transparent;background-clip:padding-box}
.dz td.drv{text-align:right;color:var(--ink2);padding-left:10px;white-space:nowrap}
.dzp{display:none;font-size:12.5px;color:var(--ink2)}
.dzp b{color:var(--ink);font-weight:600}
/* picks */
.picks{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:14px;counter-reset:p}
.picks>li{counter-increment:p;padding-left:34px;position:relative}
.picks>li::before{content:counter(p);position:absolute;left:0;top:1px;width:22px;height:22px;border-radius:50%;background:var(--accent);color:#fff;font-size:12px;font-weight:600;display:flex;align-items:center;justify-content:center}
.pt{font-weight:600;font-size:16px}
.pm{font-size:13px;color:var(--ink2);display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.picks ul{margin:6px 0 0;padding-left:16px;font-size:14px}
.line{max-width:72ch}
/* small-multiple columns: new snow per day */
.sm{display:flex;flex-direction:column;gap:2px}
.sm-h,.sm-r{display:grid;grid-template-columns:minmax(84px,150px) minmax(0,1fr) 62px;gap:8px;align-items:end}
.sm-c{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:2px;min-width:0}
.sm-h .sm-c span{text-align:center;font-size:11px;line-height:1.2;color:var(--muted);padding-bottom:4px}
.sm-h .sm-c span.we{color:var(--ink);font-weight:600}
.sm-r .sm-c{border-bottom:1px solid var(--axis)}
.col{position:relative;height:46px;display:flex;align-items:flex-end;justify-content:center;cursor:default}
.col i{display:block;width:min(16px,70%);border-radius:4px 4px 0 0;background:var(--soft)}
.col.we i{background:var(--accent)}
.col b{position:absolute;left:50%;transform:translateX(-50%);font-size:11px;font-weight:600;color:var(--ink);line-height:1}
.col:hover i,.col:focus-visible i{filter:brightness(.9)}
.nm{font-size:14px;font-weight:500;min-width:0;overflow-wrap:anywhere}
.tot{font-size:13px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.sm-h .tot{font-size:11px;color:var(--muted);padding-bottom:4px}
.sm-r{padding-top:4px}
/* horizontal stacked bars: 10-day outlook */
.hb,.mt{display:flex;flex-direction:column;gap:10px}
.hb-r{display:grid;grid-template-columns:minmax(84px,150px) minmax(0,1fr);gap:8px;align-items:center}
.hb-t{display:flex;align-items:center;gap:6px;min-width:0}
.fill{display:flex;gap:2px;height:14px;min-width:3px}
.seg{display:block;height:100%;min-width:2px}
.seg.a{background:var(--accent)}.seg.b{background:var(--soft)}
.seg:last-child{border-radius:0 4px 4px 0}
.v{font-size:13px;font-variant-numeric:tabular-nums;white-space:nowrap}
.quote{font-size:13.5px;color:var(--ink2)}
/* snow level range chart */
.sl{padding-top:6px}
.sl-plot{position:relative;height:210px;margin-left:44px;margin-right:132px;border-bottom:1px solid var(--axis)}
.sl-plot .g{position:absolute;left:0;right:0;height:1px;background:var(--grid)}
.sl-plot .yt{position:absolute;right:100%;margin-right:6px;transform:translateY(50%);font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums;white-space:nowrap}
.sl-plot .ref{position:absolute;left:0;right:-4px;height:1px;background:var(--ink2)}
.sl-plot .rl{position:absolute;left:100%;margin-left:8px;transform:translateY(50%);font-size:11px;color:var(--ink);white-space:nowrap;line-height:1}
.rb{position:absolute;width:14px;border-radius:4px;background:var(--soft);box-shadow:0 0 0 2px var(--surface)}
.rb.we{background:var(--accent)}
.rb:hover,.rb:focus-visible{filter:brightness(.9)}
.sl-x{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));margin-left:44px;margin-right:132px;padding-top:4px}
.sl-x span{text-align:center;font-size:11px;line-height:1.2;color:var(--muted)}
.sl-x span.we{color:var(--ink);font-weight:600}
/* meter list: snow depth vs thresholds */
.mt-r{display:grid;grid-template-columns:minmax(84px,150px) minmax(0,1fr) 74px;gap:8px;align-items:center}
.mt-t{position:relative;height:12px;border-radius:0 4px 4px 0;background:var(--track);display:block}
.mt-t .f{position:absolute;left:0;top:0;bottom:0;border-radius:0 4px 4px 0;background:var(--accent);min-width:2px}
.mt-t .tk{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--ink2)}
.mt-t .tk.g2{background:var(--ink)}
.fig{font-size:13px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
/* status: dot + word, never color alone */
.st{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ink2);white-space:nowrap}
.fig .st{display:flex;justify-content:flex-end}
.st::before{content:"";width:8px;height:8px;border-radius:50%;background:var(--muted);flex:none}
.st.ok::before{background:var(--good)}.st.warn::before{background:var(--warn)}.st.bad::before{background:var(--crit)}
.acc,.plainlist{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px;font-size:14px;max-width:76ch}
.acc li{display:grid;grid-template-columns:72px minmax(0,1fr);gap:8px;align-items:baseline}
.acc .st{font-weight:600;color:var(--ink)}
.acc.alerts li{grid-template-columns:minmax(0,1fr);gap:2px}
.acc.alerts .st{white-space:normal}
.plainlist li{padding-left:14px;position:relative}
.plainlist li::before{content:"";position:absolute;left:2px;top:.62em;width:5px;height:5px;border-radius:50%;background:var(--muted)}
.links{font-size:13.5px;line-height:1.9}
.tv summary{font-size:12.5px;color:var(--ink2);cursor:pointer;width:fit-content}
table.plain{border-collapse:collapse;font:inherit;font-size:12.5px;margin-top:8px;font-variant-numeric:tabular-nums}
.plain th,.plain td{text-align:right;padding:4px 10px;border-bottom:1px solid var(--grid);white-space:nowrap}
.plain th:first-child,.plain td:first-child{text-align:left;padding-left:0}
.plain th{color:var(--ink2);font-weight:500}
.plain.pass th,.plain.pass td{text-align:left;vertical-align:top}
.plain.pass td.w{white-space:normal;min-width:130px;max-width:240px}
.foot{font-size:12.5px;color:var(--ink2);border-top:1px solid var(--grid);padding-top:14px;max-width:76ch}
/* map */
:root{--land:#eef0ea;--landline:#c3c2b7;--road:#b9b6aa}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--land:#232321;--landline:#44443f;--road:#5a5a54}}
:root[data-theme="dark"]{--land:#232321;--landline:#44443f;--road:#5a5a54}
svg.map{display:block;width:100%;max-width:640px;height:auto;margin:0 auto;background:var(--track);border-radius:6px}
.map .land{fill:var(--land);stroke:var(--landline);stroke-width:.6}
.map .road{fill:none;stroke:var(--road);stroke-width:1.2;stroke-linecap:round;stroke-linejoin:round}
.map .peak{fill:var(--muted);stroke:var(--surface);stroke-width:.6}
.map .td{fill:var(--accent);stroke:var(--surface);stroke-width:1}
.map .td.off{fill:var(--muted)}
.map .zm{stroke:var(--ink);stroke-width:1}
.map .zm.d0{fill:var(--d0)}.map .zm.d1{fill:var(--d1)}.map .zm.d2{fill:var(--d2)}.map .zm.d3{fill:var(--d3)}.map .zm.d4{fill:var(--d4)}.map .zm.d5{fill:var(--d5)}
.map .zn{font:600 9px var(--f-text);fill:#0b0b0b}
.map .zm.d0+.zn{fill:var(--d0ink)}
.map .zn.lt{fill:#fff}
.map .zl{font:600 11px var(--f-text);fill:var(--ink);paint-order:stroke;stroke:var(--land);stroke-width:3px;stroke-linejoin:round}
.map .geo{font:500 10px var(--f-text);fill:var(--muted);letter-spacing:.06em}
.map .home{fill:var(--ink);stroke:var(--surface);stroke-width:1}
.map .pin{fill:var(--accent);stroke:#fff;stroke-width:1.5}
.map .pint{font:600 10px var(--f-text);fill:#fff}
.map [data-tip]{cursor:default}
.insets{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.inset{margin:0;display:flex;flex-direction:column;gap:4px}
.inset figcaption{font-size:12.5px;font-weight:600;text-align:center}
svg.imap{display:block;width:100%;height:auto;background:var(--land);border-radius:6px;box-shadow:inset 0 0 0 1px var(--ring)}
.imap .il{stroke:var(--axis);stroke-width:1}
.imap .ith{fill:var(--ink);stroke:var(--surface);stroke-width:1}
.imap .io{stroke:var(--surface);stroke-width:1.5;fill:var(--d0)}
.imap .io.a1{fill:var(--good)}.imap .io.a2{fill:var(--accent)}.imap .io.a3{fill:var(--ink)}
.imap .in{font:600 9px var(--f-text);fill:#fff}
.imap .io.a0+.in{fill:var(--d0ink)}
.imap .io.a3+.in{fill:var(--surface)}
.imap .isb{stroke:var(--ink2);stroke-width:1.5}
.imap .ist{font:500 9px var(--f-text);fill:var(--ink2)}
.k.ith{width:7px;height:7px;border-radius:0;background:var(--ink)}
.k.zk{border-radius:50%;background:var(--d0);box-shadow:inset 0 0 0 1px var(--ink)}
.k.tk{border-radius:50%;background:var(--accent);width:8px;height:8px}
.k.tk.off{background:var(--muted)}
.k.rd{height:2px;width:14px;border-radius:1px;background:var(--road);vertical-align:3px}
/* tour list */
.panel h3{margin:6px 0 0;font:600 14px var(--f-text)}
.tl{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.tl>li{padding:10px 0;border-bottom:1px solid var(--grid);display:flex;flex-direction:column;gap:3px}
.tl>li:last-child{border-bottom:0}
.t1{display:grid;grid-template-columns:22px minmax(0,1fr);gap:8px;align-items:start}
.tn{font-weight:600;font-size:14.5px;min-width:0;overflow-wrap:anywhere;line-height:1.5}
.tn .st{margin-left:6px;font-weight:400;vertical-align:1px}
.key .ates{margin-right:12px}
.t2{font-size:12.5px;color:var(--ink2);padding-left:30px;line-height:1.75}
.ates{white-space:nowrap;color:var(--ink)}
.ates::before{content:"";display:inline-block;width:9px;height:9px;margin-right:5px;vertical-align:-1px}
.ates.a1::before{background:var(--good);border-radius:50%}
.ates.a2::before{background:var(--accent)}
.ates.a3::before{background:var(--ink);transform:rotate(45deg) scale(.82)}
.you{white-space:nowrap}
.you.new{color:var(--ink);font-weight:600}
.st.off::before{background:var(--muted)}
.tip{position:fixed;z-index:20;max-width:260px;background:var(--tipbg);color:var(--tipfg);font-size:12px;line-height:1.35;padding:6px 8px;border-radius:6px;pointer-events:none}
@media (max-width:520px){
  .wrap h1{font-size:25px}
  .sl-plot,.sl-x{margin-right:116px}
  .sm-h,.sm-r{grid-template-columns:84px minmax(0,1fr) 52px;gap:6px}
  .hb-r,.mt-r{grid-template-columns:84px minmax(0,1fr)}
  .mt-r{grid-template-columns:84px minmax(0,1fr) 66px}
  .panel{padding:12px 10px}
  .dz small.pb,.dz .drv{display:none}
  .dz tbody th.zn{min-width:92px;font-size:13px;gap:6px}
  .dz td.dc{width:36px;min-width:34px;padding:8px 0}
  .dz .gap{border-left-width:6px}
  .dzp{display:flex}
  .mt-r .nm small{display:none}
}
@media (prefers-reduced-motion:no-preference){.col i,.rb{transition:filter .12s}}
"""

JS = """
(function(){
  var t=document.createElement('div');t.className='tip';t.hidden=true;document.body.appendChild(t);
  function hide(){t.hidden=true}
  function show(e){
    var el=e.target&&e.target.closest?e.target.closest('[data-tip]'):null;
    if(!el){hide();return}
    t.textContent=el.getAttribute('data-tip');t.hidden=false;
    var r=el.getBoundingClientRect(),w=t.offsetWidth,h=t.offsetHeight;
    var x=Math.min(Math.max(8,r.left+r.width/2-w/2),window.innerWidth-w-8);
    var y=r.top-h-8;if(y<8)y=r.bottom+8;
    t.style.left=x+'px';t.style.top=y+'px';
  }
  document.addEventListener('pointerover',show);
  document.addEventListener('pointerdown',show);
  document.addEventListener('focusin',show);
  document.addEventListener('focusout',hide);
  document.addEventListener('scroll',hide,true);
  document.addEventListener('keydown',function(e){if(e.key==='Escape')hide()});
})();
"""


def build(snap, cfg, sources, picks, strava=None, onxcat=None, basemap=None):
    zcfg = {z["id"]: z for z in cfg["zones"]}
    rk = snap.get("avalanche_ranking") or {}
    order = [r["zone_id"] for r in rk.get("zones", []) if r["zone_id"] in zcfg] or [z["id"] for z in cfg["zones"]]
    written = d(picks.get("date") or snap["date"])
    sat = written + dt.timedelta(days=(5 - written.weekday()) % 7)
    sun = sat + dt.timedelta(days=1)
    weekend = picks.get("weekend") or f"{md(sat)} to {mdy(sun)}"
    bl = "".join(f'<li><b>{E(b.get("label", ""))}:</b> {rich(b.get("text", ""))}</li>' for b in picks.get("bottom_line") or [])
    if not bl:
        bl = "<li><b>No picks file:</b> charts below are rendered from data only.</li>"
    dq = picks.get("data_quality") or ("Fetch errors: " + ("; ".join(snap.get("errors") or []) or "none") + ".")
    parts = [
        "<title>Backcountry Week Ahead</title>",
        '<meta name="claude:viewport-fit-sides" content="cover">',
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600&display=swap">',
        f"<style>{CSS}</style>",
        '<div class="wrap">',
        f'<header><div class="eyebrow">{E((cfg.get("home") or {}).get("name", "Home"))} &middot; {cfg.get("max_drive_hours", 3):g}-hour radius</div><h1>Backcountry Week Ahead</h1>'
        f'<div class="when">Weekend of {E(weekend)} &middot; written {mdy(written)}</div></header>',
        f'<section id="bottom-line"><h2>Bottom line</h2><ul class="bl">{bl}</ul></section>',
        sec_alerts(snap),
        sec_danger(snap, zcfg, picks),
        sec_picks(snap, zcfg, picks),
        sec_backcountry(snap, zcfg, strava, onxcat),
        sec_resorts(snap, picks),
        sec_tours(snap, zcfg, strava, onxcat),
        sec_forecasters(snap),
        sec_snow(snap, zcfg, order),
        sec_opensnow(snap, zcfg, order),
        sec_snowlevel(snap, zcfg, order),
        sec_snowpack(snap, zcfg, order),
        sec_passes(snap),
        sec_access(picks),
        sec_beta(snap, picks, sources),
        sec_sources(snap, zcfg, order, sources),
        f'<p class="foot">{rich(dq)} Data pulled {E(snap.get("generated_at", ""))}. '
        "This page orders NWAC's published ratings and public forecasts. It is a planning aid. "
        f'Read the full {link("https://nwac.us/forecasts/avalanche", "NWAC forecast")} before you go.</p>',
        "</div>",
        f"<script>{JS}</script>",
    ]
    page = "\n".join(p for p in parts if p)
    return page.encode("ascii", "xmlcharrefreplace").decode("ascii")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date")
    ap.add_argument("--snapshot")
    ap.add_argument("--picks")
    ap.add_argument("--out")
    ap.add_argument("--no-latest", action="store_true", help="do not refresh reports/latest.html")
    a = ap.parse_args()
    snap_path = a.snapshot
    if not snap_path:
        if a.date:
            snap_path = os.path.join(ROOT, "data", f"{a.date}-conditions.json")
        else:
            found = sorted(glob.glob(os.path.join(ROOT, "data", "*-conditions.json")))
            if not found:
                sys.exit("no snapshot in data/ - run fetch_conditions.py first")
            snap_path = found[-1]
    snap = json.load(open(snap_path, encoding="utf-8"))
    date = a.date or snap["date"]
    cfg = json.load(open(os.path.join(ROOT, "config", "zones.json"), encoding="utf-8"))
    sources = json.load(open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8"))
    picks_path = a.picks or os.path.join(ROOT, "reports", f"{date}-picks.json")
    picks = json.load(open(picks_path, encoding="utf-8")) if os.path.exists(picks_path) else {}
    out = a.out or os.path.join(ROOT, "reports", f"{date}-weekly.html")
    def opt(name):
        path = os.path.join(ROOT, "config", name)
        return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None

    page = build(snap, cfg, sources, picks, strava=opt("strava_history.json"), onxcat=opt("onx_zones.json"), basemap=opt("basemap.json"))
    with open(out, "w", encoding="ascii") as fh:
        fh.write(page)
    if not a.out:
        write_gpx({z["id"]: z for z in cfg["zones"]}, os.path.join(ROOT, "reports", "tours.gpx"))
    if not a.out and not a.no_latest:
        shutil.copyfile(out, os.path.join(ROOT, "reports", "latest.html"))
    print(out)


if __name__ == "__main__":
    main()
