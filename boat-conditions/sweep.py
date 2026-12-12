#!/usr/bin/env python3
"""Boating conditions sweep for a 17 ft Montauk in four SF Bay Area zones.

Run:      python3 sweep.py [--out PATH] [--config PATH]
Selftest: python3 sweep.py --selftest

Fetches NWS marine forecasts, NDBC buoys, CO-OPS currents/tides and Open-Meteo
model data, then grades each zone x AM/PM for the next days. Standard library
only. All thresholds live in config.json.
"""
import argparse
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
RANK = {"GO": 0, "CAUTION": 1, "NO-GO": 2}
NAME = {0: "GO", 1: "CAUTION", 2: "NO-GO"}
DIRS16 = {"N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135,
          "SSE": 157.5, "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270,
          "WNW": 292.5, "NW": 315, "NNW": 337.5}
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
WEEKDAYS_LONG = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
MINUS = "−"
DASH = "–"


# ----------------------------------------------------------------- helpers
def load_config(path=None):
    with open(path or HERE / "config.json", encoding="utf-8") as f:
        return json.load(f)


def http_get(url, cfg):
    last = None
    n = cfg["http"]["retries"]
    for i in range(n + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": cfg["user_agent"], "Cache-Control": "no-cache", "Pragma": "no-cache"})
            with urllib.request.urlopen(req, timeout=cfg["http"]["timeout_s"]) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1 + i)
    raise RuntimeError(f"{url.split('?')[0]}: {last}")


def deg_to_compass(d):
    if d is None:
        return "var"
    names = list(DIRS16)
    return names[int((d % 360) / 22.5 + 0.5) % 16]


def is_westerly(deg, cfg):
    if deg is None:
        return False
    lo, hi = cfg["westerly_deg"]
    return lo <= deg % 360 <= hi


def hm(dt):
    return dt.strftime("%H:%M")


def fnum(x, nd=1):
    s = f"{x:.{nd}f}"
    if s.endswith(".0"):
        s = s[:-2]
    return s.replace("-", MINUS)


def rng(lo, hi):
    return fnum(hi) if lo == hi else f"{fnum(lo)}{DASH}{fnum(hi)}"


def to_local_naive(dt, tz):
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(tz).replace(tzinfo=None)


# ---------------------------------------------------------------- sun times
def sun_times(d, lat, lon, tzname):
    """NOAA solar formulas. Returns (sunrise, sunset) as naive local datetimes."""
    jd = d.toordinal() + 1721424.5 + 0.84
    T = (jd - 2451545.0) / 36525.0
    rad, deg = math.radians, math.degrees
    L0 = (280.46646 + T * (36000.76983 + T * 0.0003032)) % 360
    M = 357.52911 + T * (35999.05029 - 0.0001537 * T)
    e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
    C = (math.sin(rad(M)) * (1.914602 - T * (0.004817 + 0.000014 * T))
         + math.sin(rad(2 * M)) * (0.019993 - 0.000101 * T) + math.sin(rad(3 * M)) * 0.000289)
    true_long = L0 + C
    omega = 125.04 - 1934.136 * T
    lam = true_long - 0.00569 - 0.00478 * math.sin(rad(omega))
    eps0 = 23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
    eps = eps0 + 0.00256 * math.cos(rad(omega))
    decl = math.asin(math.sin(rad(eps)) * math.sin(rad(lam)))
    y = math.tan(rad(eps / 2)) ** 2
    eqt = 4 * deg(y * math.sin(2 * rad(L0)) - 2 * e * math.sin(rad(M))
                  + 4 * e * y * math.sin(rad(M)) * math.cos(2 * rad(L0))
                  - 0.5 * y * y * math.sin(4 * rad(L0)) - 1.25 * e * e * math.sin(2 * rad(M)))
    ha = deg(math.acos(math.cos(rad(90.833)) / (math.cos(rad(lat)) * math.cos(decl))
                       - math.tan(rad(lat)) * math.tan(decl)))
    noon = 720 - 4 * lon - eqt
    base = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    tz = ZoneInfo(tzname)
    rise = (base + timedelta(minutes=noon - 4 * ha)).astimezone(tz).replace(tzinfo=None)
    sett = (base + timedelta(minutes=noon + 4 * ha)).astimezone(tz).replace(tzinfo=None)
    return rise, sett


# ------------------------------------------------------------ NWS text parse
def parse_issue(text, tz=None):
    m = re.search(r"(\d{1,4})\s+(AM|PM)\s+(P[SD]T)\s+\w{3}\s+(\w{3})\s+(\d{1,2})\s+(\d{4})", text)
    if not m:
        return None
    hhmm = int(m.group(1))
    h, mi = (hhmm // 100, hhmm % 100) if hhmm >= 100 else (hhmm, 0)
    if h == 12:
        h = 0
    if m.group(2) == "PM":
        h += 12
    mon = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"].index(
        m.group(4).upper()) + 1
    return datetime(int(m.group(6)), mon, int(m.group(5)), h, mi)


def next_weekday(issued, wd_abbr):
    idx = WEEKDAYS.index(wd_abbr)
    d = issued.date()
    for i in range(8):
        if (d + timedelta(days=i)).weekday() == idx:
            return d + timedelta(days=i)
    return d


def period_bounds(name, issued, nws):
    n = name.upper().strip()
    ds, ns = nws["day_start_hour"], nws["night_start_hour"]
    d0 = issued.date()
    at = lambda d, h: datetime(d.year, d.month, d.day) + timedelta(hours=h)  # noqa: E731
    if n == "TODAY":
        return at(d0, ds), at(d0, ns)
    if n == "THIS MORNING":
        return issued, at(d0, nws["this_morning_end_hour"])
    if n == "THIS AFTERNOON":
        return issued, at(d0, ns)
    if n in ("TONIGHT", "THIS EVENING"):
        if issued.hour < ds:
            return at(d0 - timedelta(days=1), ns), at(d0, ds)
        return at(d0, ns), at(d0 + timedelta(days=1), ds)
    m = re.match(r"^(MON|TUE|WED|THU|FRI|SAT|SUN)(?:\s+NIGHT)?$", n)
    if not m:
        return None
    d = next_weekday(issued, m.group(1))
    if n.endswith("NIGHT"):
        return at(d, ns), at(d + timedelta(days=1), ds)
    return at(d, ds), at(d, ns)


def qualifier_window(q, ps, pe, nws):
    """Return (start, end) datetimes for a time qualifier inside period [ps, pe), or None."""
    q = q.lower()
    for phrase in sorted(nws["qualifier_hours"], key=len, reverse=True):
        if phrase in q:
            h0, h1 = nws["qualifier_hours"][phrase]
            res = []
            for h in (h0, h1):
                cand = datetime(ps.year, ps.month, ps.day) + timedelta(hours=h)
                while cand < ps:
                    cand += timedelta(days=1)
                res.append(cand)
            s, e = res
            if e <= s:
                e = min(pe, s + timedelta(hours=h1 - h0))
            return s, min(e, pe) if e > pe else e
    if re.search(r"\blate\b", q):
        return ps + (pe - ps) * nws["late_fraction"], pe
    if re.search(r"\bearly\b", q):
        return ps, ps + (pe - ps) * (1 - nws["late_fraction"])
    return None


def parse_wind(sentence, ps, pe, nws):
    """Split one wind sentence into time-resolved segments."""
    chunks = [c.strip() for c in re.split(r",\s*", sentence.strip().rstrip(".")) if c.strip()]
    segs, cur_dir, conservative = [], None, False
    for i, c in enumerate(chunks):
        m_dir = re.search(r"\b([NSEW]{1,3})\s+winds?\b", c) or re.search(r"\bbecoming\s+([NSEW]{1,3})\b", c)
        if m_dir and m_dir.group(1) in DIRS16:
            cur_dir = DIRS16[m_dir.group(1)]
        elif re.search(r"variable", c, re.I):
            cur_dir = None
        m_kt = re.search(r"(?:(\d+)\s+to\s+(\d+)|around\s+(\d+))\s*kt\b(.*)$", c)
        if m_kt:
            lo, hi = (int(m_kt.group(1)), int(m_kt.group(2))) if m_kt.group(1) else (
                int(m_kt.group(3)), int(m_kt.group(3)))
            qual = m_kt.group(4).strip()
        elif re.search(r"light and variable", c, re.I):
            lo, hi, qual = 0, nws["light_variable_hi_kt"], ""
            m_after = re.search(r"after midnight|in the \w+|late|early", c)
            qual = m_after.group(0) if m_after else ""
        else:
            continue
        start = None
        if qual:
            w = qualifier_window(qual, ps, pe, nws)
            start = w[0] if w else None
            if i == 0 or start is None:
                conservative = True
        segs.append({"start": start or ps, "lo": lo, "hi": hi, "dir": cur_dir})
    if not segs:
        return []
    starts = [s["start"] for s in segs]
    if conservative or any(b <= a for a, b in zip(starts, starts[1:])):
        for s in segs:
            s["start"], s["end"] = ps, pe
    else:
        segs[0]["start"] = ps
        for a, b in zip(segs, segs[1:]):
            a["end"] = b["start"]
        segs[-1]["end"] = pe
    return segs


def parse_seas(text):
    m = re.search(r"Seas\s+(.*?)\.\s", text + " ")
    if not m:
        return None
    nums = [int(x) for x in re.findall(r"\d+", re.sub(r"\bat\s+\d+", "", m.group(1)))]
    if not nums:
        return None
    return min(nums), max(nums)


def parse_comps(text):
    out = []
    m = re.search(r"Wave Detail:(.*?)(?:\.\s+[A-Z][a-z]|$)", text)
    seg = m.group(1) if m else ""
    for d, ft, per in re.findall(r"\b([NSEW]{1,3})\s+(\d+)\s*ft\s+at\s+(\d+)\s*seconds?", seg):
        out.append((d, int(ft), int(per)))
    return out


def parse_fog(text, ps, pe, nws):
    out = []
    for sent in re.split(r"(?<=\.)\s+", text):
        if re.search(r"dense fog", sent, re.I):
            patchy = bool(re.search(r"patchy", sent, re.I))
            if patchy and not nws["fog_patchy_counts"]:
                continue
            w = qualifier_window(sent, ps, pe, nws) or (ps, pe)
            out.append({"start": w[0], "end": w[1], "text": sent.strip().rstrip(".")})
    return out


def build_periods(plist, issued, nws):
    """plist: [(name, text)] -> period dicts."""
    out = []
    for name, text in plist:
        text = re.sub(r"\s+", " ", text).strip()
        b = period_bounds(name, issued, nws)
        if not b:
            continue
        ps, pe = b
        first = re.split(r"\.\s+(?=[A-Z])", text + " ")[0]
        out.append({"name": name.upper(), "start": ps, "end": pe, "text": text,
                    "segs": parse_wind(first, ps, pe, nws), "seas": parse_seas(text),
                    "comps": parse_comps(text), "fog": parse_fog(text, ps, pe, nws)})
    return out


PERIOD_RE = re.compile(r"^(TODAY|THIS MORNING|THIS AFTERNOON|THIS EVENING|TONIGHT|"
                       r"(?:MON|TUE|WED|THU|FRI|SAT|SUN)(?: NIGHT)?)$")


def parse_nws_text(raw, wanted_zones, nws):
    """Parse the NDBC copy of FZUS56 KMTR. Returns (zones dict, bar dict, product issued)."""
    body = re.sub(r"<[^>]+>", "", raw)
    body = body.replace("&nbsp;", " ").replace("&amp;", "&")
    start = re.search(r"^FZUS56 KMTR", body, re.M)
    body = body[start.start():] if start else body
    lines = [ln.rstrip() for ln in body.splitlines()]
    blocks, cur = {}, None
    for ln in lines:
        m = re.match(r"^(PZZ\d{3})-\d{6}", ln)
        if m:
            cur = m.group(1)
            blocks[cur] = []
            continue
        if cur is not None:
            blocks[cur].append(ln)
    zones, bar = {}, None
    for z in wanted_zones:
        if z not in blocks:
            continue
        ls = blocks[z]
        # time line
        issued = None
        for ln in ls:
            issued = parse_issue(ln)
            if issued:
                break
        head, periods, name, buf, in_bar, bar_lines = [], [], None, [], False, []
        for ln in ls:
            s = ln.strip()
            if s.startswith("..SAN FRANCISCO BAR"):
                in_bar = True
                if name:
                    periods.append((name, " ".join(buf)))
                    name = None
                continue
            if in_bar:
                if s.startswith("&") or "NDBC on" in s or "Observations" in s:
                    in_bar = False
                else:
                    bar_lines.append(s)
                continue
            if PERIOD_RE.match(s):
                if name:
                    periods.append((name, " ".join(buf)))
                name, buf = s, []
            elif name:
                if s.startswith("&") or "NDBC on" in s or "Observations" in s:
                    periods.append((name, " ".join(buf)))
                    name = None
                    continue
                buf.append(s)
            else:
                head.append(s)
        if name:
            periods.append((name, " ".join(buf)))
        headtxt = " ".join(h for h in head if h and not parse_issue(h))
        heads = re.findall(r"((?:SMALL CRAFT ADVISORY|GALE WARNING|STORM WARNING|HAZARDOUS SEAS|DENSE FOG ADVISORY)"
                           r".*?)(?=(?:SMALL CRAFT ADVISORY|GALE WARNING|STORM WARNING|HAZARDOUS SEAS|"
                           r"DENSE FOG ADVISORY)|$)", headtxt)
        zones[z] = {"issued": issued, "headlines": [h.strip() for h in heads],
                    "periods": build_periods(periods, issued, nws) if issued else []}
        if bar_lines and issued and bar is None:
            bar = parse_bar(" ".join(bar_lines), issued)
    prod = None
    for z in zones.values():
        if z["issued"]:
            prod = z["issued"]
            break
    return zones, bar, prod


