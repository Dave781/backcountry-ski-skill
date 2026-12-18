#!/usr/bin/env python3
"""fetch_conditions.py - pull every public source the backcountry-ski skill uses.

Writes data/<date>-conditions.json (raw) and data/<date>-conditions.md (digest)
and prints the digest path. Stdlib only (Python 3.11+). Every source is isolated:
a failure is recorded under "errors" and never stops the run.

Usage:
  python3 scripts/fetch_conditions.py [--date YYYY-MM-DD] [--out DIR] [--zones id,id]
                                      [--skip nwac,nwac_weather,nws,afd,snotel,opensnow,cmw,tay,rainier,hurricane,avcan,wsdot,field_reports]
                                      [--print]
"""
import argparse
import datetime as dt
import html as htmlmod
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

import field_reports  # scripts/field_reports.py: Muse's Facebook field reports from the Google Sheet

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = ZoneInfo("America/Los_Angeles")
UA = "pnw-backcountry-skill/0.2 (personal weekly conditions digest)" + (f" ({os.environ['NWS_CONTACT']})" if os.environ.get("NWS_CONTACT") else "")
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130 Safari/537.36")
TIMEOUT = 30
NAC = "https://api.avalanche.org/v2/public"
MM_IN, M_FT, KMH_MPH = 1 / 25.4, 3.28084, 0.621371


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def load_env():
    p = os.path.join(ROOT, ".env")
    if not os.path.exists(p):
        return
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v


def http_get(url, ua=UA, retries=2, accept="*/*"):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404):
                break
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{last} for {url}")


def get_json(url, **kw):
    return json.loads(http_get(url, accept="application/json", **kw))


def strip_html(s):
    if not s:
        return ""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmlmod.unescape(s)
    return s


def squash(s):
    return re.sub(r"\s+", " ", strip_html(s)).strip()


def c_to_f(c):
    return c * 9 / 5 + 32


# ----------------------------------------------------------------------------- NWAC
def _shape_product(det, zid, danger_names):
    probs = []
    for q in det.get("forecast_avalanche_problems") or []:
        loc = [l for l in (q.get("location") or []) if l]
        probs.append({
            "name": q.get("name"), "likelihood": q.get("likelihood"), "size": q.get("size"),
            "elevation_bands": sorted({l.split()[-1] for l in loc}),
            "aspects": sorted({l.split()[0] for l in loc}),
            "discussion": squash(q.get("discussion"))[:500],
        })
    dang = []
    for dd in det.get("danger") or []:
        dang.append({
            "day": dd.get("valid_day"),
            "lower": danger_names.get(str(dd.get("lower")), dd.get("lower")),
            "middle": danger_names.get(str(dd.get("middle")), dd.get("middle")),
            "upper": danger_names.get(str(dd.get("upper")), dd.get("upper")),
            "lower_n": dd.get("lower"), "middle_n": dd.get("middle"), "upper_n": dd.get("upper"),
        })
    zname = next((z.get("name") for z in det.get("forecast_zone", []) if str(z.get("id")) == str(zid)), str(zid))
    return {
        "zone": zname, "product_id": det.get("id"), "product_type": det.get("product_type") or "forecast",
        "published": det.get("published_time"), "expires": det.get("expires_time"), "author": det.get("author"),
        "bottom_line": squash(det.get("bottom_line")),
        "hazard_discussion": squash(det.get("hazard_discussion"))[:2000],
        "weather_discussion": squash(det.get("weather_discussion"))[:800],
        "announcement": squash(det.get("announcement"))[:600],
        "danger": dang, "problems": probs,
    }


def fetch_nwac(zones, today, danger_names):
    """Map layer (status per zone) + the current product per zone.

    `product?type=forecast&center_id=NWAC&zone_id=N` returns the live daily forecast in
    season and NWAC's seasonal *summary* product off-season. The dated products list is
    kept as a fallback for any zone the per-zone endpoint fails on.
    """
    out = {"map_layer": {}, "forecasts": {}, "errors": []}
    try:
        ml = get_json(f"{NAC}/products/map-layer/NWAC")
        for f in ml.get("features", []):
            p = f.get("properties", {})
            warn = p.get("warning")
            out["map_layer"][str(f.get("id"))] = {
                "name": p.get("name"), "danger": p.get("danger"), "danger_level": p.get("danger_level"),
                "off_season": p.get("off_season"), "travel_advice": squash(p.get("travel_advice")),
                "warning": warn.get("product") if isinstance(warn, dict) else warn,
                "start_date": p.get("start_date"), "end_date": p.get("end_date"), "link": p.get("link"),
            }
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"map-layer: {e}")

    wanted = sorted({str(z["nwac_zone_id"]) for z in zones}, key=int)
    for zid in wanted:
        try:
            det = get_json(f"{NAC}/product?type=forecast&center_id=NWAC&zone_id={zid}")
            if det and det.get("id"):
                out["forecasts"][zid] = _shape_product(det, zid, danger_names)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"zone {zid} current product: {e}")

    missing = [z for z in wanted if z not in out["forecasts"]]
    if missing:
        try:
            d0 = (today - dt.timedelta(days=1)).isoformat()
            d1 = (today + dt.timedelta(days=1)).isoformat()
            prods = get_json(f"{NAC}/products?avalanche_center_id=NWAC&date_start={d0}&date_end={d1}")
            best = {}
            for p in prods:
                if p.get("product_type") != "forecast":
                    continue
                for z in p.get("forecast_zone", []):
                    zid = str(z.get("id"))
                    if zid in missing and (zid not in best or p.get("published_time", "") > best[zid].get("published_time", "")):
                        best[zid] = p
            for zid, p in best.items():
                try:
                    det = get_json(f"{NAC}/product/{p['id']}")
                except Exception as e:  # noqa: BLE001
                    out["errors"].append(f"product {p['id']}: {e}")
                    det = p
                out["forecasts"][zid] = _shape_product(det, zid, danger_names)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"products list: {e}")
    return out


def fetch_nwac_weather(zone_ids):
    """NWAC Mountain Weather Forecast: NAC weather product per zone when published,
    else the server-rendered text of nwac.us/weather/forecast (says 'No Mountain Weather
    forecast published' off-season)."""
    out = {"source": None, "published": None, "zones": {}, "text": None, "errors": []}
    for zid in zone_ids:
        try:
            w = get_json(f"{NAC}/product?type=weather&center_id=NWAC&zone_id={zid}")
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"weather product {zid}: {e}")
            continue
        if w and w.get("published_time"):
            out["source"] = "api.avalanche.org weather product"
            out["published"] = out["published"] or w.get("published_time")
            out["zones"][str(zid)] = {
                "weather_data": w.get("weather_data"),
                "discussion": squash(w.get("weather_discussion") or w.get("hazard_discussion") or w.get("bottom_line"))[:2500],
            }
    if not out["zones"]:
        t = squash(http_get("https://nwac.us/weather/forecast", ua=BROWSER_UA))
        i = t.find("Mountain Weather")
        j = t.find("Mountain Weather", i + 1) if i != -1 else -1
        start = j if j != -1 else max(i, 0)
        end = t.find("This information is provided by the U.S.D.A.", start)
        out["source"] = "nwac.us/weather/forecast (page text)"
        out["text"] = t[start:end if end != -1 else start + 20000].strip()[:20000]
    return out


