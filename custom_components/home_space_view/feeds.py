"""Parsers for the public feeds. Plain functions of decoded JSON, so they can be tested without Home Assistant."""

from __future__ import annotations

from datetime import datetime, timezone
import math

FLARE_ORDER = {"A": 0, "B": 1, "C": 2, "M": 3, "X": 4}


def utc(s: str | None) -> datetime | None:
    """SWPC and DONKI times come with or without a Z and seconds."""
    if not s or s == "Unk":
        return None
    s = s.strip().replace("Z", "")
    if len(s) == 16:
        s += ":00"
    try:
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def flare_value(cls: str | None) -> float:
    """Flare class as a number: C1.0 = 2.1, M5.2 = 3.52, X1.0 = 4.1, X12 = 5.2. Unknown is −1."""
    if not cls or cls[0] not in FLARE_ORDER:
        return -1.0
    try:
        mag = float(cls[1:] or 1)
    except ValueError:
        mag = 1.0
    return FLARE_ORDER[cls[0]] + mag / 10


def parse_kp_1m(rows: list) -> dict | None:
    rows = [r for r in rows or [] if r.get("estimated_kp") is not None]
    if not rows:
        return None
    last = rows[-1]
    return {"kp": round(float(last["estimated_kp"]), 2), "time": utc(last["time_tag"])}


def parse_kp_3h(rows: list) -> dict | None:
    if not rows:
        return None
    last = rows[-1]
    if isinstance(last, list):  # the older array-of-arrays layout
        return {"kp": float(last[1]), "time": utc(last[0])}
    return {"kp": float(last["Kp"]), "time": utc(last["time_tag"])}


def parse_scales(d: dict) -> dict | None:
    if not d or "0" not in d:
        return None

    def num(x):
        try:
            return int(x)
        except (TypeError, ValueError):
            return None

    now = d["0"]
    out = {
        "g": num(now["G"]["Scale"]) or 0, "r": num(now["R"]["Scale"]) or 0, "s": num(now["S"]["Scale"]) or 0,
        "g_text": now["G"].get("Text"), "r_text": now["R"].get("Text"), "s_text": now["S"].get("Text"),
        "forecast": [],
    }
    for k in ("1", "2", "3"):
        f = d.get(k)
        if not f:
            continue
        out["forecast"].append({
            "date": f.get("DateStamp"), "g": num(f["G"].get("Scale")),
            "r_minor_prob": num(f["R"].get("MinorProb")), "r_major_prob": num(f["R"].get("MajorProb")), "s_prob": num(f["S"].get("Prob")),
        })
    return out


def parse_flare(rows: list) -> dict | None:
    if not rows:
        return None
    f = rows[-1]
    return {
        "class": f.get("max_class") or f.get("current_class"), "current_class": f.get("current_class"),
        "begin": utc(f.get("begin_time")), "max": utc(f.get("max_time")), "end": utc(f.get("end_time")),
        "flux": f.get("max_xrlong"), "time": utc(f.get("time_tag")),
    }


def parse_wind(speed: list, mag: list) -> dict:
    out = {}
    if speed:
        out["speed"] = speed[-1].get("proton_speed")
        out["time"] = utc(speed[-1].get("time_tag"))
    if mag:
        out["bz"] = mag[-1].get("bz_gsm")
        out["bt"] = mag[-1].get("bt")
    return out


def aurora_grid(d: dict) -> bytearray:
    """OVATION aurora probability (percent) on a 1° grid: index (lat + 90) * 360 + lon, lon 0..359."""
    g = bytearray(360 * 181)
    for lon, lat, v in d.get("coordinates", []):
        g[(int(lat) + 90) * 360 + int(lon) % 360] = max(0, min(100, int(v)))
    return g