def parse_bar(text, issued):
    text = re.sub(r"\s+", " ", text)
    bar = {"text": text, "seas_hi": None, "period": None, "ebbs": [], "dates": {issued.date()}}
    m = re.search(r"seas of (\d+) to (\d+) ft(?: at (\d+) seconds)?", text, re.I)
    if m:
        bar["seas_hi"] = int(m.group(2))
        bar["period"] = int(m.group(3)) if m.group(3) else None
    for kt, hh, mm, ap, day in re.findall(
            r"(\d+(?:\.\d+)?) kt at (\d{1,2}):(\d{2}) ([AP]M) (\w+day)", text, re.I):
        h = int(hh) % 12 + (12 if ap.upper() == "PM" else 0)
        wd = WEEKDAYS_LONG.index(day.upper())
        d = issued.date()
        for i in range(8):
            if (d + timedelta(days=i)).weekday() == wd:
                d = d + timedelta(days=i)
                break
        bar["ebbs"].append((datetime(d.year, d.month, d.day, h, int(mm)), float(kt)))
        bar["dates"].add(d)
    return bar


def headline_windows(headlines, issued):
    """Fallback only: rough SCA/gale windows from headline text when the alerts API fails."""
    out = []
    for h in headlines:
        ev = re.match(r"(SMALL CRAFT ADVISORY|GALE WARNING|STORM WARNING|HAZARDOUS SEAS)[A-Z ]*?(?= IN EFFECT|$)", h)
        event = (ev.group(1) if ev else "advisory").lower()
        s, e = issued, issued + timedelta(days=1)
        m = re.search(r"FROM (\d{1,2}) ([AP]M) P[SD]T (\w+DAY)", h)
        if m:
            wd = WEEKDAYS_LONG.index(m.group(3))
            d = next(issued.date() + timedelta(days=i) for i in range(8)
                     if (issued.date() + timedelta(days=i)).weekday() == wd)
            s = datetime(d.year, d.month, d.day, int(m.group(1)) % 12 + (12 if m.group(2) == "PM" else 0))
        m = re.search(r"THROUGH (LATE )?(\w+DAY)(?: (MORNING|AFTERNOON|EVENING|NIGHT))?", h)
        if m:
            wd = WEEKDAYS_LONG.index(m.group(2))
            d = next(issued.date() + timedelta(days=i) for i in range(8)
                     if (issued.date() + timedelta(days=i)).weekday() == wd)
            part = (m.group(3) or "NIGHT")
            hr = {"MORNING": 12, "AFTERNOON": 18, "EVENING": 24, "NIGHT": 27}[part]
            e = datetime(d.year, d.month, d.day) + timedelta(hours=hr)
        m = re.search(r"UNTIL (\d{1,2}) ([AP]M) P[SD]T", h)
        if m:
            hr = int(m.group(1)) % 12 + (12 if m.group(2) == "PM" else 0)
            e = datetime(issued.year, issued.month, issued.day, hr)
            if e < issued:
                e += timedelta(days=1)
        out.append({"event": event, "start": s, "end": e, "source": "headline text (fallback)"})
    return out


# ------------------------------------------------------------ data fetching
def fetch_all(cfg, now, days):
    tz = ZoneInfo(cfg["tz"])
    D = {"nws": {}, "bar": None, "alerts": {}, "cur": {}, "tides": {}, "om_wind": {}, "om_marine": None,
         "buoys": {}, "sources": [], "errors": []}
    nw = cfg["nws"]
    zones = sorted({z["nws_zone"] for z in cfg["zones"]})
    stale_nws = timedelta(hours=cfg["stale_hours"]["nws"])

    def src(name, issued, stale, url, ok=True, note=None):
        D["sources"].append({"name": name, "issued": issued.isoformat(timespec="minutes") if issued else None,
                             "stale": bool(stale), "url": url, "ok": ok, **({"note": note} if note else {})})

    # NWS text feed (primary)
    text_zones, bar, prod = {}, None, None
    try:
        raw = http_get(f"{nw['text_url']}?cb={int(time.time())}", cfg)
        text_zones, bar, prod = parse_nws_text(raw, zones, nw)
    except Exception as e:  # noqa: BLE001
        D["errors"].append(f"NWS text feed failed: {e}")
    for z in zones:
        zi = text_zones.get(z)
        if zi and zi["periods"]:
            stale = now - zi["issued"] > stale_nws
            D["nws"][z] = {**zi, "stale": stale, "ok": True, "via": "FZUS56 text"}
            src(f"NWS {z}", zi["issued"], stale, nw["text_url"])
            continue
        # fallback: api.weather.gov zone forecast
        try:
            js = json.loads(http_get(nw["api_forecast_url"].format(zone=z), cfg))
            upd = datetime.fromisoformat(js["properties"]["updated"])
            issued = to_local_naive(upd, tz)
            periods = build_periods([(p["name"].upper(), p["detailedForecast"])
                                     for p in js["properties"]["periods"]], issued, nw)
            stale = now - issued > stale_nws
            D["nws"][z] = {"issued": issued, "headlines": [], "periods": periods, "stale": stale,
                           "ok": True, "via": "api.weather.gov"}
            src(f"NWS {z} (api fallback)", issued, stale, nw["api_forecast_url"].format(zone=z))
        except Exception as e:  # noqa: BLE001
            D["errors"].append(f"NWS {z} unavailable: {e}")
            src(f"NWS {z}", None, True, nw["text_url"], ok=False)
    D["bar"] = bar
    if bar:
        src("NWS SF Bar forecast", prod, prod is not None and now - prod > stale_nws, nw["text_url"])
    else:
        src("NWS SF Bar forecast", None, True, nw["text_url"], ok=False)

    # alerts (SF Bar has no zone id of its own; its alerts ride on PZZ545)
    az = sorted({a for z in cfg["zones"] for a in z["alert_zones"]})
    for z in az:
        url = nw["alerts_url"].format(zone=z)
        try:
            js = json.loads(http_get(url, cfg))
            lst = []
            for f in js.get("features", []):
                p = f["properties"]
                s = p.get("onset") or p.get("effective")
                e = p.get("ends") or p.get("expires")
                lst.append({"event": p["event"], "start": to_local_naive(datetime.fromisoformat(s), tz),
                            "end": to_local_naive(datetime.fromisoformat(e), tz), "source": f"alert {z}"})
            D["alerts"][z] = lst
            src(f"NWS alerts {z}", now, False, url)
        except Exception as e:  # noqa: BLE001
            D["alerts"][z] = None
            D["errors"].append(f"alerts {z}: {e}")
            src(f"NWS alerts {z}", None, True, url, ok=False)

    # buoys
    bu = cfg["buoys"]
    for bid in bu["ids"]:
        url = bu["url"].format(id=bid)
        try:
            rows = parse_ndbc(http_get(url, cfg))
            newest = rows[0]["t"].astimezone(tz).replace(tzinfo=None)
            stale = now - newest > timedelta(hours=cfg["stale_hours"]["buoy"])
            D["buoys"][bid] = {"rows": rows, "newest": newest, "stale": stale}
            src(f"NDBC {bid}", newest, stale, url)
        except Exception as e:  # noqa: BLE001
            D["errors"].append(f"buoy {bid}: {e}")
            src(f"NDBC {bid}", None, True, url, ok=False)
    for bid in bu["spec_ids"]:
        url = bu["spec_url"].format(id=bid)
        try:
            rows = parse_ndbc(http_get(url, cfg))
            D["buoys"].setdefault(bid, {})["spec"] = rows[0]
            newest = rows[0]["t"].astimezone(tz).replace(tzinfo=None)
            src(f"NDBC {bid} spec", newest, now - newest > timedelta(hours=cfg["stale_hours"]["buoy"]), url)
        except Exception as e:  # noqa: BLE001
            D["errors"].append(f"buoy spec {bid}: {e}")

    # CO-OPS currents and tides: one request per station covering day-1 .. last day+1
    d0 = (now.date() - timedelta(days=1)).strftime("%Y%m%d")
    d1 = (now.date() + timedelta(days=days + 2)).strftime("%Y%m%d")
    co = cfg["coops"]
    common = {"begin_date": d0, "end_date": d1, "time_zone": "lst_ldt", "format": "json", "units": "english"}
    for st in co["currents"]:
        url = co["data_url"] + "?" + urllib.parse.urlencode(
            {**common, "product": "currents_predictions", "station": st, "interval": "MAX_SLACK"})
        try:
            js = json.loads(http_get(url, cfg))
            ev = [(datetime.strptime(c["Time"], "%Y-%m-%d %H:%M"), float(c["Velocity_Major"]), c["Type"])
                  for c in js["current_predictions"]["cp"]]
            ev.sort()
            if not ev:
                raise ValueError("no events")
            D["cur"][st] = ev
            src(f"CO-OPS currents {st} {co['currents'][st]}", now, False, url)
        except Exception as e:  # noqa: BLE001
            D["cur"][st] = None
            D["errors"].append(f"currents {st}: {e}")
            src(f"CO-OPS currents {st}", None, True, url, ok=False)
    for st in co["tides"]:
        url = co["data_url"] + "?" + urllib.parse.urlencode(
            {**common, "product": "predictions", "station": st, "interval": "hilo", "datum": "MLLW"})
        try:
            js = json.loads(http_get(url, cfg))
            ev = [(datetime.strptime(p["t"], "%Y-%m-%d %H:%M"), float(p["v"]), p["type"])
                  for p in js["predictions"]]
            if not ev:
                raise ValueError("no events")
            D["tides"][st] = ev
            src(f"CO-OPS tides {st} {co['tides'][st]}", now, False, url)
        except Exception as e:  # noqa: BLE001
            D["tides"][st] = None
            D["errors"].append(f"tides {st}: {e}")
            src(f"CO-OPS tides {st}", None, True, url, ok=False)

    # Open-Meteo
    om = cfg["open_meteo"]
    for z in cfg["zones"]:
        lat, lon = z["wind_point"]
        q = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
            "wind_speed_unit": "kn", "forecast_days": 8, "timezone": cfg["tz"], "models": om["wind_models"]})
        url = f"{om['wind_url']}?{q}"
        try:
            D["om_wind"][z["id"]] = json.loads(http_get(url, cfg))["hourly"]
            src(f"Open-Meteo wind {z['id']}", now, False, url)
        except Exception as e:  # noqa: BLE001
            D["om_wind"][z["id"]] = None
            D["errors"].append(f"open-meteo wind {z['id']}: {e}")
            src(f"Open-Meteo wind {z['id']}", None, True, url, ok=False)
    D["om_marine_pts"] = {}
    pts = [tuple(om["marine_point"])] + [tuple(z["marine_point"]) for z in cfg["zones"] if z.get("marine_point")]
    for lat, lon in dict.fromkeys(pts):
        q = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon,
            "hourly": "wave_height,wind_wave_height,swell_wave_height,swell_wave_period",
            "forecast_days": 8, "timezone": cfg["tz"], "models": om["wave_models"]})
        url = f"{om['marine_url']}?{q}"
        try:
            D["om_marine_pts"][(lat, lon)] = json.loads(http_get(url, cfg))["hourly"]
            src(f"Open-Meteo marine {lat}, {lon}", now, False, url)
        except Exception as e:  # noqa: BLE001
            D["om_marine_pts"][(lat, lon)] = None
            D["errors"].append(f"open-meteo marine {lat}, {lon}: {e}")
            src(f"Open-Meteo marine {lat}, {lon}", None, True, url, ok=False)
    D["om_marine"] = D["om_marine_pts"].get(tuple(om["marine_point"]))
    return D


def marine_for(z, cfg, D):
    """Open-Meteo wave series for zone z (its own marine_point, else the global one)."""
    pt = tuple(z.get("marine_point") or cfg["open_meteo"]["marine_point"])
    return (D.get("om_marine_pts") or {}).get(pt, D.get("om_marine"))


def parse_ndbc(txt):
    lines = [ln for ln in txt.splitlines() if ln.strip()]
    hdr = lines[0].lstrip("#").split()
    rows = []
    for ln in lines[2:]:
        p = ln.split()
        if len(p) < len(hdr):
            continue
        r = dict(zip(hdr, p))
        t = datetime(int(r["YY"]), int(r["MM"]), int(r["DD"]), int(r["hh"]), int(r["mm"]), tzinfo=timezone.utc)
        row = {"t": t}
        for k, v in r.items():
            if k in ("YY", "MM", "DD", "hh", "mm"):
                continue
            try:
                row[k] = float(v)
            except ValueError:
                row[k] = None
        rows.append(row)
    if not rows:
        raise ValueError("no rows")
    return rows