# -------------------------------------------------------------------- Avalanche Canada
def fetch_avcan(lat, lon):
    d = get_json(f"https://api.avalanche.ca/forecasts/en/products/point?lat={lat}&long={lon}")
    r = d.get("report") or {}

    def disp(v):
        if isinstance(v, dict):
            return v.get("display") or (v.get("rating") or {}).get("display") or v.get("value")
        return v

    def rating(band):
        v = (r_t.get(band) or {}) if isinstance(r_t, dict) else {}
        return ((v.get("rating") or {}).get("display") if isinstance(v, dict) else None) or disp(v) or "–"

    ratings = []
    for dr in r.get("dangerRatings") or []:
        r_t = dr.get("ratings") or {}
        ratings.append({"day": disp(dr.get("date")), "alpine": rating("alp"),
                        "treeline": rating("tln"), "below_treeline": rating("btl")})
    probs = []
    for p in r.get("problems") or []:
        es = p.get("expectedSize") or {}
        probs.append({"type": disp(p.get("type")), "likelihood": disp(p.get("likelihood")),
                      "size": f"{es.get('min','?')}-{es.get('max','?')}" if es else None,
                      "aspects": [disp(a) for a in p.get("aspects") or []],
                      "elevations": [disp(e) for e in p.get("elevations") or []],
                      "comment": squash(p.get("comment"))[:400]})
    summaries = {}
    for sm in r.get("summaries") or []:
        summaries[disp(sm.get("type")) or "summary"] = squash(sm.get("content"))[:900]
    title = r.get("title") or "Sea to Sky"
    if len(title) > 60:
        title = "Sea to Sky (Whistler) — region-wide statement"
    return {"title": title, "issued": r.get("dateIssued"), "valid_until": r.get("validUntil"),
            "confidence": disp(r.get("confidence")),
            "highlights": squash(r.get("highlights"))[:700], "ratings": ratings, "problems": probs,
            "summaries": summaries, "url": d.get("url")}


# ------------------------------------------------------------- NWAC danger ranking
ASPECT_WORDS = {"N": "north", "NE": "northeast", "E": "east", "SE": "southeast",
                "S": "south", "SW": "southwest", "W": "west", "NW": "northwest"}
LIKELIHOOD = ["unlikely", "possible", "likely", "very likely", "almost certain"]
BANDS = ("lower", "middle", "upper")
UNRATED_SORT = 2.5  # unrated sorts after Moderate (2), before Considerable (3); never shown as Low


def _lvl(v):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if 1 <= v <= 5 else None


def _bands_touched(elev, bands):
    """NWAC elevation bands a tour's [low, high] elevation range overlaps."""
    if not elev or not bands:
        return list(BANDS)
    lo, hi = min(elev), max(elev)
    out = [b for b in BANDS if b in bands and lo < bands[b][1] and hi > bands[b][0]]
    if "upper" in bands and hi >= bands["upper"][1] and "upper" not in out:
        out.append("upper")
    if "lower" in bands and lo <= bands["lower"][0] and "lower" not in out:
        out.insert(0, "lower")
    return out or list(BANDS)


def rank_by_nwac(snap):
    """Rank zones and tours by NWAC avalanche danger, lowest first.

    Sort keys in order: danger at the bands touched (the product's second day, else its
    first; unrated = 2.5) -> the first day's danger -> highest likelihood among overlapping
    problems -> their largest size -> how many overlap -> drive hours. Pure ordering of
    NWAC's published data.
    """
    fcs = snap.get("nwac", {}).get("forecasts", {})
    # Saturday and Sunday morning runs plan today, so they rank by the product's first day
    # (Dave added Thu-Sun 6 AM runs on 12/08/2026). Other runs plan the weekend ahead: second day.
    today_first = dt.date.fromisoformat(snap["date"]).weekday() >= 5
    zone_rows, tour_rows = [], []
    for z in snap["zones"]:
        f = fcs.get(str(z["nwac_zone_id"])) or {}
        is_fc = f.get("product_type", "forecast") == "forecast"
        days = {d.get("day"): d for d in (f.get("danger") or [])} if is_fc else {}
        probs = (f.get("problems") or []) if is_fc else []

        def levels(day):
            d = days.get(day) or {}
            return {b: _lvl(d.get(b + "_n")) for b in BANDS}

        cur, tom = levels("current"), levels("tomorrow")

        def summarize(touched, aspects=None):
            def mx(lv):
                vals = [lv[b] for b in touched if lv.get(b)]
                return max(vals) if vals else None
            match = []
            for p in probs:
                if p.get("elevation_bands") and not set(p["elevation_bands"]) & set(touched):
                    continue
                if aspects and p.get("aspects") and not set(p["aspects"]) & aspects:
                    continue
                match.append(p)
            lk = max([LIKELIHOOD.index(p["likelihood"]) for p in match if p.get("likelihood") in LIKELIHOOD] or [-1])
            sz = 0.0
            for p in match:
                try:
                    sz = max(sz, float((p.get("size") or [0])[-1]))
                except (TypeError, ValueError):
                    pass
            c, t = mx(cur), mx(tom)
            lead, other = (c, t) if today_first else (t, c)
            basis = lead if lead is not None else other
            return {
                "danger_today": c, "danger_tomorrow": t, "rated": basis is not None,
                "sort_danger": basis if basis is not None else UNRATED_SORT,
                "problems": [f"{p.get('name')} ({p.get('likelihood')}, size {'-'.join(p.get('size') or [])})" for p in match],
                "max_likelihood": LIKELIHOOD[lk] if lk >= 0 else None, "max_size": sz or None,
                "_key": (basis if basis is not None else UNRATED_SORT,
                         (other if (lead is not None and other is not None) else (basis if basis is not None else UNRATED_SORT)),
                         lk, sz, len(match), z["drive_hours"]),
            }

        zr = summarize(list(BANDS))
        zr.update({"zone": z["name"], "zone_id": z["id"], "tier": z["tier"], "drive_hours": z["drive_hours"],
                   "nwac_zone": f.get("zone"), "published": f.get("published"),
                   "by_band_today": cur, "by_band_tomorrow": tom})
        zone_rows.append(zr)
        for t in z.get("tours", []):
            touched = _bands_touched(t.get("elev_ft"), z.get("nwac_bands_ft"))
            aspects = {ASPECT_WORDS[a] for a in t.get("aspects", []) if a in ASPECT_WORDS}
            tr = summarize(touched, aspects)
            tr["_key"] = tr["_key"] + (t.get("ates") or 2.5,)   # same danger + same drive: simpler terrain first
            tr.update({"ates": t.get("ates"), "kind": t.get("kind"), "season": t.get("season")})
            tr.update({"tour": t["name"], "zone": z["name"], "zone_id": z["id"], "tier": z["tier"],
                       "drive_hours": z["drive_hours"], "bands": touched, "aspects": t.get("aspects", []),
                       "elev_ft": t.get("elev_ft"), "best": t.get("best"), "trailhead": t.get("trailhead")})
            tour_rows.append(tr)
    for rows in (zone_rows, tour_rows):
        rows.sort(key=lambda r: r["_key"])
        for i, r in enumerate(rows, 1):
            r["rank"] = i
            r.pop("_key", None)
    return {"zones": zone_rows, "tours": tour_rows, "any_rated": any(r["rated"] for r in zone_rows),
            "basis": ("NWAC danger at the elevation bands touched: " + (
                         "the forecast's first day (today, because Saturday and Sunday runs plan today), else its second; "
                         if today_first else "the forecast's second day (outlook), else its first; ") +
                     "unrated sorts between Moderate and Considerable. Ties: the other day's danger, problem likelihood, size, "
                     "count, drive time, then terrain rating (ATES, simpler first). 'Today/tomorrow' are relative to the "
                     "product's valid date, not the run date.")}