def aurora_here(g: bytearray, lat: float, lon: float) -> dict:
    """Probability overhead, and a horizon estimate: the oval up to 9° poleward, weighted down with distance.

    The horizon estimate is a rule of thumb (aurora high in the poleward sky can be seen several hundred
    kilometres away), the same one the card draws; it is not an official product.
    """
    la, lo = round(lat), round(lon)
    over = g[(la + 90) * 360 + lo % 360]
    step = 1 if lat >= 0 else -1
    best = 0.0
    for k in range(10):
        a = la + step * k
        if a < -90 or a > 90:
            break
        for dl in (-3, 0, 3):
            best = max(best, g[(a + 90) * 360 + (lo + dl) % 360] * (1 - k / 11))
    return {"overhead": int(over), "horizon": int(round(best))}


def gc_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b, c, d = map(math.radians, (lat1, lon1, lat2, lon2))
    x = math.sin(a) * math.sin(c) + math.cos(a) * math.cos(c) * math.cos(b - d)
    return math.acos(max(-1.0, min(1.0, x))) * 6371.0


def parse_quakes(d: dict, lat: float, lon: float, world_min: float, near_km: float, near_min: float) -> list[dict]:
    """Earthquakes that are large anywhere or smaller but near home, newest first."""
    out = []
    for f in (d or {}).get("features", []):
        p, (qlon, qlat, depth) = f["properties"], f["geometry"]["coordinates"][:3]
        mag = p.get("mag")
        if mag is None:
            continue
        dist = gc_km(lat, lon, qlat, qlon)
        if mag >= world_min or (dist <= near_km and mag >= near_min):
            out.append({
                "id": f["id"], "magnitude": mag, "place": p.get("place"), "time": datetime.fromtimestamp(p["time"] / 1000, timezone.utc),
                "latitude": qlat, "longitude": qlon, "depth_km": depth, "distance_km": round(dist), "tsunami": bool(p.get("tsunami")),
                "alert": p.get("alert"), "url": p.get("url"),
            })
    return sorted(out, key=lambda q: q["time"], reverse=True)


def parse_cmes(rows: list, now: datetime) -> list[dict]:
    """CMEs with a WSA-Enlil arrival estimate at Earth still ahead or within the last day."""
    out = []
    for c in rows or []:
        an = c.get("cmeAnalyses") or []
        a = next((x for x in an if x.get("isMostAccurate")), an[0] if an else None)
        if not a:
            continue
        for e in a.get("enlilList") or []:
            arr = utc(e.get("estimatedShockArrivalTime"))
            if not arr or (now - arr).total_seconds() > 86400:
                continue
            out.append({
                "id": c.get("activityID"), "arrival": arr, "speed": a.get("speed"), "type": a.get("type"),
                "glancing_blow": bool(e.get("isEarthGB")), "kp_estimate": e.get("kp_90") or e.get("kp_135") or e.get("kp_180"),
                "start": utc(c.get("startTime")), "link": c.get("link"),
            })
            break
    return sorted(out, key=lambda x: x["arrival"])


LD_AU = 384400 / 149597870.7  # the Moon's mean distance in AU


def neo_size(h: float | None) -> tuple[int, int] | None:
    """Diameter range in metres from the absolute magnitude H, for albedos 0.25 (bright) to 0.05 (dark): D = 1329 km / √p · 10^(−H/5)."""
    if h is None:
        return None
    d = 1329e3 * 10 ** (-h / 5)
    return round(d / 0.25 ** 0.5), round(d / 0.05 ** 0.5)


def _bare(name: str) -> str:
    """'(2026 XP5)' -> '2026 XP5': JPL wraps a provisional designation alone in parentheses."""
    return name[1:-1] if name.startswith("(") and name.endswith(")") and name.count("(") == 1 else name


def parse_cad(d: dict) -> list[dict]:
    """JPL close-approach rows (cad.api) as dicts, earliest first."""
    f = (d or {}).get("fields") or []
    out = []
    for row in (d or {}).get("data") or []:
        r = dict(zip(f, row))
        try:
            t = datetime.strptime(r["cd"], "%Y-%b-%d %H:%M").replace(tzinfo=timezone.utc)
            au = float(r["dist"])
        except (KeyError, TypeError, ValueError):
            continue
        h = float(r["h"]) if r.get("h") not in (None, "") else None
        size = neo_size(h)
        known = float(r["diameter"]) * 1000 if r.get("diameter") not in (None, "") else None
        out.append({
            "name": _bare((r.get("fullname") or r.get("des") or "").strip()), "designation": r.get("des"), "time": t,
            "distance_ld": round(au / LD_AU, 2), "distance_km": round(au * 149597870.7), "speed_km_s": round(float(r.get("v_rel") or 0), 1),
            "h": h, "diameter_m": round(known) if known else None, "diameter_min_m": size[0] if size else None, "diameter_max_m": size[1] if size else None,
            "time_uncertainty": r.get("t_sigma_f"),
        })
    return sorted(out, key=lambda x: x["time"])