# ------------------------------------------------------------- model series
def om_series(hourly, field):
    """Return {model: {iso_hour: value}} for a field, from suffixed Open-Meteo keys."""
    out = {}
    if not hourly:
        return out
    times = hourly["time"]
    for k, vals in hourly.items():
        if k.startswith(field + "_") and k != "time":
            model = k[len(field) + 1:]
            d = {t: v for t, v in zip(times, vals) if v is not None}
            if d and any(v != 0 for v in d.values()):  # all-zero series = land-masked grid cell
                out[model] = d
    return out


def model_wind_at(hourly, dt):
    """Max wind speed across models at hour dt; direction from the faster model."""
    if not hourly:
        return None
    key = dt.strftime("%Y-%m-%dT%H:00")
    spd, dr, gst = om_series(hourly, "wind_speed_10m"), om_series(hourly, "wind_direction_10m"), \
        om_series(hourly, "wind_gusts_10m")
    best = None
    for model, d in spd.items():
        if key in d and (best is None or d[key] > best["spd"]):
            best = {"spd": d[key], "dir": dr.get(model, {}).get(key), "gust": gst.get(model, {}).get(key),
                    "model": model}
    if best is None:
        return None
    best["n_models"] = sum(1 for d in spd.values() if key in d)
    return best


def model_waves_at(hourly, dt, conv):
    if not hourly:
        return None
    key = dt.strftime("%Y-%m-%dT%H:00")
    out = {"hs": None, "ww": None, "sw": None, "swp": None}
    sw_by = {}
    for fld, tag in (("wave_height", "hs"), ("wind_wave_height", "ww"), ("swell_wave_height", "sw")):
        for model, d in om_series(hourly, fld).items():
            if key in d:
                v = d[key] * conv["m_to_ft"]
                if out[tag] is None or v > out[tag]:
                    out[tag] = v
                if tag == "sw":
                    sw_by[model] = v
    pers = om_series(hourly, "swell_wave_period")
    for model, v in sw_by.items():
        if out["sw"] is not None and v >= out["sw"] - 1e-9 and key in pers.get(model, {}):
            out["swp"] = pers[model][key]
    return out if any(v is not None for v in out.values()) else None


# ------------------------------------------------------------ current maths
def current_at(events, t):
    """Signed velocity (flood +, ebb -) at time t, cosine interpolation between events."""
    if not events:
        return None
    if t <= events[0][0] or t >= events[-1][0]:
        return None
    for a, b in zip(events, events[1:]):
        if a[0] <= t <= b[0]:
            f = (t - a[0]) / (b[0] - a[0])
            return a[1] + (b[1] - a[1]) * (1 - math.cos(math.pi * f)) / 2
    return None


def max_ebbs(events, t0, t1, thr, window_h):
    """Max-ebb events (|kt| >= thr) within window_h of [t0, t1]."""
    out = []
    w = timedelta(hours=window_h)
    for t, v, typ in events or []:
        if typ == "ebb" and -v >= thr and t - w <= t1 and t + w >= t0:
            out.append((t, -v))
    return out


def phases(events, t0, t1):
    """Flood/ebb phases (slack to slack) that overlap [t0, t1] -> list of dicts."""
    out, i = [], 0
    ev = events
    slacks = [k for k, e in enumerate(ev) if e[2] == "slack"]
    for a, b in zip(slacks, slacks[1:]):
        mids = ev[a + 1:b]
        if not mids:
            continue
        peak = max(mids, key=lambda e: abs(e[1]))
        s, e = ev[a][0], ev[b][0]
        if e >= t0 and s <= t1:
            out.append({"type": peak[2], "start": s, "end": e, "kt": abs(peak[1]), "tmax": peak[0]})
        i += 1
    return out


def phase_str(ph):
    return " · ".join(f"{p['type']} {hm(p['start'])}{DASH}{hm(p['end'])} "
                           f"(max {fnum(p['kt'])} kt {hm(p['tmax'])})" for p in ph)


def tide_at(events, t):
    """Height at t from hi/lo predictions (cosine interpolation)."""
    if not events:
        return None
    for a, b in zip(events, events[1:]):
        if a[0] <= t <= b[0]:
            f = (t - a[0]) / (b[0] - a[0])
            return a[1] + (b[1] - a[1]) * (1 - math.cos(math.pi * f)) / 2
    return None


# ---------------------------------------------------------------- the grader
def nws_hour(periods, dt):
    """Governing NWS wind seg and period at dt (hour start + 30 min)."""
    t = dt + timedelta(minutes=30)
    best, per = None, None
    for p in periods:
        if p["start"] <= t < p["end"]:
            per = p
            for s in p["segs"]:
                if s["start"] <= t < s["end"] and (best is None or s["hi"] > best["hi"]):
                    best = s
            break
    return best, per


def build_hours(z, cfg, D, w0, w1):
    """Hour records for the window [w0, w1] for zone z."""
    nw = cfg["nws"]
    conv = cfg["unit_conv"]
    zi = D["nws"].get(z["nws_zone"])
    hours = []
    h = w0.replace(minute=0, second=0, microsecond=0)
    while h < w1:
        rec = {"dt": h, "nws_hi": None, "nws_lo": None, "nws_dir": None, "nws_src": None,
               "model_hi": None, "model_dir": None, "model_gust": None, "nws_missing": False,
               "seas_nws": None, "seas_model": None, "swell_ft": None, "swell_per": None,
               "short_ft": None, "short_per": None, "windwave_ft": None, "swell_src": None}
        if zi is None or zi["stale"]:
            rec["nws_missing"] = True
        else:
            seg, per = nws_hour(zi["periods"], h)
            if seg is None:
                rec["nws_missing"] = True
            else:
                rec.update(nws_lo=seg["lo"], nws_hi=seg["hi"] * nw["wind_scale"], nws_dir=seg["dir"],
                           nws_src=f"NWS {z['nws_zone']} {per['name']}")
                if z["has_seas"]:
                    if per["seas"]:
                        rec["seas_nws"] = per["seas"][1]
                    best = None
                    shorts = []
                    for d_, ft, pr in per["comps"]:
                        if pr < z["bands"]["short_swell_period_s"]:
                            shorts.append((ft, pr))
                        elif best is None or ft > best[0]:
                            best = (ft, pr)
                    if best:
                        rec["swell_ft"], rec["swell_per"] = best
                        rec["swell_src"] = f"NWS {z['nws_zone']} {per['name']}"
                    if shorts:
                        rec["short_ft"], rec["short_per"] = max(shorts)
        mw = model_wind_at(D["om_wind"].get(z["id"]), h)
        if mw:
            rec.update(model_hi=mw["spd"], model_dir=mw["dir"], model_gust=mw["gust"])
        if z["has_seas"]:
            mv = model_waves_at(marine_for(z, cfg, D), h, conv)
            if mv:
                # model waves to 0.1 ft before grading, so 6.04 ft reads and grades as 6 ft
                r1_ = lambda v: round(v, 1) if v is not None else None
                rec["seas_model"] = r1_(mv["hs"])
                rec["windwave_ft"] = r1_(mv["ww"])
                mv["sw"] = r1_(mv["sw"])
                cap = z.get("model_seas_margin_ft")
                if cap is not None and rec["seas_nws"] is not None:
                    # the model cell sits at the bay mouth and reads open-ocean swell: NWS bay seas govern,
                    # model may exceed them by at most this margin
                    lim = rec["seas_nws"] + cap
                    for k_ in ("seas_model",):
                        if rec[k_] is not None and rec[k_] > lim:
                            rec[k_], rec["_seas_capped"] = lim, True
                    if mv["sw"] is not None and mv["sw"] > lim:
                        mv["sw"], rec["_seas_capped"] = lim, True
                if mv["sw"] is not None and (rec["swell_ft"] is None or mv["sw"] > rec["swell_ft"]):
                    rec["swell_ft"], rec["swell_per"], rec["swell_src"] = mv["sw"], mv["swp"], "Open-Meteo"
        hours.append(rec)
        h += timedelta(hours=1)
    return hours


def hour_wind(rec, cfg):
    """Governing wind for an hour: higher of NWS upper and model max (model capped at NWS + margin). Returns dict."""
    cands = []
    if rec["nws_hi"] is not None:
        cands.append((rec["nws_hi"], rec["nws_dir"], rec["nws_src"], "nws"))
    if rec["model_hi"] is not None:
        mk = rec["model_hi"]
        # NWS governs when it exists: the point model reads high over the Bay, so it may only
        # exceed the NWS upper value by nws.model_margin_kt (it still shapes timing inside the day).
        if rec["nws_hi"] is not None:
            mk = min(mk, rec["nws_hi"] + cfg["nws"].get("model_margin_kt", 3))
        cands.append((mk, rec["model_dir"], "model" if mk == rec["model_hi"] else f"model, capped at NWS+{cfg['nws'].get('model_margin_kt', 3)}", "model"))
    if not cands:
        return None
    gov = max(cands, key=lambda c: (c[0], c[3] == "nws"))
    west = 0.0
    for kt, dr, _, _ in cands:
        if is_westerly(dr, cfg):
            west = max(west, kt)
    return {"kt": gov[0], "dir": gov[1], "src": gov[2], "kind": gov[3], "west_kt": west}


SECTORS8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def chop_est(kt, fetch_km, depth_m=None):
    """Fetch-limited wind-wave estimate (SMB / SPM 1977). Returns (Hs ft, period s).
    Deep water: gH/U^2 = 0.283 tanh(0.00565 (gF/U^2)^0.5); with depth the shallow-water form."""
    if kt is None or kt <= 0 or not fetch_km:
        return 0.0, 0.0
    g, U, F = 9.81, kt * 0.5144, fetch_km * 1000.0
    u2g = U * U / g
    fx = g * F / (U * U)
    if depth_m:
        dx = g * depth_m / (U * U)
        a = math.tanh(0.530 * dx ** 0.75)
        bp = math.tanh(0.833 * dx ** 0.375)
    else:
        a = bp = 1.0
    H = 0.283 * u2g * a * math.tanh(0.00565 * fx ** 0.5 / a)
    T = 7.54 * U / g * bp * math.tanh(0.0379 * fx ** (1 / 3) / bp)
    return round(H * 3.28084, 1), T


def chop_for(z, hw):
    """Chop estimate for one hour's governing wind in zone z: dict(ft, s, sector, fetch)."""
    ch = z["chop"]
    fk = ch["fetch_km"]
    if hw["dir"] is None:
        sec = max(fk, key=fk.get)
    else:
        sec = SECTORS8[int((hw["dir"] % 360) / 45 + 0.5) % 8]
    ft, per = chop_est(hw["kt"], fk[sec], ch.get("depth_m"))
    return {"ft": ft, "s": per, "sector": sec, "fetch": fk[sec]}


def overlaps(a0, a1, b0, b1):
    return a0 < b1 and b0 < a1