# ------------------------------------------------------------------------------ NWS
DUR = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?")


def parse_valid(vt):
    start, _, dur = vt.partition("/")
    t = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
    m = DUR.fullmatch(dur or "PT1H")
    d, h, mi = [int(x) if x else 0 for x in m.groups()] if m else (0, 1, 0)
    return t, max(d * 24 + h + mi / 60, 1 / 60)


def expand_hours(values):
    for v in values:
        t, hours = parse_valid(v["validTime"])
        n = max(1, int(round(hours)))
        for i in range(n):
            yield (t + dt.timedelta(hours=i)).astimezone(TZ), v.get("value"), 1.0 / n


def nws_daily(props, today, ndays=7):
    days = [today + dt.timedelta(days=i) for i in range(ndays)]
    acc = {d: {"snow": 0.0, "qpf": 0.0, "t": [], "sl": [], "g": [], "sky": [], "pop": [], "wx": set()} for d in days}

    def series(k):
        return (props.get(k) or {}).get("values") or []

    for lt, val, frac in expand_hours(series("snowfallAmount")):
        if lt.date() in acc and val is not None:
            acc[lt.date()]["snow"] += val * frac * MM_IN
    for lt, val, frac in expand_hours(series("quantitativePrecipitation")):
        if lt.date() in acc and val is not None:
            acc[lt.date()]["qpf"] += val * frac * MM_IN
    for key, field, conv in (("temperature", "t", c_to_f), ("snowLevel", "sl", lambda v: v * M_FT),
                             ("windGust", "g", lambda v: v * KMH_MPH), ("skyCover", "sky", float),
                             ("probabilityOfPrecipitation", "pop", float)):
        for lt, val, _ in expand_hours(series(key)):
            if lt.date() in acc and val is not None:
                acc[lt.date()][field].append(conv(val))
    for lt, val, _ in expand_hours(series("weather")):
        if lt.date() in acc and val:
            for w in val:
                if w.get("weather"):
                    acc[lt.date()]["wx"].add(w["weather"].replace("_", " "))

    rows = []
    for d in days:
        a = acc[d]
        rows.append({
            "date": d.isoformat(), "dow": d.strftime("%a"),
            "snow_in": round(a["snow"], 1), "qpf_in": round(a["qpf"], 2),
            "tmin_f": round(min(a["t"])) if a["t"] else None, "tmax_f": round(max(a["t"])) if a["t"] else None,
            "snowlevel_min_ft": int(round(min(a["sl"]), -2)) if a["sl"] else None,
            "snowlevel_max_ft": int(round(max(a["sl"]), -2)) if a["sl"] else None,
            "gust_max_mph": round(max(a["g"])) if a["g"] else None,
            "sky_avg_pct": round(sum(a["sky"]) / len(a["sky"])) if a["sky"] else None,
            "pop_max_pct": round(max(a["pop"])) if a["pop"] else None,
            "weather": sorted(a["wx"]),
        })
    return rows


def fetch_nws(zone, today):
    g = zone["nws"]
    base = f"https://api.weather.gov/gridpoints/{g['office']}/{g['x']},{g['y']}"
    out = {"label": g.get("label"), "grid": f"{g['office']} {g['x']},{g['y']}", "errors": []}
    try:
        props = get_json(base)["properties"]
        elev = (props.get("elevation") or {}).get("value")
        out["elevation_ft"] = round(elev * M_FT) if elev is not None else None
        out["updated"] = props.get("updateTime")
        out["daily"] = nws_daily(props, today)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"grid: {e}")
    try:
        periods = get_json(base + "/forecast")["properties"]["periods"][:8]
        out["periods"] = [{
            "name": p["name"], "temp": f"{p['temperature']}°{p['temperatureUnit']}",
            "wind": f"{p.get('windSpeed')} {p.get('windDirection') or ''}".strip(),
            "pop": (p.get("probabilityOfPrecipitation") or {}).get("value"),
            "short": p.get("shortForecast"), "detail": (p.get("detailedForecast") or "")[:260],
        } for p in periods]
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"forecast: {e}")
    return out


def fetch_afd(office):
    lst = get_json(f"https://api.weather.gov/products/types/AFD/locations/{office}")
    g = lst.get("@graph") or []
    if not g:
        raise RuntimeError("no AFD listed")
    prod = get_json(g[0]["@id"])
    text = prod.get("productText", "")
    m = re.search(r"\.(SYNOPSIS|DISCUSSION|UPDATE|SHORT TERM)", text)
    start = m.start() if m else 0
    end = len(text)
    for marker in ("\n.AVIATION", "\n.MARINE", "\n.HYDROLOGY", "\n.FIRE WEATHER", "\n.CLIMATE"):
        i = text.find(marker, start)
        if i != -1:
            end = min(end, i)
    body = text[start:end].strip()
    body = re.sub(r"\n(?!\n)", " ", body)
    body = re.sub(r" {2,}", " ", body)
    return {"office": office, "issued": prod.get("issuanceTime"), "text": body[:4500]}


# ----------------------------------------------------------------------- NWS alerts
WINTER_EVENT = re.compile(r"winter|snow|blizzard|avalanche|ice storm|freez|wind chill|cold", re.I)
MTN_AREA = re.compile(r"cascades of|olympics|\\bpass(es)?\\b|mountains", re.I)


def fetch_alerts():
    """Active NWS alerts for Washington that matter for mountain travel: any winter-type
    event, plus any other event whose area names the Cascades, Olympics or the passes."""
    d = get_json("https://api.weather.gov/alerts/active?area=WA")
    out = []
    for f in d.get("features", []):
        p = f.get("properties", {})
        head = p.get("headline") or ""
        if p.get("messageType") == "Cancel" or re.search(r"replaced|cancelled", head, re.I):
            continue
        ev, area = p.get("event") or "", p.get("areaDesc") or ""
        if not (WINTER_EVENT.search(ev) or MTN_AREA.search(area)):
            continue

        def loc(t):
            return dt.datetime.fromisoformat(t).astimezone(TZ).strftime("%a %m/%d %I:%M %p").replace(" 0", " ") if t else None

        desc = re.sub(r"\s+", " ", p.get("description") or "")
        what = re.search(r"\* WHAT\.\.\.(.*?)(?=\* WHERE|\* WHEN|$)", desc)
        out.append({"event": ev, "severity": p.get("severity"), "area": area[:220], "onset": loc(p.get("onset")),
                    "ends": loc(p.get("ends") or p.get("expires")), "what": (what.group(1).strip() if what else desc)[:360],
                    "office": p.get("senderName"), "winter": bool(WINTER_EVENT.search(ev))})
    out.sort(key=lambda a: (not a["winter"], a["event"]))
    return out


# ---------------------------------------------------------------------- Cliff Mass blog
def fetch_cliffmass(today):
    """Latest posts on the Cliff Mass Weather Blog (Blogger JSON feed): title, date, link and a
    short lead. Posts older than 10 days are dropped."""
    d = get_json("https://cliffmass.blogspot.com/feeds/posts/default?alt=json&max-results=5", ua=BROWSER_UA)
    out = []
    for e in d.get("feed", {}).get("entry", []):
        date = e["published"]["$t"][:10]
        if (today - dt.date.fromisoformat(date)).days > 10:
            continue
        link_ = next((l["href"] for l in e.get("link", []) if l.get("rel") == "alternate"), "https://cliffmass.blogspot.com/")
        body = squash((e.get("content") or e.get("summary") or {}).get("$t", ""))
        out.append({"date": date, "title": squash(e["title"]["$t"]), "url": link_, "lead": body[:260]})
    return out