def sbdb_row(d: dict) -> list | None:
    """SBDB orbit as the card's small-body row [name, kind, a, e, i, Ω, ω, M, epoch JD, n °/d]; kind 0 asteroid, 1 comet.
    A hyperbolic orbit (e > 1) has a < 0, M = 0 at the perihelion time and n from |a|, so one formula serves both."""
    o, ob = (d or {}).get("orbit"), (d or {}).get("object")
    if not o or not ob:
        return None
    el = {e["name"]: e["value"] for e in o.get("elements", [])}
    try:
        e, a, i, om, w = (float(el[k]) for k in ("e", "a", "i", "om", "w"))
    except (KeyError, TypeError, ValueError):
        return None
    kind = 1 if str(ob.get("kind", "")).startswith("c") else 0
    name = (ob.get("fullname") or ob.get("des") or "").strip()
    name = _bare(name)
    if e < 1:
        ma, ep, n = float(el["ma"]), float(o["epoch"]), float(el["n"])
        return [name, kind, a, e, i, om, w, ma, ep, n]
    return [name, kind, a, e, i, om, w, 0.0, float(el["tp"]), 0.9856076686 / abs(a) ** 1.5]


def interstellar_name(number: str, fullname: str) -> str:
    """'1I/ʻOumuamua', '2I/Borisov', '3I/ATLAS': the IAU number and the part of the SBDB name that is a name, not a designation."""
    parts = [p.strip(" ()") for p in fullname.replace("(", "|(").split("|") if p.strip(" ()")]
    nice = next((p for p in parts if not any(ch.isdigit() for ch in p)), parts[-1] if parts else "")
    return f"{number}/{nice.replace(chr(39), 'ʻ')}"


def parse_cmes_card(rows: list) -> list[dict]:
    """Every CME of the period with a measured direction, in the short form the card draws them from (so a card with this
    integration does not ask NASA itself, and one key's hourly limit serves both)."""
    out = []
    for c in rows or []:
        an = c.get("cmeAnalyses") or []
        a = next((x for x in an if x.get("isMostAccurate")), an[0] if an else None)
        if not a or a.get("longitude") is None or a.get("latitude") is None or not a.get("speed") or not a.get("time21_5"):
            continue
        en = next((e for e in a.get("enlilList") or [] if e.get("estimatedShockArrivalTime")), None)
        out.append({
            "id": c.get("activityID"), "t": c.get("startTime"), "t21": a.get("time21_5"), "v": a.get("speed"), "lon": a.get("longitude"),
            "lat": a.get("latitude"), "ha": a.get("halfAngle") or 15, "type": a.get("type"), "src": c.get("sourceLocation") or "", "link": c.get("link"),
            "arr": en.get("estimatedShockArrivalTime") if en else None, "gb": bool(en.get("isEarthGB")) if en else False,
        })
    return out


def parse_launches(d: dict, now: datetime) -> list[dict]:
    out = []
    for r in (d or {}).get("results", []):
        net = utc(r.get("net"))
        if not net:
            continue
        name = r.get("name") or ""
        rocket, _, mission = name.partition(" | ")
        out.append({
            "id": r.get("id"), "name": name, "rocket": rocket, "mission": mission or name, "time": net,
            "window_end": utc(r.get("window_end")), "status": (r.get("status") or {}).get("abbrev"),
            "precision": (r.get("net_precision") or {}).get("abbrev"),
        })
    # only launches timed to the hour or better: the rest carry placeholder times
    return [x for x in out if (x["window_end"] or x["time"]) >= now and x["precision"] in ("SEC", "MIN", "HR", None)]