def grade_cell(z, cfg, w0, w1, hours, ctx):
    """Grade one zone x window. Pure function of its inputs (see selftest)."""
    rules = set(z["rules"])
    b = z["bands"]
    F = []  # findings: dict(rank, text, hour)

    def add(rank, text, hour=None, kind=""):
        F.append({"rank": rank, "text": text, "hour": hour, "kind": kind})

    missing = list(ctx.get("missing", {}).get(z["id"], []))
    flags = []
    cur = ctx.get("cur", {})
    stations = z.get("current_stations", [])

    # window-level: alerts, fog
    for al in ctx.get("alerts", {}).get(z["id"], []) or []:
        ev = al["event"].lower()
        if any(k in ev for k in cfg["nws"]["nogo_alert_events"]) and overlaps(al["start"], al["end"], w0, w1):
            # sheltered zones (alert_rank 1) treat a coastal-waters advisory as CAUTION; wind still grades on its own
            add(z.get("alert_rank", 2), f"{al['event']} {al['start'].strftime('%a %H:%M')}{DASH}{al['end'].strftime('%a %H:%M')} ({al['source']})"
                + (" — coastal advisory; inside the bay the wind decides" if z.get("alert_rank", 2) < 2 else ""), kind="alert")
        if any(k in ev for k in cfg["nws"]["fog_alert_events"]) and overlaps(al["start"], al["end"], w0, w1):
            add(2 if z["fog"] == "nogo" else 1, f"{al['event']} ({al['source']})", kind="fog")
    for fg in ctx.get("fog", {}).get(z["id"], []) or []:
        if overlaps(fg["start"], fg["end"], w0, w1):
            add(2 if z["fog"] == "nogo" else 1, f"dense fog in forecast: {fg['text']} ({fg['src']})", kind="fog")

    # hour-level
    per_hour = {}
    winds = []
    for rec in hours:
        hw = hour_wind(rec, cfg)
        rec["_w"] = hw
        if hw is None:
            continue
        winds.append(hw["kt"])
        t = rec["dt"]
        mid = t + timedelta(minutes=30)
        hf = []
        wdir = deg_to_compass(hw["dir"]) if hw["dir"] is not None else "var"
        wtxt = f"{wdir} {fnum(hw['kt'])} kt ({hw['src']})"
        if hw["kt"] > b["wind_caution_max"]:
            hf.append((2, f"wind {wtxt} above {fnum(b['wind_caution_max'])} kt", "wind"))
        elif hw["kt"] > b["wind_go_max"]:
            hf.append((1, f"wind {wtxt} above {fnum(b['wind_go_max'])} kt", "wind"))
        if "chop" in rules:
            ce = chop_for(z, hw)
            rec["_chop"] = ce
            cb = z["chop"]
            ctxt = (f"chop est. {fnum(ce['ft'])} ft @ {fnum(ce['s'], 0)} s ({wdir} {fnum(hw['kt'])} kt over "
                    f"{fnum(ce['fetch'])} km fetch)")
            if ce["ft"] > cb["caution_max_ft"]:
                hf.append((2, f"{ctxt} above {fnum(cb['caution_max_ft'])} ft", "chop"))
            elif ce["ft"] > cb["go_max_ft"]:
                hf.append((1, f"{ctxt} above {fnum(cb['go_max_ft'])} ft", "chop"))
        if "ebb_overlap" in rules and hw["west_kt"] > 0:
            eo = z["ebb_overlap"]
            for st in stations:
                for et, ekt in max_ebbs(cur.get(st), mid, mid, eo["ebb_kt"], eo["window_h"]):
                    txt = (f"westerly {fnum(hw['west_kt'])} kt vs max ebb {fnum(ekt)} kt at {hm(et)} "
                           f"({st})")
                    if hw["west_kt"] >= eo["westerly_kt"]:
                        r = 1
                        if "nogo_westerly_kt" in eo and hw["west_kt"] >= eo["nogo_westerly_kt"] \
                                and ekt >= eo["nogo_ebb_kt"]:
                            r = 2
                        hf.append((r, txt, "overlap"))
        if "seas" in rules:
            seas = max([x for x in (rec["seas_nws"], rec["seas_model"]) if x is not None], default=None)
            if seas is not None:
                src = "NWS" if rec["seas_nws"] is not None and seas == rec["seas_nws"] else \
                    (f"model, capped at NWS+{fnum(z['model_seas_margin_ft'])}" if rec.get("_seas_capped") else "model")
                if seas > b["seas_caution_max"]:
                    hf.append((2, f"seas {fnum(seas)} ft ({src}) above {fnum(b['seas_caution_max'])} ft", "seas"))
                elif seas > b["seas_go_max"]:
                    hf.append((1, f"seas {fnum(seas)} ft ({src}) above {fnum(b['seas_go_max'])} ft", "seas"))
            ww = rec["windwave_ft"]
            if ww is not None:
                if ww > b["windwave_caution_max"]:
                    hf.append((2, f"wind waves {fnum(ww)} ft (model) above {fnum(b['windwave_caution_max'])} ft", "ww"))
                elif ww > b["windwave_go_max"]:
                    hf.append((1, f"wind waves {fnum(ww)} ft (model) above {fnum(b['windwave_go_max'])} ft", "ww"))
            sw = rec["swell_ft"]
            if sw is not None:
                per = f" @ {fnum(rec['swell_per'], 0)} s" if rec["swell_per"] else ""
                if sw > b["swell_caution_max"]:
                    hf.append((2, f"swell {fnum(sw)} ft{per} ({rec['swell_src']}) above "
                                  f"{fnum(b['swell_caution_max'])} ft", "swell"))
                elif sw > b["swell_go_max"]:
                    hf.append((1, f"swell {fnum(sw)} ft{per} ({rec['swell_src']}) above "
                                  f"{fnum(b['swell_go_max'])} ft", "swell"))
            if rec["short_ft"] is not None and rec["short_ft"] >= b["short_swell_ft"]:
                hf.append((2, f"short-period swell {fnum(rec['short_ft'])} ft @ {fnum(rec['short_per'], 0)} s "
                              f"(< {fnum(b['short_swell_period_s'], 0)} s)", "short"))
        per_hour[t] = hf
        for rk, tx, kd in hf:
            add(rk, tx, t, kd)

    # window-level rules
    follow = None
    if "following_sea" in rules:
        fs = z["following_sea"]
        for rec in hours:
            hw = rec.get("_w")
            if not hw:
                continue
            mid = rec["dt"] + timedelta(minutes=30)
            for st in stations:
                v = current_at(cur.get(st), mid)
                if v is not None and -v >= fs["min_ebb_kt"] and hw["west_kt"] >= fs["westerly_kt"]:
                    if follow is None or hw["west_kt"] > follow[1]:
                        follow = (rec["dt"], hw["west_kt"], -v, st)
    bar = ctx.get("bar")
    bar_seas_applies = bool(bar and bar.get("seas_hi") is not None and w0.date() in bar["dates"])
    if "bar_seas" in rules and bar_seas_applies:
        if bar["seas_hi"] > b["bar_seas_go_max"]:
            add(1, f"SF Bar seas {fnum(bar['seas_hi'])} ft above {fnum(b['bar_seas_go_max'])} ft (NWS bar fcst)",
                kind="bar")
    if "bar_seas_ebb" in rules:
        be = z["bar_seas_ebb"]
        bsrc = None
        if bar_seas_applies:
            bft, bsrc = bar["seas_hi"], "SF Bar"
        elif ctx.get("bar_alt"):
            bft, bsrc = ctx["bar_alt"]
        if bsrc and bft >= be["bar_seas_caution_ft"]:
            for rec in hours:
                mid = rec["dt"] + timedelta(minutes=30)
                v = current_at(cur.get(cfg["coops"]["gate_current"]), mid)
                if v is not None and -v >= be["min_ebb_kt"]:
                    add(1, f"{bsrc} seas {fnum(bft)} ft during ebb {fnum(-v)} kt "
                           f"{hm(rec['dt'])} (Cavallo/Lime Pt)", rec["dt"], "bar_ebb")
                    break
    gate_ebbs = []
    if "return_gate" in rules:
        rg = z["return_gate"]
        evs = list(cur.get(stations[0]) or []) if stations else []
        gate_ebbs = [(t, kt, stations[0]) for t, kt in max_ebbs(evs, w0, w1, rg["ebb_caution_min_kt"], rg["window_h"])]
        if bar:
            w = timedelta(hours=rg["window_h"])
            for t, kt in bar["ebbs"]:
                if kt >= rg["ebb_caution_min_kt"] and t - w <= w1 and t + w >= w0:
                    gate_ebbs.append((t, kt, "SF Bar fcst"))
        if gate_ebbs:
            t, kt, st = max(gate_ebbs, key=lambda e: e[1])
            sw_max = max([r["swell_ft"] for r in hours if r["swell_ft"] is not None], default=None)
            per_max = max([r["swell_per"] for r in hours if r["swell_per"] is not None], default=None)
            sw_txt = (f"swell {fnum(sw_max)} ft" if sw_max is not None else "swell n/a") + \
                (f" @ {fnum(per_max, 0)} s" if per_max else "")
            if kt >= rg["ebb_go_max_kt"]:
                if (sw_max is not None and sw_max >= rg["nogo_swell_ft"]) or \
                        (per_max is not None and per_max >= rg["nogo_swell_period_s"]):
                    add(2, f"return near max ebb {fnum(kt)} kt at {hm(t)} ({st}) with {sw_txt} "
                           f"(ebb + big/long swell)", kind="return")
                else:
                    add(1, f"return within {fnum(rg['window_h'])} h of max ebb {fnum(kt)} kt at {hm(t)} ({st}), "
                           f"{sw_txt}", kind="return")
            else:
                add(1, f"return on ebb {fnum(kt)} kt at {hm(t)} ({st}), below {fnum(rg['ebb_go_max_kt'])} kt line",
                    kind="return")

    # inputs missing from the hours themselves
    if any(r["nws_missing"] for r in hours):
        nz = z["nws_zone"]
        zi = ctx.get("nws_state", {}).get(nz)
        missing.append(zi or f"NWS {nz} forecast period")
    if all(r.get("_w") is None for r in hours) and hours:
        missing.append("no wind data")
    for st in stations:
        if cur.get(st) is None and {"ebb_overlap", "return_gate", "following_sea"} & rules:
            missing.append(f"currents {st}")
    missing = sorted(set(missing))

    base = max([f["rank"] for f in F], default=0)
    top = None
    if F:
        top = max(F, key=lambda f: (f["rank"], f["kind"] in ("alert", "fog")))
    rank = base
    limit = None
    if top and top["rank"] >= 1:
        limit = top["text"]
    notes_down = None
    if follow and rank < 2:
        steps = cfg["global"]["following_sea_downgrade_steps"]
        newrank = min(2, rank + steps)
        notes_down = (f"following sea: ebb {fnum(follow[2])} kt ({follow[3]}) with westerly "
                      f"{fnum(follow[1])} kt at {hm(follow[0])}")
        flags.append(f"Following-sea downgrade {NAME[rank]} to {NAME[newrank]}: {notes_down}")
        limit = f"{notes_down}; one step down from {NAME[rank]}" + (f" ({limit})" if limit else "")
        rank = newrank
    elif follow:
        flags.append(f"Following sea also present: {notes_it(follow)}")
    if "kit_cap" in rules and not ctx.get("kit_ready"):
        for item in ctx.get("kit_missing", []):
            pass
        flags.append("Outside kit not ready, missing: " + "; ".join(ctx.get("kit_missing", [])))
        if rank == 0:
            rank = 1
            limit = f"capped at CAUTION: outside kit not ready ({len(ctx.get('kit_missing', []))} items missing)"
    if limit is None:
        pk = max(winds) if winds else None
        w_h = max((r for r in hours if r.get("_w")), key=lambda r: r["_w"]["kt"], default=None)
        limit = (f"peak wind {fnum(pk)} kt ({w_h['_w']['src']}) at or under {fnum(b['wind_go_max'])} kt line"
                 if pk is not None else "no data")
        if "seas" in rules:
            extras = []
            ss = [max(x for x in (r["seas_nws"], r["seas_model"]) if x is not None)
                  for r in hours if r["seas_nws"] is not None or r["seas_model"] is not None]
            if ss:
                extras.append(f"seas {fnum(max(ss))} ft")
            sws = [r["swell_ft"] for r in hours if r["swell_ft"] is not None]
            if sws:
                extras.append(f"swell {fnum(max(sws))} ft")
            if extras:
                limit += "; " + ", ".join(extras)

    # worst hour
    wh = None
    if hours:
        cand = []
        for rec in hours:
            hw = rec.get("_w")
            if not hw:
                continue
            hr = max([r for r, _, _ in per_hour.get(rec["dt"], [])], default=0)
            cand.append((hr, hw["kt"], rec))
        if cand:
            hr, kt, rec = max(cand, key=lambda c: (c[0], c[1]))
            hw = rec["_w"]
            txt = f"{hm(rec['dt'])} — wind {deg_to_compass(hw['dir']) if hw['dir'] is not None else 'var'} " \
                  f"{fnum(kt)} kt"
            mid = rec["dt"] + timedelta(minutes=30)
            parts = []
            for st in stations[:2]:
                v = current_at(cur.get(st), mid)
                if v is not None and abs(v) >= 0.1:
                    parts.append(f"{'ebb' if v < 0 else 'flood'} {fnum(abs(v))} kt {st}")
            if parts:
                txt += " vs " + ", ".join(parts)
            wh = txt

    # tide flag
    tl = z.get("tide_low_flag_ft")
    if tl is not None and ctx.get("tide", {}).get(z["id"]):
        low = []
        t = w0
        while t <= w1:
            v = tide_at(ctx["tide"][z["id"]], t)
            if v is not None and v < tl:
                low.append((t, v))
            t += timedelta(minutes=15)
        if low:
            flags.append(f"Tide below {fnum(tl)} ft {hm(low[0][0])}{DASH}{hm(low[-1][0])} "
                         f"(min {fnum(min(v for _, v in low))} ft): {z['tide_low_note']}")
    if z["id"] == "tomales":
        flags.append("Return leg is downwind (short, low following sea)")
    for f in ctx.get("extra_flags", {}).get(z["id"], []):
        flags.append(f)
    for f in F:
        if f is not top and f["rank"] >= 1 and f["text"] != (limit or "") and f["kind"] in ("alert", "fog", "return"):
            flags.append(f"{NAME[f['rank']]}: {f['text']}")

    grade = NAME[rank]
    if missing and rank < 2:
        flags.insert(0, f"Provisional {grade} on available data: {limit}")
        grade = "UNCHECKED"
        limit = "Missing input: " + "; ".join(missing)
    elif missing:
        flags.append("Also missing: " + "; ".join(missing))

    # presentation fields
    cell = {"grade": grade, "limit": limit, "wind": wind_str(hours, cfg), "seas": None, "swell": None,
            "current": current_str(z, ctx, w0, w1, gate_ebbs, follow), "worst_hour": wh, "flags": flags}
    if z["has_seas"]:
        cell["seas"], cell["swell"] = seas_str(hours)
    cell.update(cell_detail(z, cfg, w0, w1, hours, ctx, F, per_hour, follow, gate_ebbs, top, rank))
    return cell