# --------------------------------------------------------------------------- SNOTEL
def fetch_snotel(stations, today):
    trip = ",".join(s["triplet"] for s in stations)
    b = (today - dt.timedelta(days=9)).isoformat()
    url = ("https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/data?stationTriplets="
           f"{urllib.parse.quote(trip)}&elements=SNWD,WTEQ,TOBS&duration=DAILY&beginDate={b}"
           f"&endDate={today.isoformat()}&periodRef=END")
    data = get_json(url)
    by = {s["triplet"]: s for s in stations}
    out = []
    for st in data:
        tr = st.get("stationTriplet")
        meta = by.get(tr, {})
        series = {}
        for el in st.get("data", []):
            code = el["stationElement"]["elementCode"]
            series[code] = [(v["date"], v["value"]) for v in el.get("values", []) if v.get("value") is not None]
        snwd = series.get("SNWD", [])

        def back(vals, days):
            if not vals:
                return None
            target = (dt.date.fromisoformat(vals[-1][0][:10]) - dt.timedelta(days=days)).isoformat()
            return next((v for d, v in vals if d[:10] == target), None)

        latest = snwd[-1] if snwd else (None, None)
        d1, d7 = back(snwd, 1), back(snwd, 7)
        out.append({
            "triplet": tr, "name": meta.get("name") or tr, "elev_ft": meta.get("elev_ft"),
            "as_of": latest[0], "depth_in": latest[1],
            "depth_24h_change_in": round(latest[1] - d1, 1) if latest[1] is not None and d1 is not None else None,
            "depth_7d_change_in": round(latest[1] - d7, 1) if latest[1] is not None and d7 is not None else None,
            "swe_in": series["WTEQ"][-1][1] if series.get("WTEQ") else None,
            "temp_f": series["TOBS"][-1][1] if series.get("TOBS") else None,
        })
    return out


# ------------------------------------------------------------------------- OpenSnow
def fetch_opensnow(slugs):
    out = {"daily_snow": None, "locations": {}, "errors": []}
    try:
        t = squash(http_get("https://opensnow.com/dailysnow/washington", ua=BROWSER_UA))
        summ = re.search(r"Summary (.*?) (?:Short Term Forecast|Extended Forecast|Previous Daily Snow|No need to refresh)", t)
        posted = re.search(r"Posted (.*?) ([A-Z][a-z]+ \d{1,2}, \d{4}) (.*?) Add to Favorites", t)
        author = re.search(r"By ([A-Z][\w.'-]+(?: [A-Z][\w.'-]+)+), Meteorologist", t)
        out["daily_snow"] = {
            "headline": posted.group(3).strip() if posted else None,
            "posted": f"{posted.group(1)} ({posted.group(2)})" if posted else None,
            "author": author.group(1) if author else None,
            "summary": summ.group(1).strip() if summ else None,
            "url": "https://opensnow.com/dailysnow/washington",
        }
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"dailysnow: {e}")
    for slug in sorted(set(slugs)):
        url = f"https://opensnow.com/location/{slug}"
        try:
            t = squash(http_get(url, ua=BROWSER_UA, retries=0))

            def num(label, t=t):
                m = re.search(label + r'\s+(\d+)"', t)
                return int(m.group(1)) if m else None

            name = re.search(r"^(.*?) Snow Forecast \| OpenSnow", t)
            opening = re.search(r"Opening ([A-Z][a-z]{2} \d{1,2})", t)
            status = re.search(r"(Open \(\d+%\)|Closed|Opening [A-Z][a-z]{2} \d{1,2})", t)
            out["locations"][slug] = {
                "name": name.group(1).strip() if name else slug,
                "last_24h_in": num("Last 24 Hours"), "prev_1_5_in": num("Prev 1-5 Days"),
                "next_1_5_in": num("Next 1-5 Days"), "next_6_10_in": num("Next 6-10 Days"),
                "opening": opening.group(1) if opening else None, "url": url,
                "status": status.group(1) if status else None,
            }
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{slug}: {e}")
    return out


# ------------------------------------------------------ Cascade Mountain Weather (blog)
def fetch_cmw():
    """Latest forecast post on cascademountainweather.com (independent WA mountain forecaster):
    title, post date, the site's own one-line summary, and the link. Nothing else is copied."""
    base = "https://www.cascademountainweather.com"
    raw = http_get(base + "/", ua=BROWSER_UA)
    m = re.search(r'id="latest-post-preview">(.*?)</div>', raw, re.S)
    if not m:
        raise RuntimeError("latest-post-preview block not found")
    blk = m.group(1)
    a = re.search(r'<h3>\s*<a href="([^"]+)">(.*?)</a>', blk, re.S)
    dte = re.search(r'class="post-date">\s*Posted:\s*([^<]+)<', blk)
    summ = re.search(r'class="post-summary">(.*?)</p>', blk, re.S)
    return {"title": squash(a.group(2)) if a else None,
            "url": (base + a.group(1)) if a else base,
            "posted": dte.group(1).strip() if dte else None,
            "summary": squash(summ.group(1))[:400] if summ else None}


# ------------------------------------------------------------ Kyle Miller (blog posts)
def fetch_kyle(today):
    """Latest posts on whereiskylemiller.com via the site's public WordPress API.
    Titles, dates and links only. Flags whether anything is recent."""
    posts = get_json("https://www.whereiskylemiller.com/wp-json/wp/v2/posts?per_page=6&_fields=date,link,title")
    out = [{"date": p["date"][:10], "title": squash(p["title"]["rendered"]), "url": p["link"]} for p in posts]
    newest = out[0]["date"] if out else None
    age = (today - dt.date.fromisoformat(newest)).days if newest else None
    return {"posts": out, "newest": newest, "days_since_newest": age, "recent": [p for p in out if (today - dt.date.fromisoformat(p["date"])).days <= 30]}


# ------------------------------------------------------------------------------ TAY
TAY_REGION_RE = re.compile(r"WA (?:Snoqualmie Pass|Stevens Pass|Olympics|elsewhere|Cascades (?:West|East) Slopes (?:North|Central|South)(?: \([^)]*\))?)")


def fetch_tay(today, days=21):
    raw = http_get("https://turns-all-year.com/trip-reports", ua=BROWSER_UA)
    cards = raw.split('<div class="card tr-intro">')[1:]
    out = []
    for c in cards:
        d = re.search(r"cck_tr_date.*?(\d{2}/\d{2}/\d{2})", c, re.S)
        a = re.search(r'<a href="(/trip-reports/[^"]+)">([^<]+)</a>', c)
        u = re.search(r"fa-user-o[^>]*></i>\s*([^<]+)<", c)
        if not (d and a):
            continue
        try:
            tr_date = dt.datetime.strptime(d.group(1), "%m/%d/%y").date()
        except ValueError:
            continue
        if (today - tr_date).days > days:
            continue
        region = None
        i = c.find("value_tr_region")
        if i != -1:
            m = TAY_REGION_RE.search(squash(c[i:i + 800]))
            region = m.group(0).strip() if m else None
        out.append({"date": tr_date.isoformat(), "title": htmlmod.unescape(a.group(2).strip()),
                    "url": "https://turns-all-year.com" + a.group(1),
                    "author": u.group(1).strip() if u else None, "region": region})
    return out