def cell_detail(z, cfg, w0, w1, hours, ctx, F, per_hour, follow, gate_ebbs, top, rank):
    """Per-hour table, rule checklist and a short chip label for the page (display only, grading is done)."""
    b = z["bands"]
    rules = set(z["rules"])
    cur = ctx.get("cur", {})
    labels = ctx.get("cur_labels", {})
    stations = z.get("current_stations", [])
    tide = ctx.get("tide", {}).get(z["id"])
    r1 = lambda x: None if x is None else round(x, 1)

    def kind_rank(*kinds):
        return max([f["rank"] for f in F if f["kind"] in kinds], default=0)

    # hourly rows
    rows = []
    for rec in hours:
        hw = rec.get("_w")
        mid = rec["dt"] + timedelta(minutes=30)
        cv = {}
        for st in stations:
            v = current_at(cur.get(st), mid)
            if v is not None:
                cv[labels.get(st, st)] = r1(v)
        seas = max([x for x in (rec["seas_nws"], rec["seas_model"]) if x is not None], default=None)
        rows.append({
            "t": hm(rec["dt"]),
            "kt": r1(hw["kt"]) if hw else None,
            "dir": (deg_to_compass(hw["dir"]) if hw and hw["dir"] is not None else None),
            "nws": (f"{fnum(rec['nws_lo'])}{DASH}{fnum(rec['nws_hi'])}" if rec["nws_hi"] is not None else None),
            "model": r1(rec["model_hi"]), "gust": r1(rec["model_gust"]),
            "cur": cv,
            "tide": r1(tide_at(tide, mid)) if tide else None,
            "seas": r1(seas) if z["has_seas"] else None,
            "ww": r1(rec["windwave_ft"]) if z["has_seas"] else None,
            "swell": r1(rec["swell_ft"]) if z["has_seas"] else None,
            "swp": (round(rec["swell_per"]) if rec["swell_per"] else None) if z["has_seas"] else None,
            "chop": r1(rec["_chop"]["ft"]) if rec.get("_chop") else None,
            "chop_s": round(rec["_chop"]["s"]) if rec.get("_chop") else None,
            "rank": max([r for r, _, _ in per_hour.get(rec["dt"], [])], default=0),
        })

    # checklist: one row per rule, forecast value against the lines
    checks = []

    def chk(label, value, go, caution, rk, note=None):
        checks.append({"label": label, "value": value, "go": go, "caution": caution, "rank": rk, "note": note})

    recs = [r for r in hours if r.get("_w")]
    if recs:
        pk = max(recs, key=lambda r: r["_w"]["kt"])
        w = pk["_w"]
        chk("Wind (worst hour)", f"{deg_to_compass(w['dir']) if w['dir'] is not None else 'var'} {fnum(w['kt'])} kt "
            f"at {hm(pk['dt'])} ({w['src']})", f"≤ {fnum(b['wind_go_max'])} kt",
            f"≤ {fnum(b['wind_caution_max'])} kt", kind_rank("wind"))
        gs = [r for r in recs if r["model_gust"] is not None]
        if gs:
            g = max(gs, key=lambda r: r["model_gust"])
            chk("Gusts (model)", f"{fnum(g['model_gust'])} kt at {hm(g['dt'])}", None, None, None,
                "shown, not graded")
    else:
        chk("Wind", "no data", f"≤ {fnum(b['wind_go_max'])} kt", f"≤ {fnum(b['wind_caution_max'])} kt", None)
    if "chop" in rules:
        cb = z["chop"]
        cr = [r for r in recs if r.get("_chop")]
        if cr:
            m = max(cr, key=lambda r: r["_chop"]["ft"])
            ce = m["_chop"]
            val = (f"{fnum(ce['ft'])} ft @ {fnum(ce['s'], 0)} s at {hm(m['dt'])} "
                   f"({deg_to_compass(m['_w']['dir']) if m['_w']['dir'] is not None else 'var'} {fnum(m['_w']['kt'])} kt, "
                   f"{ce['sector']} fetch {fnum(ce['fetch'])} km)")
        else:
            val = "no wind data"
        chk("Chop (estimate)", val, f"≤ {fnum(cb['go_max_ft'])} ft", f"≤ {fnum(cb['caution_max_ft'])} ft",
            kind_rank("chop"), "from wind and fetch, not a wave forecast"
            + ("; shallow bay steepens it" if (cb.get("depth_m") or 99) <= 5 else ""))
    if "ebb_overlap" in rules:
        eo = z["ebb_overlap"]
        peaks = []
        for st in stations:
            for t, kt in max_ebbs(cur.get(st), w0, w1, 0.1, 0):
                peaks.append(f"{fnum(kt)} kt {hm(t)} {labels.get(st, st)}")
        west = max([r["_w"]["west_kt"] for r in recs], default=0)
        go = f"no W ≥ {fnum(eo['westerly_kt'])} kt within {fnum(eo['window_h'])} h of ebb ≥ {fnum(eo['ebb_kt'])} kt"
        cau = (f"no W ≥ {fnum(eo['nogo_westerly_kt'])} kt vs ebb ≥ {fnum(eo['nogo_ebb_kt'])} kt"
               if "nogo_westerly_kt" in eo else "no NO-GO line")
        chk("Wind against ebb", (f"max westerly {fnum(west)} kt" if west else "no westerly") + "; max ebb " + ("; ".join(peaks) if peaks else "none in window"),
            go, cau, kind_rank("overlap"))
    if "following_sea" in rules:
        fs = z["following_sea"]
        chk("Following sea", notes_it(follow) if follow else "none",
            f"no ebb ≥ {fnum(fs['min_ebb_kt'])} kt with W ≥ {fnum(fs['westerly_kt'])} kt", "drops one grade",
            (1 if follow else 0))
    if "seas" in rules:
        def peak(field, fmt):
            vals = [r for r in rows if r[field] is not None]
            if not vals:
                return "n/a"
            m = max(vals, key=lambda r: r[field])
            return fmt(m)
        chk("Seas", peak("seas", lambda m: f"{fnum(m['seas'])} ft at {m['t']}"),
            f"≤ {fnum(b['seas_go_max'])} ft", f"≤ {fnum(b['seas_caution_max'])} ft", kind_rank("seas"))
        chk("Wind waves", peak("ww", lambda m: f"{fnum(m['ww'])} ft at {m['t']} (model)"),
            f"≤ {fnum(b['windwave_go_max'])} ft", f"≤ {fnum(b['windwave_caution_max'])} ft", kind_rank("ww"))
        chk("Swell", peak("swell", lambda m: f"{fnum(m['swell'])} ft" + (f" @ {m['swp']} s" if m["swp"] else "")),
            f"≤ {fnum(b['swell_go_max'])} ft", f"≤ {fnum(b['swell_caution_max'])} ft", kind_rank("swell"))
        sh = [r for r in hours if r["short_ft"] is not None]
        chk("Short-period windswell",
            (f"{fnum(max(r['short_ft'] for r in sh))} ft" if sh else "none in forecast"),
            f"< {fnum(b['short_swell_ft'])} ft at < {fnum(b['short_swell_period_s'], 0)} s", None, kind_rank("short"))
    bar = ctx.get("bar")
    if "bar_seas" in rules:
        on = bool(bar and bar.get("seas_hi") is not None and w0.date() in bar["dates"])
        chk("SF Bar seas", (f"{fnum(bar['seas_hi'])} ft" if on else "bar forecast does not cover this day"),
            f"≤ {fnum(b['bar_seas_go_max'])} ft", None, kind_rank("bar"))
    if "bar_seas_ebb" in rules:
        on = bool(bar and bar.get("seas_hi") is not None and w0.date() in bar["dates"])
        alt = ctx.get("bar_alt")
        chk("Bar seas on the ebb (Cavallo / Lime Pt)", (f"bar {fnum(bar['seas_hi'])} ft" if on else
                                                         f"{alt[1]} seas {fnum(alt[0])} ft (bar forecast covers day 1 only)" if alt
                                                         else "no bar or coastal seas for this day"),
            f"bar < {fnum(z['bar_seas_ebb']['bar_seas_caution_ft'])} ft or no ebb", None, kind_rank("bar_ebb"))
    if "return_gate" in rules:
        rg = z["return_gate"]
        ge = max(gate_ebbs, key=lambda e: e[1]) if gate_ebbs else None
        chk("Return vs Gate ebb", (f"max ebb {fnum(ge[1])} kt at {hm(ge[0])} ({ge[2]})" if ge else
                                   f"no ebb ≥ {fnum(rg['ebb_caution_min_kt'])} kt within {fnum(rg['window_h'])} h"),
            f"no ebb ≥ {fnum(rg['ebb_caution_min_kt'])} kt within {fnum(rg['window_h'])} h",
            f"ebb < {fnum(rg['ebb_go_max_kt'])} kt, or not with swell ≥ {fnum(rg['nogo_swell_ft'])} ft / ≥ {fnum(rg['nogo_swell_period_s'], 0)} s",
            kind_rank("return"))
    al = [f["text"] for f in F if f["kind"] == "alert"]
    chk("Advisories", "; ".join(al) if al else "none for this window", "none",
        "coastal advisory only (Tomales)" if z.get("alert_rank", 2) < 2 else None, kind_rank("alert"))
    fg = [f["text"] for f in F if f["kind"] == "fog"]
    chk("Fog", "; ".join(fg) if fg else "none forecast", "none",
        "in forecast" if z["fog"] != "nogo" else None, kind_rank("fog"))
    tl = z.get("tide_low_flag_ft")
    if tl is not None and tide:
        lows = [r["tide"] for r in rows if r["tide"] is not None]
        chk("Tide (lowest in window)", (f"{fnum(min(lows))} ft" if lows else "n/a"), f"≥ {fnum(tl)} ft",
            None, None, z.get("tide_low_note"))
    if "kit_cap" in rules and not ctx.get("kit_ready"):
        chk("Outside kit", f"{len(ctx.get('kit_missing', []))} items missing", "ready", None, 1 if rank <= 1 else 0)

    # short chip label: what decided it
    kd = top["kind"] if top and top["rank"] >= 1 else None
    pkw = max(recs, key=lambda r: r["_w"]["kt"])["_w"] if recs else None
    wtxt = (f"{deg_to_compass(pkw['dir']) if pkw['dir'] is not None else ''} {fnum(pkw['kt'], 0)} kt".strip()
            if pkw else "no wind")
    if follow and rank >= 1 and (kd is None or rank > (top["rank"] if top else 0)):
        short = "follow sea"
    elif kd == "alert":
        short = "SCA" if any("Small Craft" in f["text"] for f in F if f["kind"] == "alert") else "advisory"
    elif kd == "fog":
        short = "fog"
    elif kd in ("seas", "ww", "swell"):
        f = {"seas": "seas", "ww": "ww", "swell": "swell"}[kd]
        vals = [r[f] for r in rows if r[f] is not None]
        short = {"seas": "seas", "ww": "chop", "swell": "swell"}[kd] + (f" {fnum(max(vals), 0)} ft" if vals else "")
    elif kd == "chop":
        vals = [r["chop"] for r in rows if r["chop"] is not None]
        short = "chop" + (f" {fnum(max(vals))} ft" if vals else "")
    elif kd in ("short", "bar"):
        short = {"short": "windswell", "bar": "bar seas"}[kd]
    elif kd == "return":
        ge = max(gate_ebbs, key=lambda e: e[1]) if gate_ebbs else None
        short = f"ebb {fnum(ge[1])} kt" if ge else "ebb return"
    elif kd == "overlap":
        short = "W vs ebb"
    elif kd == "bar_ebb":
        short = "bar ebb"
    elif rank == 1 and "kit_cap" in rules and not ctx.get("kit_ready"):
        short = "kit cap"
    else:
        short = wtxt
    return {"hours": rows, "checks": checks, "short": short}


def notes_it(follow):
    return f"ebb {fnum(follow[2])} kt ({follow[3]}) with westerly {fnum(follow[1])} kt at {hm(follow[0])}"


def wind_str(hours, cfg):
    recs = [r for r in hours if r.get("_w")]
    if not recs:
        return None
    nws = [r for r in recs if r["nws_hi"] is not None]
    mh = max((r["model_hi"] for r in recs if r["model_hi"] is not None), default=None)
    if nws:
        peak = max(nws, key=lambda r: r["nws_hi"])
        lo = min(r["nws_lo"] for r in nws)
        hi = peak["nws_hi"]
        s = f"{deg_to_compass(peak['nws_dir']) if peak['nws_dir'] is not None else 'Var'} {rng(lo, hi)} kt"
        if mh is not None and mh > hi:
            s += f" (model max {fnum(mh, 0)} kt)"
        return s
    pk = max(recs, key=lambda r: r["model_hi"])
    return f"{deg_to_compass(pk['model_dir'])} up to {fnum(mh, 0)} kt (model only)"


def seas_str(hours):
    s_n = [r["seas_nws"] for r in hours if r["seas_nws"] is not None]
    s_m = [r["seas_model"] for r in hours if r["seas_model"] is not None]
    seas = None
    if s_n or s_m:
        parts = []
        if s_n:
            parts.append(f"{fnum(max(s_n))} ft (NWS)")
        if s_m:
            parts.append(f"{fnum(max(s_m))} ft (model)")
        seas = ", ".join(parts)
    sw = [r for r in hours if r["swell_ft"] is not None]
    swell = None
    if sw:
        r = max(sw, key=lambda x: x["swell_ft"])
        swell = f"{fnum(r['swell_ft'])} ft" + (f" @ {fnum(r['swell_per'], 0)} s" if r["swell_per"] else "") + \
            f" ({r['swell_src']})"
    return seas, swell


def current_str(z, ctx, w0, w1, gate_ebbs, follow):
    cur = ctx.get("cur", {})
    labels = ctx.get("cur_labels", {})
    parts = []
    for st in z.get("current_stations", []):
        ev = cur.get(st)
        if ev:
            ph = phases(ev, w0, w1)
            parts.append(f"{labels.get(st, st)}: {phase_str(ph) if ph else 'no max in window'}")
    if not parts and ctx.get("tide", {}).get(z["id"]):
        tev = [e for e in ctx["tide"][z["id"]] if w0 - timedelta(hours=8) <= e[0] <= w1 + timedelta(hours=8)]
        parts.append("no current station; tide " + " · ".join(
            f"{'H' if t == 'H' else 'L'} {hm(a)} {fnum(v)}" for a, v, t in tev))
    return " | ".join(parts) if parts else None


# ---------------------------------------------------------------- outlook
def outlook_class(z, wind_max, hs_ft):
    b = z["bands"]
    if wind_max > b["wind_caution_max"]:
        return "rough"
    if hs_ft is not None and "seas_caution_max" in b and hs_ft > b["seas_caution_max"]:
        return "rough"
    if wind_max > b["wind_go_max"]:
        return "maybe"
    if hs_ft is not None and "seas_go_max" in b and hs_ft > b["seas_go_max"]:
        return "maybe"
    return "calm"


def build_outlook(cfg, D, d, sr, ss):
    om = cfg["open_meteo"]
    conv = cfg["unit_conv"]
    noon = datetime(d.year, d.month, d.day, 12)
    out = {"date": d.isoformat(), "label": label(d), "confidence": "fair", "zones": {}}
    rank = {"calm": 0, "maybe": 1, "rough": 2}
    low = False
    for z in cfg["zones"]:
        hw = D["om_wind"].get(z["id"])
        am, day, by_model = [], [], {}
        h = sr.replace(minute=0)
        while h < ss:
            mw = model_wind_at(hw, h)
            if mw:
                day.append(mw["spd"])
                if h < noon:
                    am.append(mw["spd"])
            for model, ser in om_series(hw, "wind_speed_10m").items():
                v = ser.get(h.strftime("%Y-%m-%dT%H:00"))
                if v is not None:
                    by_model[model] = max(by_model.get(model, 0), v)
            h += timedelta(hours=1)
        hs_am, hs_day, hs_by = [], [], {}
        if z["has_seas"]:
            zm = marine_for(z, cfg, D)
            h = sr.replace(minute=0)
            while h < ss:
                mv = model_waves_at(zm, h, conv)
                if mv and mv["hs"] is not None:
                    hs_day.append(mv["hs"])
                    if h < noon:
                        hs_am.append(mv["hs"])
                for model, ser in om_series(zm, "wave_height").items():
                    v = ser.get(h.strftime("%Y-%m-%dT%H:00"))
                    if v is not None:
                        hs_by[model] = max(hs_by.get(model, 0), v * conv["m_to_ft"])
                h += timedelta(hours=1)
        if not day:
            out["zones"][z["id"]] = {"class": None, "wind_kt": None, "hs_ft": None}
            low = True
            continue
        wd, wa = max(day), (max(am) if am else max(day))
        hd = max(hs_day) if hs_day else None
        ha = max(hs_am) if hs_am else hd
        c_day = outlook_class(z, wd, hd)
        c_am = outlook_class(z, wa, ha)
        cls = c_day
        if c_am == "calm" and rank[c_day] >= 1:
            cls = "split"
        out["zones"][z["id"]] = {"class": cls, "wind_kt": f"AM {fnum(wa, 0)} / day {fnum(wd, 0)}",
                                 "hs_ft": round(hd, 1) if hd is not None else None}
        if len(by_model) < 2 or max(by_model.values()) - min(by_model.values()) > om["outlook_model_disagree_wind_kt"]:
            low = True
        if z["has_seas"] and (len(hs_by) < 2 or max(hs_by.values()) - min(hs_by.values())
                              > om["outlook_model_disagree_hs_ft"]):
            low = True
    out["confidence"] = "low" if low else "fair"
    return out


def label(d):
    return f"{d.strftime('%a')} {d.month}/{d.day}"


# ------------------------------------------------------------------ main run
def run(cfg, out_path):
    tz = ZoneInfo(cfg["tz"])
    now = datetime.now(tz).replace(tzinfo=None, microsecond=0)
    sun = cfg["sun"]
    nd = cfg["days_graded"]
    first = now.date()
    if now >= sun_times(first, sun["lat"], sun["lon"], cfg["tz"])[1]:
        first += timedelta(days=1)
    D = fetch_all(cfg, now, nd + cfg["outlook_days"])
    co = cfg["coops"]
    gate = co["gate_current"]

    ctx_base = {"cur": D["cur"], "cur_labels": co["currents"], "bar": D["bar"],
                "kit_ready": cfg["outside_kit_ready"], "kit_missing": cfg["outside_kit_missing"]}
    # per-zone static context
    zone_ctx = {}
    for z in cfg["zones"]:
        c = dict(ctx_base)
        zi = D["nws"].get(z["nws_zone"])
        c["nws_state"] = {}
        if zi is None:
            c["nws_state"][z["nws_zone"]] = f"NWS {z['nws_zone']} unavailable"
        elif zi["stale"]:
            c["nws_state"][z["nws_zone"]] = (f"NWS {z['nws_zone']} stale (issued "
                                             f"{zi['issued'].strftime('%a %H:%M')})")
        al_all, missing = [], []
        for a in z["alert_zones"]:
            if D["alerts"].get(a) is None:
                hd = (D["nws"].get(a) or {}).get("headlines") or []
                if hd and zi:
                    al_all += headline_windows(hd, zi["issued"])
                elif not zi:
                    missing.append(f"alerts {a}")
            else:
                al_all += D["alerts"][a]
        if zi and not zi["stale"] and zi.get("headlines") and all(D["alerts"].get(a) is not None
                                                                   for a in z["alert_zones"]):
            pass
        fog = []
        if zi and not zi["stale"]:
            for p in zi["periods"]:
                for f_ in p["fog"]:
                    fog.append({**f_, "src": f"NWS {z['nws_zone']} {p['name']}"})
        c["alerts"] = {z["id"]: al_all}
        c["fog"] = {z["id"]: fog}
        c["missing"] = {z["id"]: missing}
        if z.get("tide_station") and D["tides"].get(z["tide_station"]):
            c["tide"] = {z["id"]: D["tides"][z["tide_station"]]}
        if "bar_seas" in z["rules"] and D["bar"] is None:
            c["extra_flags"] = {z["id"]: ["SF Bar forecast unavailable, bar seas check not applied"]}
        elif "bar_seas" in z["rules"] and D["bar"] and not any(True for _ in D["bar"]["dates"]):
            pass
        zone_ctx[z["id"]] = c

    days, outlook = [], []
    notes = []
    sf_tide = D["tides"].get(co["sf_tide"])
    gev = D["cur"].get(gate)
    for i in range(nd):
        d = first + timedelta(days=i)
        sr, ss = sun_times(d, sun["lat"], sun["lon"], cfg["tz"])
        noon = datetime(d.year, d.month, d.day, 12)
        windows = {"AM": (sr, noon), "PM": (noon, ss)}
        day = {"date": d.isoformat(), "label": label(d), "sunrise": hm(sr), "sunset": hm(ss),
               "tides": None, "gate_current": None, "gate_events": [], "cells": {}}
        if sf_tide:
            ts = [e for e in sf_tide if e[0].date() == d]
            day["tides"] = " · ".join(f"{t} {hm(a)} {fnum(v)}" for a, v, t in ts) + " (SF)"
        by_zone_tide = {}
        for z in cfg["zones"]:
            ev = D["tides"].get(z.get("tide_station"))
            if ev and z["tide_station"] != co["sf_tide"]:
                by_zone_tide[z["id"]] = " · ".join(
                    f"{t} {hm(a)} {fnum(v)}" for a, v, t in ev if a.date() == d) + f" ({co['tides'][z['tide_station']]})"
        day["tides_by_zone"] = by_zone_tide
        if gev:
            ph = phases(gev, sr, ss)
            day["gate_current"] = phase_str(ph) if ph else None
            pre = [e for e in gev if e[0].date() < d]
            post = [e for e in gev if e[0].date() > d]
            sel = ([(pre[-1], -1)] if pre else []) + [(e, 0) for e in gev if e[0].date() == d] + \
                  ([(post[0], 1)] if post else [])
            day["gate_events"] = [{"t": hm(e[0]), "type": e[2], "kt": round(abs(e[1]), 2), "day": off}
                                  for e, off in sel]
        for z in cfg["zones"]:
            cells = {}
            for ap, (w0, w1) in windows.items():
                if w1 <= now:
                    cells[ap] = {"grade": "UNCHECKED", "limit": "window already past", "wind": None,
                                 "seas": None, "swell": None, "current": None, "worst_hour": None, "flags": []}
                    continue
                hours = build_hours(z, cfg, D, max(w0, w0), w1)
                ctx = dict(zone_ctx[z["id"]])
                extra = list(ctx.get("extra_flags", {}).get(z["id"], []))
                if hours and all(r["model_hi"] is None for r in hours):
                    extra.append("Model wind unavailable, graded on NWS only")
                if "bar_seas" in z["rules"] and D["bar"] and w0.date() not in D["bar"]["dates"]:
                    extra.append("SF Bar forecast does not cover this date; bar seas check not applied")
                ctx["extra_flags"] = {z["id"]: extra}
                if "bar_seas_ebb" in z["rules"]:
                    ctx["bar_alt"] = coastal_seas(D, cfg, w0, w1)
                cells[ap] = grade_cell(z, cfg, w0, w1, hours, ctx)
            day["cells"][z["id"]] = cells
        days.append(day)

    for k in range(nd, nd + cfg["outlook_days"]):
        d = first + timedelta(days=k)
        sr, ss = sun_times(d, sun["lat"], sun["lon"], cfg["tz"])
        outlook.append(build_outlook(cfg, D, d, sr, ss))

    # notes
    for z in cfg["zones"]:
        if z["out_of_bounds"]:
            notes.append(f"Out of bounds, not graded ({z['name']}): {z['out_of_bounds']}")
    notes.append("Tomales Bay uses the open-coast zone PZZ540 wind as an upper bound; the bay itself is sheltered.")
    notes.append("SF Bar has no zone id of its own: its forecast is a section of the FZUS56 KMTR text and "
                 "its alerts ride on PZZ545.")
    if not cfg["outside_kit_ready"]:
        capped = [z["short"] for z in cfg["zones"] if "kit_cap" in z["rules"]]
        notes.append(f"{', '.join(capped)} capped at CAUTION until outside_kit_ready is true in config.json.")
    notes.extend(buoy_notes(D, cfg))
    for e in D["errors"]:
        notes.append("Source problem: " + e)
    bad = [s for s in D["sources"] if not s["ok"] or s["stale"]]
    for s in bad:
        if s["stale"] and s["ok"]:
            notes.append(f"Stale source: {s['name']} (issued {s['issued']})")

    required_fail = any((not s["ok"]) or (s["stale"] and s["name"].startswith("NWS")) for s in D["sources"]
                        if s["name"].startswith(("NWS PZZ", "CO-OPS currents", "Open-Meteo wind")))
    run_status = "partial" if required_fail else "ok"
    result = {
        "generated": now.isoformat(timespec="seconds"),
        "run_status": run_status,
        "outside_kit_ready": cfg["outside_kit_ready"],
        "outside_kit_missing": [] if cfg["outside_kit_ready"] else cfg["outside_kit_missing"],
        "zones": [zone_meta(z, cfg) for z in cfg["zones"]],
        "days": days,
        "outlook": outlook,
        "sources": D["sources"],
        "notes": notes,
    }
    Path(out_path).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def coastal_seas(D, cfg, w0, w1):
    """Upper seas from the outside zone's NWS periods overlapping [w0, w1]: (ft, source) or None.
    Stand-in for the SF Bar seas on days the bar forecast does not cover."""
    oz = next((z["nws_zone"] for z in cfg["zones"] if z["id"] == "outside"), None)
    zi = D["nws"].get(oz) if oz else None
    if not zi or zi["stale"]:
        return None
    best = None
    for p in zi["periods"]:
        if p["seas"] and overlaps(p["start"], p["end"], w0, w1):
            if best is None or p["seas"][1] > best[0]:
                best = (p["seas"][1], f"NWS {oz} {p['name']}")
    return best