# ----------------------------------------------------------------------------- Roads
def fetch_rainier():
    url = "https://www.nps.gov/mora/planyourvisit/road-status.htm"
    t = squash(http_get(url, ua=BROWSER_UA))
    labels = {
        "Nisqually Entrance -> Longmire": r"Nisqually Entrance to Longmire",
        "Longmire -> Paradise": r"Longmire to Paradise",
        "Stevens Canyon Rd": r"Stevens Canyon Road",
        "SR 410 Chinook (north entrance)": r"SR ?410 \(Chinook Pass\)",
        "SR 123 Cayuse (south entrance)": r"SR ?123 \(Cayuse Pass\)",
        "White River Rd": r"White River Road",
        "Sunrise Rd": r"Sunrise Road",
        "Mowich Lake Rd": r"Mowich Lake Road",
        "Westside Rd": r"Westside Road",
    }
    roads = {}
    stop = "|".join([r" OPEN\b", r" CLOSED\b", r" NOTE"] + [" " + l for l in labels.values()])
    for k, lab in labels.items():
        m = re.search(lab + r"[^.]{0,120}?\b(OPEN|CLOSED)\b((?:(?!" + stop + r")[^.]){0,110})", t)
        roads[k] = (m.group(1) + m.group(2).rstrip(" ,")).strip() if m else "not found"
    note = re.search(r"(The gate at Longmire[^.]*\.)", t)
    return {"roads": roads, "gate_note": note.group(1) if note else None, "url": url}


def fetch_hurricane():
    url1 = "https://www.nps.gov/olym/planyourvisit/hurricane-ridge-in-winter.htm"
    url2 = "https://www.nps.gov/olym/planyourvisit/current-road-conditions.htm"
    t1 = squash(http_get(url1, ua=BROWSER_UA))
    season = re.search(r"(\d{4}-\d{4} Winter Season[^.]*\.(?:[^.]*\.){0,2})", t1)
    general = re.search(r"(Hurricane Ridge(?:'s)? winter season[^.]*\.)", t1)
    hours = re.findall(r"([^.]*(?:Friday|Saturday|Sunday|9 ?a\.?m\.?|chains)[^.]*\.)", t1)[:3]
    t2 = squash(http_get(url2, ua=BROWSER_UA))
    cur = re.findall(r"([^.]*Hurricane Ridge Road[^.]*\.)", t2)[:3]
    return {"season_note": season.group(1) if season else (general.group(1) if general else None),
            "hours_notes": hours, "current_road_conditions": cur, "urls": [url1, url2]}


PASSES_OF_INTEREST = ("snoqualmie", "stevens", "white pass", "blewett", "chinook", "cayuse",
                      "north cascade", "baker", "crystal")


def fetch_wsdot(code):
    data = get_json("https://wsdot.wa.gov/Traffic/api/MountainPassConditions/MountainPassConditionsREST.svc/"
                    f"GetMountainPassConditionsAsJson?AccessCode={urllib.parse.quote(code)}")
    out = []
    for p in data:
        name = p.get("MountainPassName", "")
        if not any(k in name.lower() for k in PASSES_OF_INTEREST):
            continue
        m = re.search(r"/Date\((\d+)", p.get("DateUpdated", "") or "")
        ts = dt.datetime.fromtimestamp(int(m.group(1)) / 1000, TZ).strftime("%a %m/%d %H:%M") if m else p.get("DateUpdated")
        r1, r2 = p.get("RestrictionOne") or {}, p.get("RestrictionTwo") or {}
        out.append({
            "pass": name, "elev_ft": p.get("ElevationInFeet"), "temp_f": p.get("TemperatureInFahrenheit"),
            "road": p.get("RoadCondition"), "weather": p.get("WeatherCondition"),
            "restrictions": [f"{r1.get('TravelDirection')}: {r1.get('RestrictionText')}",
                             f"{r2.get('TravelDirection')}: {r2.get('RestrictionText')}"],
            "advisory": p.get("TravelAdvisoryActive"), "updated": ts,
        })
    return out


# ----------------------------------------------------------------------------- Digest
def fmt(v, suffix=""):
    return "–" if v is None else f"{v}{suffix}"