def zone_meta(z, cfg):
    """What each spot is graded on: forecast zone, stations, lines (for the page)."""
    b, co = z["bands"], cfg["coops"]
    lines = [f"Wind: GO ≤ {fnum(b['wind_go_max'])} kt · CAUTION ≤ {fnum(b['wind_caution_max'])} kt · "
             f"NO-GO above"]
    if "seas" in z["rules"]:
        lines += [f"Seas: GO ≤ {fnum(b['seas_go_max'])} ft · CAUTION ≤ {fnum(b['seas_caution_max'])} ft",
                  f"Wind waves: GO ≤ {fnum(b['windwave_go_max'])} ft · CAUTION ≤ {fnum(b['windwave_caution_max'])} ft",
                  f"Swell: GO ≤ {fnum(b['swell_go_max'])} ft · CAUTION ≤ {fnum(b['swell_caution_max'])} ft; "
                  f"windswell ≥ {fnum(b['short_swell_ft'])} ft under {fnum(b['short_swell_period_s'], 0)} s = NO-GO"]
    if "bar_seas" in z["rules"]:
        lines.append(f"SF Bar seas: GO ≤ {fnum(b['bar_seas_go_max'])} ft")
    if "chop" in z["rules"]:
        ch = z["chop"]
        lines.append(f"Chop (estimate from wind and fetch): GO ≤ {fnum(ch['go_max_ft'])} ft · CAUTION ≤ "
                     f"{fnum(ch['caution_max_ft'])} ft · NO-GO above")
        lines.append("Fetch from " + ch["point"] + ": " + ", ".join(f"{k} {fnum(v)} km" for k, v in ch["fetch_km"].items())
                     + (f"; depth ~{fnum(ch['depth_m'], 0)} m" if ch.get("depth_m") else ""))
    if "bar_seas_ebb" in z["rules"]:
        be = z["bar_seas_ebb"]
        lines.append(f"Bar seas ≥ {fnum(be['bar_seas_caution_ft'])} ft during an ebb ≥ {fnum(be['min_ebb_kt'])} kt = CAUTION "
                     f"(SF Bar forecast day 1, PZZ545 seas after)")
    if "ebb_overlap" in z["rules"]:
        eo = z["ebb_overlap"]
        s = (f"Wind against ebb: westerly ≥ {fnum(eo['westerly_kt'])} kt within {fnum(eo['window_h'])} h of a max ebb "
             f"≥ {fnum(eo['ebb_kt'])} kt = CAUTION")
        if "nogo_westerly_kt" in eo:
            s += f"; ≥ {fnum(eo['nogo_westerly_kt'])} kt vs ≥ {fnum(eo['nogo_ebb_kt'])} kt = NO-GO"
        lines.append(s)
    if "following_sea" in z["rules"]:
        fs = z["following_sea"]
        lines.append(f"Following sea: ebb ≥ {fnum(fs['min_ebb_kt'])} kt with westerly ≥ {fnum(fs['westerly_kt'])} kt "
                     f"drops one grade")
    if "return_gate" in z["rules"]:
        rg = z["return_gate"]
        lines.append(f"Return: within {fnum(rg['window_h'])} h of a max ebb ≥ {fnum(rg['ebb_go_max_kt'])} kt = CAUTION; "
                     f"with swell ≥ {fnum(rg['nogo_swell_ft'])} ft or ≥ {fnum(rg['nogo_swell_period_s'], 0)} s = NO-GO")
    lines.append("Small craft advisory: " + ("CAUTION (coastal zone, bay is sheltered)" if z.get("alert_rank", 2) < 2
                                             else "NO-GO"))
    lines.append("Dense fog: " + ("NO-GO" if z["fog"] == "nogo" else "CAUTION"))
    if "kit_cap" in z["rules"]:
        lines.append("Capped at CAUTION until the outside kit is ready")
    src = [f"NWS {z['nws_zone']}"]
    src += [f"current {co['currents'].get(st, st)} ({st})" for st in z.get("current_stations", [])]
    if z.get("tide_station"):
        src.append(f"tide {co['tides'].get(z['tide_station'], z['tide_station'])}")
    src.append(f"model wind at {z['wind_point'][0]}, {z['wind_point'][1]}")
    if z["has_seas"]:
        mp = z.get("marine_point") or cfg["open_meteo"]["marine_point"]
        src.append(f"model waves at {mp[0]}, {mp[1]}")
    return {"id": z["id"], "name": z["name"], "short": z.get("short", z["name"]), "out_of_bounds": z["out_of_bounds"], "lines": lines,
            "graded_on": ", ".join(src), "note": z.get("page_note", "")}


def buoy_notes(D, cfg):
    out = []
    conv = cfg["unit_conv"]
    for bid, b in D["buoys"].items():
        if "rows" not in b:
            continue
        r0 = b["rows"][0]
        wind = next((r for r in b["rows"][:6] if r.get("WSPD") is not None), None)
        wv = next((r for r in b["rows"][:12] if r.get("WVHT") is not None), None)
        bits = []
        if wind:
            bits.append(f"wind {deg_to_compass(wind['WDIR'])} {fnum(wind['WSPD'] * conv['ms_to_kt'], 0)} kt"
                        + (f" G{fnum(wind['GST'] * conv['ms_to_kt'], 0)}" if wind.get("GST") else ""))
        if wv:
            bits.append(f"Hs {fnum(wv['WVHT'] * conv['m_to_ft'])} ft"
                        + (f" @ {fnum(wv['DPD'], 0)} s" if wv.get("DPD") else ""))
        sp = b.get("spec")
        if sp and sp.get("SwH") is not None:
            bits.append(f"swell {fnum(sp['SwH'] * conv['m_to_ft'])} ft @ {fnum(sp['SwP'], 0)} s, "
                        f"wind waves {fnum(sp['WWH'] * conv['m_to_ft'])} ft")
        out.append(f"Obs {bid} ({b['newest'].strftime('%a %H:%M')}{', STALE' if b['stale'] else ''}): "
                   + "; ".join(bits))
    return out


def summary(res):
    lines = [f"Run {res['generated']}  status={res['run_status']}"]
    zn = {z["id"]: z["name"] for z in res["zones"]}
    for d in res["days"]:
        lines.append(f"{d['label']}  sun {d['sunrise']}-{d['sunset']}  {d['tides'] or ''}")
        for zid, cells in d["cells"].items():
            lines.append(f"  {zn[zid][:28]:28s} AM {cells['AM']['grade']:9s} PM {cells['PM']['grade']:9s}"
                         f" | {cells['PM']['limit'][:70]}")
    for o in res["outlook"]:
        lines.append(f"outlook {o['label']} ({o['confidence']}): " + ", ".join(
            f"{k}={v['class']}" for k, v in o["zones"].items()))
    return "\n".join(lines)