def build_digest(snap, cfg, sources):
    L = []
    today = snap["date"]
    L.append(f"# Backcountry conditions digest — {today}")
    L.append(f"_Generated {snap['generated_at']} · home: {cfg['home']['name']} · radius {cfg['max_drive_hours']} h · "
             f"raw JSON alongside this file_\n")
    ml = snap.get("nwac", {}).get("map_layer", {})
    any_zone = next(iter(ml.values()), {}) if ml else {}
    if any_zone:
        if any_zone.get("off_season"):
            L.append(f"**NWAC season status:** OFF-SEASON — daily avalanche forecasts resume about "
                     f"{(any_zone.get('end_date') or '')[:10]}. Treat all terrain as unrated; early-season hazards "
                     f"(thin cover, rocks, creek holes, early wind slabs on the volcanoes) apply.\n")
        else:
            fc_types = {f.get("product_type") for f in snap.get("nwac", {}).get("forecasts", {}).values()}
            if fc_types and "forecast" not in fc_types:
                L.append("**NWAC season status:** IN SEASON, but daily zone forecasts are not published yet — the seasonal "
                         "summary statement is shown below. Treat terrain as unrated.\n")
            else:
                L.append("**NWAC season status:** IN SEASON — forecasts below are the current products.\n")

    # 1. Avalanche
    L.append("## 1. Avalanche — NWAC")
    fcs = snap.get("nwac", {}).get("forecasts", {})
    L.append("| Zone | Drive | Today L / M / U | Tomorrow L / M / U | Problems | Map-layer status |")
    L.append("|---|---|---|---|---|---|")
    for z in snap["zones"]:
        zid = str(z["nwac_zone_id"])
        f = fcs.get(zid)
        m = ml.get(zid, {})
        if f and f.get("product_type") != "forecast":
            dcur = dtom = f"no daily forecast ({f['product_type']})"
            probs = "–"
        elif f:
            cur = next((d for d in f["danger"] if d["day"] == "current"), {})
            tom = next((d for d in f["danger"] if d["day"] == "tomorrow"), {})
            dcur = f"{cur.get('lower','–')} / {cur.get('middle','–')} / {cur.get('upper','–')}"
            dtom = f"{tom.get('lower','–')} / {tom.get('middle','–')} / {tom.get('upper','–')}"
            probs = "; ".join(f"{p['name']} ({p['likelihood']}, {'/'.join(p['elevation_bands'])})" for p in f["problems"]) or "none listed"
        else:
            dcur = dtom = "no forecast"
            probs = "–"
        L.append(f"| {z['name']} | {z['drive_hours']} h | {dcur} | {dtom} | {probs} | {m.get('danger','–')}"
                 f"{' ⚠ WARNING' if m.get('warning') else ''} |")
    L.append("")
    seen = set()
    for z in snap["zones"]:
        zid = str(z["nwac_zone_id"])
        f = fcs.get(zid)
        if not f or f.get("product_id") in seen:
            continue
        seen.add(f.get("product_id"))
        covers = [v["zone"] for k, v in fcs.items() if v.get("product_id") == f.get("product_id")]
        title = f["zone"] if len(covers) == 1 else f"{f['product_type'].title()} covering {', '.join(covers)}"
        L.append(f"### {title} — {f['product_type']} published {f['published']} (expires {f['expires']})")
        if f["bottom_line"]:
            L.append(f"**Bottom line:** {f['bottom_line']}\n")
        if f.get("announcement"):
            L.append(f"_Announcement:_ {f['announcement']}\n")
        for p in f["problems"]:
            L.append(f"- **{p['name']}** — likelihood {p['likelihood']}, size {'-'.join(p['size'] or [])}, "
                     f"elevations {', '.join(p['elevation_bands'])}, aspects {', '.join(p['aspects'])}. {p['discussion']}")
        if f["hazard_discussion"]:
            L.append(f"\n_Discussion:_ {f['hazard_discussion']}")
        if f["weather_discussion"]:
            L.append(f"\n_NWAC weather:_ {f['weather_discussion']}")
        L.append(f"\nSource: {z['nwac_url']}\n")
    if not fcs:
        L.append("_No zone forecasts published for this date (off-season or fetch error — see Data quality)._\n")

    # 1a. Ranking by NWAC avalanche danger
    rk = snap.get("avalanche_ranking") or {}
    dn = cfg["danger_names"]

    def dname(v):
        return dn.get(str(v), str(v)) if v is not None else "unrated"

    L.append("## 1a. Ranked by NWAC avalanche danger (lowest first) — THIS IS THE REPORT'S RANKING ORDER")
    L.append(f"_{rk.get('basis', '')}_\n")
    if not rk.get("any_rated"):
        L.append("**NWAC has issued no danger ratings for any zone today, so every row is _unrated_ and the order below is "
                 "drive time only. Do not present this as an avalanche ranking; say the avalanche picture is unassessed.**\n")
    L.append("### Zones")
    L.append("| Rank | Zone | Today L / M / U | Tomorrow L / M / U | Highest (basis) | Problems | Drive |")
    L.append("|---|---|---|---|---|---|---|")
    for r in rk.get("zones", []):
        bt, bm = r.get("by_band_today") or {}, r.get("by_band_tomorrow") or {}
        L.append(f"| {r['rank']} | {r['zone']} | {' / '.join(dname(bt.get(b)) for b in BANDS)} | "
                 f"{' / '.join(dname(bm.get(b)) for b in BANDS)} | "
                 f"{dname(r['danger_tomorrow'] if r['danger_tomorrow'] is not None else r['danger_today'])} | "
                 f"{'; '.join(r['problems']) or '–'} | {r['drive_hours']} h |")
    L.append("\n### Tours")
    L.append("| Rank | Tour | Zone (tier) | Bands touched | Danger today → tomorrow | Problems overlapping its aspects/bands | Drive |")
    L.append("|---|---|---|---|---|---|---|")
    for r in rk.get("tours", []):
        L.append(f"| {r['rank']} | {r['tour']} | {r['zone']} ({r['tier']}) | {', '.join(r['bands'])} | "
                 f"{dname(r['danger_today'])} → {dname(r['danger_tomorrow'])} | {'; '.join(r['problems']) or '–'} | {r['drive_hours']} h |")
    L.append("")

    # 1b. NWAC mountain weather
    nw = snap.get("nwac_weather") or {}
    L.append("## 1b. NWAC Mountain Weather Forecast")
    if nw.get("zones"):
        L.append(f"_Source: {nw.get('source')} · published {nw.get('published')}_\n")
        for zid, w in nw["zones"].items():
            zname = ml.get(zid, {}).get("name") or zid
            L.append(f"### {zname}")
            if w.get("discussion"):
                L.append(w["discussion"])
            if w.get("weather_data"):
                L.append("```json\n" + json.dumps(w["weather_data"])[:2500] + "\n```")
            L.append("")
    elif nw.get("text"):
        L.append(f"_Source: {nw.get('source')}_\n\n{nw['text']}\n")
    else:
        L.append(f"- {'⚠ ' + str(nw.get('errors')) if nw.get('errors') else 'skipped / not published'}\n")

    # 2. Snow forecast
    L.append("## 2. Snow forecast — NWS gridpoints (7 days, local days)")
    L.append("_Quantitative snowfall from the NWS grid. Snow level = freezing-rain/snow transition altitude; compare it with each tour's trailhead and summit elevation. Gusts are the daily max._\n")
    for z in snap["zones"]:
        n = snap.get("nws", {}).get(z["id"])
        if not n:
            continue
        L.append(f"### {z['name']} — {n.get('label')} (grid {n.get('grid')}, point elev {fmt(n.get('elevation_ft'),' ft')})")
        if n.get("daily"):
            tot = sum(r["snow_in"] for r in n["daily"])
            L.append(f"**7-day new snow at the forecast point: {tot:.1f} in**  ·  "
                     + "  ".join(f"{r['dow']} {r['snow_in']:.0f}\"" for r in n["daily"]))
            L.append("| Day | New snow | QPF | Snow level ft | Temp °F | Gust mph | Sky % | PoP % | Wx |")
            L.append("|---|---|---|---|---|---|---|---|---|")
            for r in n["daily"]:
                sl = (f"{r['snowlevel_min_ft']}–{r['snowlevel_max_ft']}" if r["snowlevel_min_ft"] is not None else "–")
                L.append(f"| {r['dow']} {r['date'][5:]} | {r['snow_in']:.1f}\" | {r['qpf_in']:.2f}\" | {sl} | "
                         f"{fmt(r['tmin_f'])}–{fmt(r['tmax_f'])} | {fmt(r['gust_max_mph'])} | {fmt(r['sky_avg_pct'])} | "
                         f"{fmt(r['pop_max_pct'])} | {', '.join(r['weather']) or '–'} |")
        for p in (n.get("periods") or [])[:6]:
            L.append(f"- {p['name']}: {p['short']} · {p['temp']} · wind {p['wind']} · PoP {fmt(p['pop'],'%')}")
        for e in n.get("errors", []):
            L.append(f"- ⚠ {e}")
        L.append("")

    # 3. AFDs
    L.append("## 3. NWS Area Forecast Discussions")
    for a in snap.get("afd", []):
        if "text" in a:
            L.append(f"### {a['office']} — issued {a['issued']}\n{a['text']}\n")
        else:
            L.append(f"- ⚠ {a.get('error')}")
    L.append("")

    al = snap.get("alerts")
    L.append("## 3b. NWS active alerts (winter events, and anything naming the mountains or passes)")
    if isinstance(al, list):
        if not al:
            L.append("- None active.")
        for a in al:
            L.append(f"- **{a['event']}** ({a['severity']}) · {a['area']} · {a['onset']} to {a['ends']} · {a['what']}")
    else:
        L.append(f"- {'skipped' if al is None else '⚠ ' + str(al)}")
    cmass = snap.get("cliffmass")
    L.append("\n## 3c. Cliff Mass Weather Blog (posts from the last 10 days)")
    if isinstance(cmass, list):
        for c_ in cmass:
            L.append(f"- {c_['date']} · **{c_['title']}** · {c_['url']}\n  > {c_['lead']}")
        if not cmass:
            L.append("- No recent posts.")
        L.append("Paraphrase and link; do not copy the posts.")
    else:
        L.append(f"- {'skipped' if cmass is None else '⚠ ' + str(cmass)}")
    L.append("")

    # 4. OpenSnow
    os_ = snap.get("opensnow", {})
    L.append("## 4. OpenSnow (public portions only)")
    ds = os_.get("daily_snow") or {}
    if ds.get("summary") or ds.get("headline"):
        L.append(f"**Washington Daily Snow — {ds.get('headline') or ''}** ({ds.get('author') or 'OpenSnow'}, posted {ds.get('posted')})")
        L.append(f"> {ds.get('summary')}\n")
        L.append(f"Full post (login): {ds.get('url')}\n")
    if os_.get("locations"):
        L.append("| Location | Last 24 h | Prev 1–5 d | Next 1–5 d | Next 6–10 d | Opening |")
        L.append("|---|---|---|---|---|---|")
        for slug, loc in os_["locations"].items():
            L.append(f"| [{loc['name']}]({loc['url']}) | {fmt(loc['last_24h_in'],'\"')} | {fmt(loc['prev_1_5_in'],'\"')} | "
                     f"{fmt(loc['next_1_5_in'],'\"')} | {fmt(loc['next_6_10_in'],'\"')} | {fmt(loc['opening'])} |")
    for e in os_.get("errors", []):
        L.append(f"- ⚠ {e}")
    L.append("")

    cm = snap.get("cmw")
    L.append("## 4b. Cascade Mountain Weather (independent forecaster, latest post)")
    if isinstance(cm, dict):
        L.append(f"**{cm.get('title')}** (posted {cm.get('posted')}; check the date, posts can be a week old)")
        L.append(f"> {cm.get('summary')}\n")
        L.append(f"Read it: {cm.get('url')} . Paraphrase and link; do not copy the post.\n")
    else:
        L.append(f"- {'skipped' if cm is None else '⚠ ' + str(cm)}\n")

    # 5. SNOTEL
    L.append("## 5. Snowpack — SNOTEL (daily, inches)")
    sn = {s["triplet"]: s for s in snap.get("snotel", []) if isinstance(s, dict) and "triplet" in s}
    L.append("| Zone | Station (elev) | As of | Depth | Δ24h | Δ7d | SWE | Temp °F | Skiable? |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for z in snap["zones"]:
        thr = z.get("skiable_depth_in", {})
        for st in z.get("snotel", []):
            s = sn.get(st["triplet"])
            if not s:
                L.append(f"| {z['name']} | {st['name']} ({st['elev_ft']} ft) | – | no data | | | | | |")
                continue
            verdict = ""
            if st["triplet"] == thr.get("station") and s["depth_in"] is not None:
                verdict = ("GOOD base" if s["depth_in"] >= thr["good"] else
                           "thin but skiable" if s["depth_in"] >= thr["min"] else "too thin")
            L.append(f"| {z['name']} | {s['name']} ({fmt(s['elev_ft'])} ft) | {fmt(s['as_of'])} | {fmt(s['depth_in'],'\"')} | "
                     f"{fmt(s['depth_24h_change_in'])} | {fmt(s['depth_7d_change_in'])} | {fmt(s['swe_in'])} | {fmt(s['temp_f'])} | {verdict} |")
    L.append("")

    # 6. Roads
    L.append("## 6. Roads & access")
    w = snap.get("wsdot")
    if isinstance(w, list):
        L.append("### WSDOT mountain passes")
        L.append("| Pass | Elev | Temp | Road | Weather | Restrictions | Updated |")
        L.append("|---|---|---|---|---|---|---|")
        for p in w:
            L.append(f"| {p['pass']} | {fmt(p['elev_ft'])} | {fmt(p['temp_f'])} | {p['road']} | {p['weather']} | "
                     f"{'; '.join(p['restrictions'])} | {p['updated']} |")
    else:
        L.append(f"### WSDOT mountain passes — {w or 'skipped'}. Manual: https://wsdot.com/travel/real-time/mountainpasses")
    r = snap.get("rainier")
    if isinstance(r, dict):
        L.append("\n### Mount Rainier (NPS)")
        for k, v in r["roads"].items():
            L.append(f"- {k}: **{v}**")
        if r.get("gate_note"):
            L.append(f"- {r['gate_note']}")
        L.append(f"- Source: {r['url']}")
    else:
        L.append(f"\n### Mount Rainier — {'skipped' if r is None else '⚠ ' + str(r)}")
    h = snap.get("hurricane")
    if isinstance(h, dict):
        L.append("\n### Hurricane Ridge (NPS)")
        if h.get("season_note"):
            L.append(f"- {h['season_note']}")
        for n in h.get("current_road_conditions", []):
            L.append(f"- {n}")
        for n in h.get("hours_notes", [])[:2]:
            L.append(f"- {n}")
    else:
        L.append(f"\n### Hurricane Ridge — {'skipped' if h is None else '⚠ ' + str(h)}")
    L.append("- Seasonal closures: SR 20 (Washington Pass), SR 410 Chinook and SR 123 Cayuse close for winter (typically late Nov → May). "
             "Current status: WSDOT feed above when configured, else the Rainier lines / WSDOT site.\n")

    # 7. Beta
    L.append("## 7. Community beta")
    tay = snap.get("tay")
    if isinstance(tay, list):
        L.append(f"### Turns All Year — trip reports in the last 21 days ({len(tay)})")
        for t in tay:
            L.append(f"- {t['date']} · **{t['title']}** · {t.get('region') or 'region ?'} · {t.get('author') or ''} · {t['url']}")
        if not tay:
            L.append("- none in the window")
    else:
        L.append(f"### Turns All Year — {'skipped' if tay is None else '⚠ ' + str(tay)}")
    ky = snap.get("kyle")
    if isinstance(ky, dict):
        L.append(f"\n### Kyle Miller's blog — newest post {ky.get('newest')} ({ky.get('days_since_newest')} days ago)")
        if ky.get("recent"):
            for p_ in ky["recent"]:
                L.append(f"- {p_['date']} · **{p_['title']}** · {p_['url']}")
        else:
            L.append("- No posts in the last 30 days. Use the regional trip-report index linked on each zone as route reference, not as current conditions.")
    L += field_reports.digest_lines(snap.get("field_reports") or {"status": "skipped", "window": [today, today]})
    L.append("\n### Other manual checks")
    for m in sources.get("manual_links", []):
        L.append(f"- {m['name']}: {m['url']} — {m.get('why','')}")
    L.append("")

    # 8. Zone reference
    L.append("## 8. Zone reference (from config/zones.json)")
    L.append("| Zone | Tier | Drive | NWAC zone | Resort on a pass | Tours in config |")
    L.append("|---|---|---|---|---|---|")
    for z in snap["zones"]:
        passes = ", ".join(f"{r['name']} ({r['pass']})" for r in z.get("resorts", []) if "none" not in r["pass"] and "not held" not in r["pass"]) or "–"
        L.append(f"| {z['name']} | {z['tier']} | {z['drive_hours']} h / {z['drive_miles']} mi | {z['nwac_zone_id']} | {passes} | {len(z.get('tours', []))} |")
    L.append("")

    # 8b. Stretch: Whistler via Avalanche Canada
    av = snap.get("avcan")
    L.append("## 8b. Stretch — Whistler Blackcomb (Avalanche Canada, Sea to Sky)")
    if isinstance(av, dict):
        L.append(f"**{av['title']}** — issued {av['issued']}, valid until {av['valid_until']}"
                 + (f", confidence {av['confidence']}" if av.get("confidence") else ""))
        if av.get("highlights"):
            L.append(f"> {av['highlights']}")
        if av.get("ratings"):
            L.append("\n| Day | Alpine | Treeline | Below treeline |\n|---|---|---|---|")
            for r in av["ratings"]:
                L.append(f"| {r['day']} | {r['alpine']} | {r['treeline']} | {r['below_treeline']} |")
        for p in av.get("problems", []):
            L.append(f"- **{p['type']}** — {p['likelihood']}, size {p['size']}, {', '.join(p['aspects'])} / {', '.join(p['elevations'])}. {p['comment']}")
        for k, v in av.get("summaries", {}).items():
            if v:
                L.append(f"\n_{k}:_ {v}")
        L.append(f"\nSource: {av['url']} · Whistler is ~4.5 h + border: weekend trip, not ranked.\n")
    else:
        L.append(f"- {'skipped' if av is None else '⚠ ' + str(av)}\n")

    # 9. Data quality
    L.append("## 9. Data quality")
    errs = snap.get("errors", [])
    if errs:
        for e in errs:
            L.append(f"- ⚠ {e}")
    else:
        L.append("- All sources fetched without error.")
    L.append(f"- Skipped by flag: {', '.join(snap.get('skipped', [])) or 'none'}")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, America/Los_Angeles)")
    ap.add_argument("--out", default=os.path.join(ROOT, "data"))
    ap.add_argument("--zones", help="comma-separated zone ids to include")
    ap.add_argument("--skip", default="", help="comma-separated sources to skip")
    ap.add_argument("--print", action="store_true", help="also print the digest to stdout")
    args = ap.parse_args()

    load_env()
    cfg = json.load(open(os.path.join(ROOT, "config", "zones.json"), encoding="utf-8"))
    sources = json.load(open(os.path.join(ROOT, "config", "sources.json"), encoding="utf-8"))
    today = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(TZ).date()
    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    zones = cfg["zones"]
    if args.zones:
        want = {z.strip() for z in args.zones.split(",")}
        zones = [z for z in zones if z["id"] in want]

    snap = {"date": today.isoformat(), "generated_at": dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M %Z"),
            "zones": zones, "errors": [], "skipped": sorted(skip)}

    def run(name, fn, *a):
        if name in skip:
            return None
        log(f"[{name}] fetching…")
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001
            snap["errors"].append(f"{name}: {e}")
            log(f"[{name}] ⚠ {e}")
            return f"error: {e}"

    nw = run("nwac", fetch_nwac, zones, today, cfg["danger_names"])
    snap["nwac"] = nw if isinstance(nw, dict) else {"map_layer": {}, "forecasts": {}, "errors": [] if nw is None else [str(nw)]}
    snap["errors"] += [f"nwac: {e}" for e in snap["nwac"].get("errors", [])]
    try:
        snap["avalanche_ranking"] = rank_by_nwac(snap)
    except Exception as e:  # noqa: BLE001
        snap["avalanche_ranking"] = {}
        snap["errors"].append(f"avalanche_ranking: {e}")

    nwx = run("nwac_weather", fetch_nwac_weather, sorted({str(z["nwac_zone_id"]) for z in zones}, key=int))
    snap["nwac_weather"] = nwx if isinstance(nwx, dict) else {"errors": [] if nwx is None else [str(nwx)]}
    snap["errors"] += [f"nwac_weather: {e}" for e in snap["nwac_weather"].get("errors", [])]

    snap["nws"] = {}
    if "nws" not in skip:
        for z in zones:
            res = run("nws", fetch_nws, z, today)
            if isinstance(res, dict):
                snap["nws"][z["id"]] = res
                snap["errors"] += [f"nws {z['id']}: {e}" for e in res.get("errors", [])]

    snap["afd"] = []
    if "afd" not in skip:
        for office in sorted({z["nws"]["office"] for z in zones}):
            res = run("afd", fetch_afd, office)
            snap["afd"].append(res if isinstance(res, dict) else {"office": office, "error": res})

    nw_path = os.path.join(ROOT, "config", "northwest.json")
    nw_cfg = json.load(open(nw_path, encoding="utf-8")) if os.path.exists(nw_path) else {}
    stations = [s for z in zones for s in z.get("snotel", [])]
    stations += [r["snotel"] for r in nw_cfg.get("road_trips", []) if r.get("snotel")]
    sn = run("snotel", fetch_snotel, stations, today)
    snap["snotel"] = sn if isinstance(sn, list) else []

    slugs = [s for z in zones for s in z.get("opensnow_slugs", [])]
    slugs += [f["slug"] for f in nw_cfg.get("favorites", [])]
    slugs += [r["opensnow"] for r in nw_cfg.get("road_trips", []) if r.get("opensnow")]
    wanted_map = [r["map_id"] for r in nw_cfg.get("road_trips", []) if r.get("map_id")]
    if wanted_map and "nwac" not in skip:
        def fetch_nw_map(ids):
            ml = get_json(f"{NAC}/products/map-layer")
            out = {}
            for f in ml.get("features") or []:
                if f.get("id") in ids:
                    p = f.get("properties", {})
                    out[str(f["id"])] = {"name": p.get("name"), "center_id": p.get("center_id"), "danger": p.get("danger"),
                                         "danger_level": p.get("danger_level"), "off_season": p.get("off_season"), "link": p.get("link")}
            return out
        nm = run("nw_map", fetch_nw_map, wanted_map)
        snap["nw_map_layer"] = nm if isinstance(nm, dict) else {}
    osn = run("opensnow", fetch_opensnow, slugs)
    snap["opensnow"] = osn if isinstance(osn, dict) else {"errors": [] if osn is None else [str(osn)]}
    snap["errors"] += [f"opensnow: {e}" for e in snap["opensnow"].get("errors", [])]

    snap["alerts"] = run("alerts", fetch_alerts)
    snap["cliffmass"] = run("cliffmass", fetch_cliffmass, today)
    snap["cmw"] = run("cmw", fetch_cmw)
    snap["tay"] = run("tay", fetch_tay, today)
    snap["rainier"] = run("rainier", fetch_rainier)
    snap["hurricane"] = run("hurricane", fetch_hurricane)
    pt = next((d.get("avcan_point") for d in cfg.get("stretch_destinations", []) if d.get("avcan_point")), None)
    snap["avcan"] = run("avcan", fetch_avcan, pt["lat"], pt["lon"]) if pt else "no avcan_point configured"
    code = os.environ.get("WSDOT_ACCESS_CODE", "").strip()
    snap["wsdot"] = run("wsdot", fetch_wsdot, code) if code else "WSDOT_ACCESS_CODE not set (see .env.example)"
    if "field_reports" not in skip:
        log("[field_reports] fetching…")
        fr = field_reports.load(sources, today, (sources.get("field_reports_sheet") or {}).get("days", 7))
        if not fr["status"].startswith("read"):
            snap["errors"].append(f"field_reports: {fr['status']}")
        snap["field_reports"] = field_reports.public_copy(fr)  # no post links in the snapshot

    os.makedirs(args.out, exist_ok=True)
    jpath = os.path.join(args.out, f"{today.isoformat()}-conditions.json")
    mpath = os.path.join(args.out, f"{today.isoformat()}-conditions.md")
    with open(jpath, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, indent=1, default=str)
    digest = build_digest(snap, cfg, sources)
    with open(mpath, "w", encoding="utf-8") as fh:
        fh.write(digest)
    log(f"[done] {len(snap['errors'])} error(s). Digest: {mpath}")
    print(mpath)
    if args.print:
        print(digest)


if __name__ == "__main__":
    main()