# ----------------------------------------------------------------- selftest
def selftest():
    cfg = load_config()
    tz = cfg["tz"]
    fails = []
    n = [0]

    def check(name, cond, extra=""):
        n[0] += 1
        if not cond:
            fails.append(f"FAIL {name} {extra}")

    Z = {z["id"]: z for z in cfg["zones"]}
    d = datetime(2026, 12, 11)
    w0, w1 = d.replace(hour=12), d.replace(hour=16, minute=52)

    def hrs(wind=5, dr=315, nws=True, model=None, seas=None, ww=None, sw=None, swp=None, short=None, start=12, n_=5):
        out = []
        for k in range(n_):
            t = d.replace(hour=start + k)
            out.append({"dt": t, "nws_hi": wind if nws else None, "nws_lo": max(wind - 5, 0) if nws else None,
                        "nws_dir": dr if nws else None, "nws_src": "NWS test", "model_hi": model,
                        "model_dir": dr, "model_gust": None, "nws_missing": False, "seas_nws": seas,
                        "seas_model": None, "swell_ft": sw, "swell_per": swp, "short_ft": short,
                        "short_per": 6 if short else None, "windwave_ft": ww,
                        "swell_src": "NWS test" if sw is not None else None})
        return out

    def ctx(**kw):
        c = {"cur": {k: [] for k in cfg["coops"]["currents"]}, "cur_labels": cfg["coops"]["currents"], "bar": None, "kit_ready": True,
             "kit_missing": cfg["outside_kit_missing"], "alerts": {}, "fog": {}, "missing": {}, "nws_state": {}}
        c.update(kw)
        return c

    def g(zid, hours, c=None, a=w0, b=w1):
        return grade_cell(Z[zid], cfg, a, b, hours, c or ctx())

    # band edges, wind-only zones
    for zid in ("tomales", "sanpablo"):
        check(f"{zid} 12 GO", g(zid, hrs(12))["grade"] == "GO")
        check(f"{zid} 12.1 CAUTION", g(zid, hrs(12.1))["grade"] == "CAUTION")
        check(f"{zid} 18 CAUTION", g(zid, hrs(18))["grade"] == "CAUTION")
        check(f"{zid} 18.1 NO-GO", g(zid, hrs(18.1))["grade"] == "NO-GO")
    # chop estimate (fetch-limited SMB)
    h_, _ = chop_est(15, 16)
    check("SMB deep 15 kt / 16 km ~ 1.6 ft", 1.4 <= h_ <= 1.8, str(h_))
    check("shallow depth lowers chop", chop_est(18, 12.5, 3)[0] < chop_est(18, 12.5)[0])
    ck = lambda c: next(x for x in c["checks"] if x["label"] == "Chop (estimate)")
    c = g("tomales", hrs(15, dr=315))
    check("tomales NW 15: chop CAUTION (long fetch)", ck(c)["rank"] == 1 and c["hours"][0]["chop"] > 1, str(ck(c)))
    c = g("tomales", hrs(15, dr=90))
    check("tomales E 15: chop GO (cross-bay fetch)", ck(c)["rank"] == 0, str(ck(c)))
    c = g("central", hrs(30, dr=225))
    check("central SW 30: chop NO-GO", ck(c)["rank"] == 2, str(ck(c)))
    cbe = {"SFB1201": [(d.replace(hour=11), 0.0, "slack"), (d.replace(hour=14), -2.0, "ebb"),
                       (d.replace(hour=17), 0.0, "slack")], "SFB1212": []}
    c = g("central", hrs(5, dr=90), ctx(cur=cbe, bar_alt=(12, "NWS PZZ545 SAT")))
    check("Cavallo: PZZ545 seas stand in for bar on day 2+", c["grade"] == "CAUTION" and "PZZ545" in c["limit"], c["limit"])
    c = g("central", hrs(5, dr=90), ctx(cur=cbe, bar_alt=(8, "NWS PZZ545 SAT")))
    check("Cavallo: PZZ545 seas 8 below 10 ft line GO", c["grade"] == "GO", c["limit"])
    # model governs when higher than NWS, but only up to NWS + model_margin_kt (3)
    c = g("tomales", hrs(10, model=15))
    check("model max governs", c["grade"] == "CAUTION" and "model" in c["limit"], c["limit"])
    c = g("tomales", hrs(8, model=15))
    check("model capped at NWS+3", c["grade"] == "GO" and "capped" in c["limit"], c["limit"])
    # coastal harbors: Half Moon Bay, Santa Cruz, Monterey (outside bands, no gate or bar rules)
    kit = ctx(kit_ready=True)
    for zid in ("hmb", "santacruz", "monterey"):
        check(f"{zid} 10 GO", g(zid, hrs(10), kit)["grade"] == "GO")
        check(f"{zid} 13.1 NO-GO", g(zid, hrs(13.1), kit)["grade"] == "NO-GO")
        check(f"{zid} seas 6.1 NO-GO", g(zid, hrs(5, seas=6.1), kit)["grade"] == "NO-GO")
        check(f"{zid} swell 5.1 CAUTION", g(zid, hrs(5, sw=5.1, swp=13), kit)["grade"] == "CAUTION")
        c = g(zid, hrs(5), ctx(kit_ready=False))
        check(f"{zid} capped at CAUTION without kit", c["grade"] == "CAUTION" and "kit" in c["limit"], c["limit"])
        c = g(zid, hrs(5), kit)
        check(f"{zid} has no SF Bar or Gate checks",
              not any(("Bar" in x["label"] or "Gate" in x["label"]) for x in c["checks"]), str([x["label"] for x in c["checks"]]))
    hb = {"time": ["2026-12-11T12:00"], "wave_height_m": [3.0], "swell_wave_height_m": [2.5],
          "swell_wave_period_m": [12], "wind_wave_height_m": [0.2]}
    Dc = {"nws": {}, "om_wind": {}, "om_marine": None, "om_marine_pts": {(36.75, -122.0): hb}}
    h1 = build_hours(Z["monterey"], cfg, Dc, d.replace(hour=12), d.replace(hour=13))
    check("bay model seas uncapped without NWS", abs(h1[0]["seas_model"] - 9.8) < 0.11, str(h1[0]["seas_model"]))
    c = g("monterey", [{**hrs(5, seas=7)[0], "seas_model": 8.0, "_seas_capped": True}], kit)
    check("capped bay model seas named in the call", "capped" in c["limit"], c["limit"])
    Dm = {"om_marine": "global", "om_marine_pts": {(36.75, -122.0): "bay", (37.8, -122.7): "global"}}
    check("marine series per zone", marine_for(Z["monterey"], cfg, Dm) == "bay" and marine_for(Z["outside"], cfg, Dm) == "global")
    # outside zone edges (kit ready)
    check("outside 10 GO", g("outside", hrs(10), kit)["grade"] == "GO")
    check("outside 10.1 CAUTION", g("outside", hrs(10.1), kit)["grade"] == "CAUTION")
    check("outside 13 CAUTION", g("outside", hrs(13), kit)["grade"] == "CAUTION")
    check("outside 13.1 NO-GO", g("outside", hrs(13.1), kit)["grade"] == "NO-GO")
    check("seas 4 GO", g("outside", hrs(5, seas=4), kit)["grade"] == "GO")
    check("seas 4.1 CAUTION", g("outside", hrs(5, seas=4.1), kit)["grade"] == "CAUTION")
    check("seas 6 CAUTION", g("outside", hrs(5, seas=6), kit)["grade"] == "CAUTION")
    check("seas 6.1 NO-GO", g("outside", hrs(5, seas=6.1), kit)["grade"] == "NO-GO")
    check("ww 2 GO", g("outside", hrs(5, ww=2), kit)["grade"] == "GO")
    check("ww 2.1 CAUTION", g("outside", hrs(5, ww=2.1), kit)["grade"] == "CAUTION")
    check("ww 3.1 NO-GO", g("outside", hrs(5, ww=3.1), kit)["grade"] == "NO-GO")
    check("swell 5 GO", g("outside", hrs(5, sw=5, swp=10), kit)["grade"] == "GO")
    check("swell 5.1 CAUTION", g("outside", hrs(5, sw=5.1, swp=13), kit)["grade"] == "CAUTION")
    check("swell 6.1 NO-GO", g("outside", hrs(5, sw=6.1, swp=10), kit)["grade"] == "NO-GO")
    check("short swell NO-GO", g("outside", hrs(5, short=4), kit)["grade"] == "NO-GO")
    check("short swell 3.9 ok", g("outside", hrs(5, short=3.9), kit)["grade"] == "GO")
    # outside-kit cap
    c = g("outside", hrs(5), ctx(kit_ready=False))
    check("kit cap CAUTION", c["grade"] == "CAUTION" and any("missing" in f for f in c["flags"]), str(c))
    check("kit cap not on other zones", g("tomales", hrs(5), ctx(kit_ready=False))["grade"] == "GO")

    # return-window / ebb overlap (zone 4)
    def gate(ebb_kt, t):
        return [(t - timedelta(hours=3), 0.0, "slack"), (t, -ebb_kt, "ebb"), (t + timedelta(hours=3), 0.0, "slack")]
    t_in = d.replace(hour=15, minute=45)
    c = g("outside", hrs(5), ctx(cur={"SFB1201": gate(3.0, t_in)}))
    check("ebb 3.0 in window CAUTION", c["grade"] == "CAUTION" and "max ebb 3" in c["limit"], c["limit"])
    c = g("outside", hrs(5), ctx(cur={"SFB1201": gate(3.0, d.replace(hour=18, minute=30))}))
    check("ebb 1h38 after window end: not counted", c["grade"] == "GO", c["limit"])
    c = g("outside", hrs(5), ctx(cur={"SFB1201": gate(3.0, d.replace(hour=18, minute=22))}))
    check("ebb within 1.5 h of window end: counted", c["grade"] == "CAUTION", c["limit"])
    c = g("outside", hrs(5), ctx(cur={"SFB1201": gate(2.0, t_in)}))
    check("ebb < 2.5 CAUTION", c["grade"] == "CAUTION" and "below" in c["limit"], c["limit"])
    c = g("outside", hrs(5), ctx(cur={"SFB1201": gate(0.5, t_in)}))
    check("trivial ebb ignored", c["grade"] == "GO", c["limit"])
    c = g("outside", hrs(5, sw=6, swp=12), ctx(cur={"SFB1201": gate(3.6, t_in)}))
    check("ebb + swell 6 ft NO-GO", c["grade"] == "NO-GO", c["limit"])
    c = g("outside", hrs(5, sw=4, swp=15), ctx(cur={"SFB1201": gate(3.6, t_in)}))
    check("ebb + 15 s period NO-GO", c["grade"] == "NO-GO", c["limit"])
    c = g("outside", hrs(5, sw=4, swp=14), ctx(cur={"SFB1201": gate(3.6, t_in)}))
    check("ebb + 14 s 4 ft only CAUTION", c["grade"] == "CAUTION", c["limit"])
    bar = {"seas_hi": 4, "period": 12, "ebbs": [(t_in, 2.9)], "dates": {d.date()}}
    c = g("outside", hrs(5), ctx(cur={"SFB1201": []}, bar=bar))
    check("bar-listed ebb counts", c["grade"] == "CAUTION" and "SF Bar fcst" in c["limit"], c["limit"])
    bar2 = {"seas_hi": 6, "period": 12, "ebbs": [], "dates": {d.date()}}
    c = g("outside", hrs(5), ctx(cur={"SFB1201": []}, bar=bar2))
    check("bar seas 6 > 5 CAUTION", c["grade"] == "CAUTION", c["limit"])

    # following-sea downgrade
    def flood_ebb():
        return [(d.replace(hour=9), 1.5, "flood"), (d.replace(hour=11), 0.0, "slack"),
                (d.replace(hour=14), -2.0, "ebb"), (d.replace(hour=17), 0.0, "slack")]
    c = g("central", hrs(11, dr=270), ctx(cur={"SFB1201": flood_ebb(), "SFB1212": flood_ebb()}))
    check("zone3 following sea GO->CAUTION", c["grade"] == "CAUTION" and "following" in c["limit"], str(c))
    c = g("central", hrs(11, dr=90), ctx(cur={"SFB1201": flood_ebb(), "SFB1212": flood_ebb()}))
    check("zone3 easterly: no downgrade", c["grade"] == "GO", c["limit"])
    c = g("outside", hrs(10, dr=270), ctx(cur={"SFB1201": flood_ebb()}))
    check("zone4 following sea CAUTION->NO-GO", c["grade"] == "NO-GO", str(c["limit"]))
    # ebb overlap rules (zones 2, 3)
    c = g("central", hrs(10, dr=270), ctx(cur={"SFB1201": gate(2.6, t_in), "SFB1212": []}))
    check("zone3 W10 vs ebb 2.6 overlap + following sea", c["grade"] == "NO-GO" and "following" in c["limit"], c["limit"])
    c = g("central", hrs(10, dr=270), ctx(cur={"SFB1201": gate(2.4, t_in), "SFB1212": []}))
    check("zone3 W10 vs ebb 2.4 no overlap flag", "vs max ebb" not in c["limit"], c["limit"])
    c = g("central", hrs(15, dr=270), ctx(cur={"SFB1201": gate(3.2, t_in), "SFB1212": []}))
    check("zone3 W15 vs ebb 3.2 NO-GO", c["grade"] == "NO-GO", c["limit"])
    c = g("sanpablo", hrs(10, dr=270), ctx(cur={"SFB1312": gate(2.0, t_in)}))
    check("zone2 W10 vs ebb 2.0 CAUTION", c["grade"] == "CAUTION", c["limit"])
    c = g("sanpablo", hrs(10, dr=90), ctx(cur={"SFB1312": gate(2.0, t_in)}))
    check("zone2 easterly vs ebb: GO", c["grade"] == "GO", c["limit"])
    # alerts, fog
    al = [{"event": "Small Craft Advisory", "start": d.replace(hour=3), "end": d.replace(hour=9),
           "source": "alert test"}]
    check("SCA before window ignored", g("sanpablo", hrs(5), ctx(alerts={"sanpablo": al}))["grade"] == "GO")
    check("SCA in window NO-GO", g("sanpablo", hrs(5), ctx(alerts={"sanpablo": al}), a=d.replace(hour=7),
                                    b=d.replace(hour=12))["grade"] == "NO-GO")
    fg = [{"start": d.replace(hour=6), "end": d.replace(hour=12), "text": "Areas of dense fog", "src": "test"}]
    am = (d.replace(hour=7), d.replace(hour=12))
    check("fog zone4 NO-GO", g("outside", hrs(5, start=7), ctx(fog={"outside": fg}), *am)["grade"] == "NO-GO")
    check("fog zone2 CAUTION", g("sanpablo", hrs(5, start=7), ctx(fog={"sanpablo": fg}), *am)["grade"] == "CAUTION")
    check("fog tomales CAUTION", g("tomales", hrs(5, start=7), ctx(fog={"tomales": fg}), *am)["grade"] == "CAUTION")
    # missing inputs
    c = g("sanpablo", hrs(5), ctx(cur={"SFB1312": None}))
    check("missing currents UNCHECKED", c["grade"] == "UNCHECKED" and "SFB1312" in c["limit"], c["limit"])
    bad = hrs(5)
    bad[0]["nws_missing"] = True
    c = g("tomales", bad, ctx(nws_state={"PZZ540": "NWS PZZ540 stale (issued Thu 20:40)"}))
    check("stale NWS UNCHECKED", c["grade"] == "UNCHECKED" and "stale" in c["limit"], c["limit"])
    c = g("sanpablo", hrs(5), ctx(cur={"SFB1312": None}, alerts={"sanpablo": al}), a=d.replace(hour=7),
          b=d.replace(hour=12))
    check("NO-GO survives missing input", c["grade"] == "NO-GO")

    # parsing
    sample = """FZUS56 KMTR 110440
CWFMTR
PZZ530-111715
San Pablo Bay, Suisun Bay
840 PM PST Thu Dec 10 2026
SMALL CRAFT ADVISORY IN EFFECT FROM 3 AM PST FRIDAY THROUGH
FRIDAY MORNING
TONIGHT
W wind 5 to 10 kt, becoming NW 10 to 15 kt after
midnight. Patchy dense fog late.
FRI
N wind 15 to 20 kt, becoming NW 20 to 25 kt in the
afternoon. Seas 7 to 10 ft. Wave Detail: NW 9 ft at 14 seconds and S 2 ft at 6 seconds.
Areas of dense fog in the morning.
FRI NIGHT
Light and variable winds.
..SAN FRANCISCO BAR/FOURFATHOM BANK FORECAST..
IN THE DEEP WATER CHANNEL...Mixed seas of 8 to 10 ft at 15
seconds.
ACROSS THE BAR...Maximum ebb current of
1.0 kt at 06:13 AM Friday and 2.9 kt at 05:13 PM Friday.
PZZ560-111715
"""
    zs, bar_, prod = parse_nws_text(sample, ["PZZ530"], cfg["nws"])
    z = zs["PZZ530"]
    check("issued parsed", z["issued"] == datetime(2026, 12, 10, 20, 40), str(z["issued"]))
    check("three periods", [p["name"] for p in z["periods"]] == ["TONIGHT", "FRI", "FRI NIGHT"],
          str([p["name"] for p in z["periods"]]))
    check("SCA headline", z["headlines"] and z["headlines"][0].startswith("SMALL CRAFT"), str(z["headlines"]))
    s, p = nws_hour(z["periods"], datetime(2026, 12, 10, 22))
    check("tonight 22:00 W 5-10", s and (s["lo"], s["hi"], s["dir"]) == (5, 10, 270), str(s))
    s, p = nws_hour(z["periods"], datetime(2026, 12, 11, 2))
    check("after midnight NW 10-15", s and (s["lo"], s["hi"], s["dir"]) == (10, 15, 315), str(s))
    s, p = nws_hour(z["periods"], datetime(2026, 12, 11, 9))
    check("FRI 09:00 N 15-20", s and s["hi"] == 20 and s["dir"] == 0, str(s))
    s, p = nws_hour(z["periods"], datetime(2026, 12, 11, 14))
    check("FRI 14:00 NW 20-25", s and s["hi"] == 25 and s["dir"] == 315, str(s))
    check("seas parsed", z["periods"][1]["seas"] == (7, 10), str(z["periods"][1]["seas"]))
    check("wave detail parsed", z["periods"][1]["comps"] == [("NW", 9, 14), ("S", 2, 6)], str(z["periods"][1]["comps"]))
    fp = z["periods"][1]["fog"]
    check("fog morning window", fp and fp[0]["start"].hour == 6 and fp[0]["end"].hour == 12, str(fp))
    check("patchy fog late counted", z["periods"][0]["fog"] and z["periods"][0]["fog"][0]["start"].hour >= 2,
          str(z["periods"][0]["fog"]))
    s, p = nws_hour(z["periods"], datetime(2026, 12, 11, 20))
    check("light and variable", s and s["hi"] == cfg["nws"]["light_variable_hi_kt"] and s["dir"] is None, str(s))
    check("bar parsed", bar_ and bar_["seas_hi"] == 10 and bar_["period"] == 15 and len(bar_["ebbs"]) == 2
          and bar_["ebbs"][1] == (datetime(2026, 12, 11, 17, 13), 2.9), str(bar_))
    hw = headline_windows(z["headlines"], z["issued"])
    check("headline fallback window", hw and hw[0]["start"] == datetime(2026, 12, 11, 3), str(hw))
    # maths
    check("westerly 225", is_westerly(225, cfg) and is_westerly(315, cfg))
    check("not westerly 224/316", not is_westerly(224, cfg) and not is_westerly(316, cfg))
    ev = [(d.replace(hour=6), 0.0, "slack"), (d.replace(hour=9), -2.0, "ebb"), (d.replace(hour=12), 0.0, "slack")]
    check("current midpoint", abs(current_at(ev, d.replace(hour=7, minute=30)) + 1.0) < 1e-6)
    check("current extreme", abs(current_at(ev, d.replace(hour=9)) + 2.0) < 1e-6)
    sr, ss = sun_times(date(2026, 12, 11), 37.8, -122.5, tz)
    check("sunrise ~07:1x", sr.hour == 7 and 10 <= sr.minute <= 24, hm(sr))
    check("sunset ~16:5x", ss.hour == 16 and 45 <= ss.minute <= 59, hm(ss))
    sr, ss = sun_times(date(2026, 6, 21), 37.8, -122.5, tz)
    check("june sunrise ~05:48", sr.hour == 5 and 40 <= sr.minute <= 56, hm(sr))

    print(f"selftest: {n[0] - len(fails)}/{n[0]} passed")
    for f in fails:
        print(f)
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true", help="run offline grading tests")
    ap.add_argument("--out", default=str(HERE / "latest.json"), help="output JSON path")
    ap.add_argument("--config", default=str(HERE / "config.json"), help="config path")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    cfg = load_config(a.config)
    res = run(cfg, a.out)
    print(summary(res))
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
