"""Low-precision astronomy for event timing.

Sun: Astronomical Almanac low-precision formulas. Moon: main terms of Meeus, "Astronomical Algorithms" (2nd ed.)
ch. 47. Eclipses: Meeus ch. 54 (time, type and gamma); a solar eclipse as seen from home from the full ch. 47 Moon. Planets: Keplerian
elements of E. M. Standish, "Keplerian Elements for Approximate Positions of the Major Planets" (NASA/JPL, valid
1800–2050). Meteor showers: IMO working list. Positions are good to a fraction of a degree and times to minutes,
which is enough to say when to look, not for precise work.
"""

from __future__ import annotations

import math

RAD = math.pi / 180
DEG = 180 / math.pi
TT_UTC = 69.2  # seconds, around 2025–2030


def wrap360(x: float) -> float:
    return x % 360


def wrap180(x: float) -> float:
    return (x + 180) % 360 - 180


def days(ms: float) -> float:
    """Days from J2000.0 for a Unix time in milliseconds."""
    return ms / 864e5 + 2440587.5 - 2451545.0


def ms_of(d: float) -> float:
    return (d + 2451545.0 - 2440587.5) * 864e5


def gmst(d: float) -> float:
    return wrap360(280.46061837 + 360.98564736629 * d)


def obliq(d: float) -> float:
    return (23.439 - 3.6e-7 * d) * RAD


def sun_pos(d: float) -> dict:
    g = wrap360(357.529 + 0.98560028 * d) * RAD
    q = 280.459 + 0.98564736 * d
    lon = wrap360(q + 1.915 * math.sin(g) + 0.02 * math.sin(2 * g))
    e, l = obliq(d), lon * RAD
    dist = 1.00014 - 0.01671 * math.cos(g) - 0.00014 * math.cos(2 * g)
    return {
        "lon": lon,
        "dist": dist * 149597870.7,
        "ra": wrap360(math.atan2(math.cos(e) * math.sin(l), math.cos(l)) * DEG),
        "dec": math.asin(math.sin(e) * math.sin(l)) * DEG,
    }


def moon_pos(d: float) -> dict:
    L = 218.316 + 13.176396 * d
    M = (134.963 + 13.064993 * d) * RAD
    F = (93.272 + 13.22935 * d) * RAD
    D = (297.85 + 12.190749 * d) * RAD
    Ms = (357.529 + 0.98560028 * d) * RAD
    lon = wrap360(L + 6.289 * math.sin(M) + 1.274 * math.sin(2 * D - M) + 0.658 * math.sin(2 * D) + 0.214 * math.sin(2 * M) - 0.186 * math.sin(Ms) - 0.114 * math.sin(2 * F))
    lat = 5.128 * math.sin(F) + 0.281 * math.sin(M + F) + 0.278 * math.sin(M - F) + 0.173 * math.sin(2 * D - F)
    dist = 385001 - 20905 * math.cos(M) - 3699 * math.cos(2 * D - M) - 2956 * math.cos(2 * D)
    e, l, b = obliq(d), lon * RAD, lat * RAD
    ra = wrap360(math.atan2(math.sin(l) * math.cos(e) - math.tan(b) * math.sin(e), math.cos(l)) * DEG)
    dec = math.asin(math.sin(b) * math.cos(e) + math.cos(b) * math.sin(e) * math.sin(l)) * DEG
    return {"lon": lon, "lat": lat, "dist": dist, "ra": ra, "dec": dec}


def altitude(d: float, lat: float, lon: float, p: dict) -> float:
    """Altitude in degrees of a body with right ascension and declination p (degrees), geocentric, no refraction."""
    H = (gmst(d) + lon - p["ra"]) * RAD
    f, de = lat * RAD, p["dec"] * RAD
    return math.asin(math.sin(f) * math.sin(de) + math.cos(f) * math.cos(de) * math.cos(H)) * DEG


def alt_az(d: float, lat: float, lon: float, p: dict) -> tuple[float, float]:
    H = (gmst(d) + lon - p["ra"]) * RAD
    f, de = lat * RAD, p["dec"] * RAD
    alt = math.asin(math.sin(f) * math.sin(de) + math.cos(f) * math.cos(de) * math.cos(H))
    az = math.atan2(-math.sin(H) * math.cos(de), math.cos(f) * math.sin(de) - math.sin(f) * math.cos(de) * math.cos(H))
    return alt * DEG, wrap360(az * DEG)


def sun_elevation(ms: float, lat: float, lon: float) -> float:
    d = days(ms)
    return altitude(d, lat, lon, sun_pos(d))


def elongation(d: float) -> float:
    return wrap360(moon_pos(d)["lon"] - sun_pos(d)["lon"])


def moon_illumination(ms: float) -> float:
    """Lit fraction of the Moon's disc, 0..1."""
    return (1 - math.cos(elongation(days(ms)) * RAD)) / 2


def _bisect(f, lo: float, hi: float, n: int = 30) -> float:
    for _ in range(n):
        m = (lo + hi) / 2
        if f(m) < 0:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def next_phase(ms: float, target: float) -> float | None:
    """Next time the Moon–Sun elongation reaches target degrees (0 new, 90 first quarter, 180 full, 270 last quarter)."""
    def f(t):
        return wrap180(elongation(days(t)) - target)

    t, a = ms, f(ms)
    for _ in range(31 * 4):
        t1 = t + 6 * 36e5
        b = f(t1)
        if a < 0 <= b and b - a < 90:
            return _bisect(f, t, t1)
        t, a = t1, b
    return None


def sun_lon_time(ms: float, lam: float) -> float | None:
    """First time after ms when the Sun's ecliptic longitude reaches lam degrees; good to a few hours."""
    def f(t):
        return wrap180(sun_pos(days(t))["lon"] - lam)

    t, step = ms, 864e5
    for _ in range(400):
        a, b = f(t), f(t + step)
        if a < 0 <= b:
            return _bisect(f, t, t + step)
        t += step
    return None


def eclipse_at(k: float) -> dict | None:
    """Eclipse at lunation k (integer: new Moon, +0.5: full Moon), Meeus ch. 54. None when there is none."""
    T = k / 1236.85

    def r(x):
        return wrap360(x) * RAD

    jde = 2451550.09766 + 29.530588861 * k + 0.00015437 * T * T - 1.5e-7 * T**3 + 7.3e-10 * T**4
    M = r(2.5534 + 29.1053567 * k - 0.0000014 * T * T - 1.1e-7 * T**3)
    Mp = r(201.5643 + 385.81693528 * k + 0.0107582 * T * T + 0.00001238 * T**3 - 5.8e-8 * T**4)
    F = r(160.7108 + 390.67050284 * k - 0.0016118 * T * T - 0.00000227 * T**3 + 1.1e-8 * T**4)
    Om = r(124.7746 - 1.56375588 * k + 0.0020672 * T * T + 0.00000215 * T**3)
    if abs(math.sin(F)) > 0.36:
        return None
    E = 1 - 0.002516 * T - 0.0000074 * T * T
    F1 = F - 0.02665 * RAD * math.sin(Om)
    A1 = r(299.77 + 0.107408 * k - 0.009173 * T * T)
    S, C = math.sin, math.cos
    solar = abs(k % 1) < 0.25
    jde += (
        (-0.4075 * S(Mp) + 0.1721 * E * S(M) if solar else -0.4065 * S(Mp) + 0.1727 * E * S(M))
        + 0.0161 * S(2 * Mp) - 0.0097 * S(2 * F1) + 0.0073 * E * S(Mp - M) - 0.005 * E * S(Mp + M)
        - 0.0023 * S(Mp - 2 * F1) + 0.0021 * E * S(2 * M) + 0.0012 * S(Mp + 2 * F1) + 0.0006 * E * S(2 * Mp + M)
        - 0.0004 * S(3 * Mp) - 0.0003 * E * S(M + 2 * F1) + 0.0003 * S(A1) - 0.0002 * E * S(M - 2 * F1)
        - 0.0002 * E * S(2 * Mp - M) - 0.0002 * S(Om)
    )
    P = 0.207 * E * S(M) + 0.0024 * E * S(2 * M) - 0.0392 * S(Mp) + 0.0116 * S(2 * Mp) - 0.0073 * E * S(Mp + M) + 0.0067 * E * S(Mp - M) + 0.0118 * S(2 * F1)
    Q = 5.2207 - 0.0048 * E * C(M) + 0.002 * E * C(2 * M) - 0.3299 * C(Mp) - 0.006 * E * C(Mp + M) + 0.0041 * E * C(Mp - M)
    W = abs(C(F1))
    g = (P * C(F1) + Q * S(F1)) * (1 - 0.0048 * W)
    u = 0.0059 + 0.0046 * E * C(M) - 0.0182 * C(Mp) + 0.0004 * C(2 * Mp) - 0.0005 * C(M + Mp)
    t = (jde - 2440587.5) * 864e5 - TT_UTC * 1000
    ag = abs(g)
    if solar:
        if ag > 1.5433 + u:
            return None
        if ag > 0.9972:
            kind = "partial"
        elif u < 0:
            kind = "total"
        elif u > 0.0047:
            kind = "annular"
        else:
            kind = "hybrid" if u < 0.00464 * math.sqrt(1 - g * g) else "annular"
        return {"kind": "solar", "type": kind, "t": t, "gamma": g}
    pen = (1.5573 + u - ag) / 0.545
    umb = (1.0128 - u - ag) / 0.545
    if pen <= 0:
        return None
    kind = "total" if umb >= 1 else "partial" if umb > 0 else "penumbral"
    # semi-durations in minutes of the partial and total phases (Meeus ch. 54)
    n = 0.5458 + 0.04 * C(Mp)
    p_ = 1.0128 - u
    tt = 0.4678 - u
    half_partial = 60 / n * math.sqrt(max(0.0, p_ * p_ - g * g)) if umb > 0 else 0.0
    half_total = 60 / n * math.sqrt(max(0.0, tt * tt - g * g)) if umb >= 1 else 0.0
    h_ = 1.5573 + u
    half_pen = 60 / n * math.sqrt(max(0.0, h_ * h_ - g * g))
    return {"kind": "lunar", "type": kind, "t": t, "gamma": g, "mag": umb if umb > 0 else pen,
            "half_pen": half_pen, "half_partial": half_partial, "half_total": half_total}


def eclipses(ms: float, until: float) -> list[dict]:
    out = []
    k = math.floor((ms / 864e5 + 2440587.5 - 2451550.09766) / 29.530588861 * 2) / 2 - 0.5
    while True:
        e = eclipse_at(k)
        if e and e["t"] > until:
            break
        if e and e["t"] > ms - 3 * 36e5:
            out.append(e)
        k += 0.5
        if k > 1e5:
            break
    return out


def lunar_eclipse_visible(e: dict, lat: float, lon: float) -> dict:
    """Moon altitude at the middle and whether any umbral part (or the penumbral, if no umbra) is above the horizon."""
    half = e["half_partial"] or e["half_pen"]
    alts = []
    for f in (-1, -0.5, 0, 0.5, 1):
        t = e["t"] + f * half * 6e4
        d = days(t)
        alts.append(altitude(d, lat, lon, moon_pos(d)))
    return {"moon_altitude": round(alts[2], 1), "visible": max(alts) > 0}


# ------------------------------------------------------------------ local circumstances of a solar eclipse
# The Moon from all of Meeus ch. 47 (tables 47.A and 47.B, about 10″), the Sun from the Almanac formula, the observer on the
# WGS84 ellipsoid. Checked against JPL Horizons (Sun–Moon separation within 2″) and the 2027-08-02 eclipse (6 min 25 s of
# totality at Luxor; published 6 min 23 s). Same method as the card.
M47A = (  # D, M, M', F, Σl, Σr
    (0, 0, 1, 0, 6288774, -20905355), (2, 0, -1, 0, 1274027, -3699111), (2, 0, 0, 0, 658314, -2955968), (0, 0, 2, 0, 213618, -569925), (0, 1, 0, 0, -185116, 48888),
    (0, 0, 0, 2, -114332, -3149), (2, 0, -2, 0, 58793, 246158), (2, -1, -1, 0, 57066, -152138), (2, 0, 1, 0, 53322, -170733), (2, -1, 0, 0, 45758, -204586),
    (0, 1, -1, 0, -40923, -129620), (1, 0, 0, 0, -34720, 108743), (0, 1, 1, 0, -30383, 104755), (2, 0, 0, -2, 15327, 10321), (0, 0, 1, 2, -12528, 0),
    (0, 0, 1, -2, 10980, 79661), (4, 0, -1, 0, 10675, -34782), (0, 0, 3, 0, 10034, -23210), (4, 0, -2, 0, 8548, -21636), (2, 1, -1, 0, -7888, 24208),
    (2, 1, 0, 0, -6766, 30824), (1, 0, -1, 0, -5163, -8379), (1, 1, 0, 0, 4987, -16675), (2, -1, 1, 0, 4036, -12831), (2, 0, 2, 0, 3994, -10445),
    (4, 0, 0, 0, 3861, -11650), (2, 0, -3, 0, 3665, 14403), (0, 1, -2, 0, -2689, -7003), (2, 0, -1, 2, -2602, 0), (2, -1, -2, 0, 2390, 10056),
    (1, 0, 1, 0, -2348, 6322), (2, -2, 0, 0, 2236, -9884), (0, 1, 2, 0, -2120, 5751), (0, 2, 0, 0, -2069, 0), (2, -2, -1, 0, 2048, -4950),
    (2, 0, 1, -2, -1773, 4130), (2, 0, 0, 2, -1595, 0), (4, -1, -1, 0, 1215, -3958), (0, 0, 2, 2, -1110, 0), (3, 0, -1, 0, -892, 3258),
    (2, 1, 1, 0, -810, 2616), (4, -1, -2, 0, 759, -1897), (0, 2, -1, 0, -713, -2117), (2, 2, -1, 0, -700, 2354), (2, 1, -2, 0, 691, 0),
    (2, -1, 0, -2, 596, 0), (4, 0, 1, 0, 549, -1423), (0, 0, 4, 0, 537, -1117), (4, -1, 0, 0, 520, -1571), (1, 0, -2, 0, -487, -1739),
    (2, 1, 0, -2, -399, 0), (0, 0, 2, -2, -381, -4421), (1, 1, 1, 0, 351, 0), (3, 0, -2, 0, -340, 0), (4, 0, -3, 0, 330, 0),
    (2, -1, 2, 0, 327, 0), (0, 2, 1, 0, -323, 1165), (1, 1, -1, 0, 299, 0), (2, 0, 3, 0, 294, 0), (2, 0, -1, -2, 0, 8752),
)
M47B = (  # D, M, M', F, Σb
    (0, 0, 0, 1, 5128122), (0, 0, 1, 1, 280602), (0, 0, 1, -1, 277693), (2, 0, 0, -1, 173237), (2, 0, -1, 1, 55413),
    (2, 0, -1, -1, 46271), (2, 0, 0, 1, 32573), (0, 0, 2, 1, 17198), (2, 0, 1, -1, 9266), (0, 0, 2, -1, 8822),
    (2, -1, 0, -1, 8216), (2, 0, -2, -1, 4324), (2, 0, 1, 1, 4200), (2, 1, 0, -1, -3359), (2, -1, -1, 1, 2463),
    (2, -1, 0, 1, 2211), (2, -1, -1, -1, 2065), (0, 1, -1, -1, -1870), (4, 0, -1, -1, 1828), (0, 1, 0, 1, -1794),
    (0, 0, 0, 3, -1749), (0, 1, -1, 1, -1565), (1, 0, 0, 1, -1491), (0, 1, 1, 1, -1475), (0, 1, 1, -1, -1410),
    (0, 1, 0, -1, -1344), (1, 0, 0, -1, -1335), (0, 0, 3, 1, 1107), (4, 0, 0, -1, 1021), (4, 0, -1, 1, 833),
    (0, 0, 1, -3, 777), (4, 0, -2, 1, 671), (2, 0, 0, -3, 607), (2, 0, 2, -1, 596), (2, -1, 1, -1, 491),
    (2, 0, -2, 1, -451), (0, 0, 3, -1, 439), (2, 0, 2, 1, 422), (2, 0, -3, -1, 421), (2, 1, -1, 1, -366),
    (2, 1, 0, 1, -351), (4, 0, 0, 1, 331), (2, -1, 1, 1, 315), (2, -2, 0, -1, 302), (0, 0, 1, 3, -283),
    (2, 1, 1, -1, -229), (1, 1, 0, -1, 223), (1, 1, 0, 1, 223), (0, 1, -2, -1, -220), (2, 1, -1, -1, -220),
    (1, 0, 1, 1, -185), (2, -1, -2, -1, 181), (0, 1, 2, 1, -177), (4, 0, -2, -1, 176), (4, -1, -1, -1, 166),
    (1, 0, 1, -1, -164), (4, 0, 1, -1, 132), (1, 0, -1, -1, -119), (4, -1, 0, -1, 115), (2, -2, 0, 1, 107),
)


def moon_hi(d: float) -> dict:
    """Geocentric Moon at d (TT days from J2000): RA/Dec of date (mean obliquity, no nutation), distance in km."""
    T = d / 36525
    r = lambda x: wrap360(x) * RAD  # noqa: E731
    Lp = 218.3164477 + 481267.88123421 * T - 0.0015786 * T * T + T ** 3 / 538841 - T ** 4 / 65194000
    D = r(297.8501921 + 445267.1114034 * T - 0.0018819 * T * T + T ** 3 / 545868 - T ** 4 / 113065000)
    M = r(357.5291092 + 35999.0502909 * T - 0.0001536 * T * T + T ** 3 / 24490000)
    Mp = r(134.9633964 + 477198.8675055 * T + 0.0087414 * T * T + T ** 3 / 69699 - T ** 4 / 14712000)
    F = r(93.272095 + 483202.0175233 * T - 0.0036539 * T * T - T ** 3 / 3526000 + T ** 4 / 863310000)
    A1, A2, A3 = r(119.75 + 131.849 * T), r(53.09 + 479264.29 * T), r(313.45 + 481266.484 * T)
    E, L = 1 - 0.002516 * T - 0.0000074 * T * T, r(Lp)
    sl = sr = sb = 0.0
    for a, b, c, f, cl, cr in M47A:
        k = E if abs(b) == 1 else E * E if abs(b) == 2 else 1
        x = a * D + b * M + c * Mp + f * F
        sl += cl * k * math.sin(x)
        sr += cr * k * math.cos(x)
    for a, b, c, f, cb in M47B:
        k = E if abs(b) == 1 else E * E if abs(b) == 2 else 1
        sb += cb * k * math.sin(a * D + b * M + c * Mp + f * F)
    sl += 3958 * math.sin(A1) + 1962 * math.sin(L - F) + 318 * math.sin(A2)
    sb += -2235 * math.sin(L) + 382 * math.sin(A3) + 175 * math.sin(A1 - F) + 175 * math.sin(A1 + F) + 127 * math.sin(L - Mp) - 115 * math.sin(L + Mp)
    lon, lat, e = wrap360(Lp + sl / 1e6) * RAD, sb / 1e6 * RAD, (23.4392911 - 0.0130042 * T) * RAD
    ra = wrap360(math.atan2(math.sin(lon) * math.cos(e) - math.tan(lat) * math.sin(e), math.cos(lon)) * DEG)
    dec = math.asin(math.sin(lat) * math.cos(e) + math.cos(lat) * math.sin(e) * math.sin(lon)) * DEG
    return {"ra": ra, "dec": dec, "dist": 385000.56 + sr / 1000}


def _ll2v(lat: float, lon: float) -> list[float]:
    a, b = lat * RAD, lon * RAD
    return [math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)]


def obscuration(rs: float, rm: float, sep: float) -> float:
    """Covered fraction of the Sun's disc: circles of radii rs (Sun) and rm (Moon) with centres sep apart."""
    if sep >= rs + rm:
        return 0.0
    if sep <= abs(rm - rs):
        return 1.0 if rm >= rs else rm * rm / (rs * rs)
    a = math.acos(max(-1.0, min(1.0, (sep * sep + rs * rs - rm * rm) / (2 * sep * rs))))
    b = math.acos(max(-1.0, min(1.0, (sep * sep + rm * rm - rs * rs) / (2 * sep * rm))))
    return (rs * rs * (a - math.sin(2 * a) / 2) + rm * rm * (b - math.sin(2 * b) / 2)) / (math.pi * rs * rs)


def solar_local(t0: float, lat: float, lon: float) -> dict | None:
    """What a place sees of the solar eclipse whose greatest phase is at t0 (ms): the partial phase with the Sun up, its
    greatest moment, magnitude and covered fraction of the Sun, and whether it is total or annular there. None: nothing."""
    f = lat * RAD
    s0 = math.sin(f)
    n = 6378.137 / math.sqrt(1 - 0.00669438 * s0 * s0)
    obs = [n * math.cos(f) * math.cos(lon * RAD), n * math.cos(f) * math.sin(lon * RAD), n * 0.99330562 * s0]
    up = _ll2v(lat, lon)

    def at(t: float) -> dict:
        d = days(t)
        s, m, g = sun_pos(d), moon_hi(d + TT_UTC / 86400), gmst(d)
        sv = [c * s["dist"] - o for c, o in zip(_ll2v(s["dec"], s["ra"] - g), obs)]
        mv = [c * m["dist"] - o for c, o in zip(_ll2v(m["dec"], m["ra"] - g), obs)]
        ls, lm = math.hypot(*sv), math.hypot(*mv)
        sep = math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(sv, mv)) / ls / lm)))
        rs, rm = math.asin(696000 / ls), math.asin(1737.4 / lm)
        return {"sep": sep, "rs": rs, "rm": rm, "alt": math.asin(sum(a * b for a, b in zip(sv, up)) / ls) * DEG, "mag": (rs + rm - sep) / (2 * rs), "t": t}

    best = start = end = None
    t = t0 - 4 * 36e5
    while t <= t0 + 4 * 36e5:
        c = at(t)
        if c["alt"] >= -0.5 and c["mag"] > 0:
            start = start or t
            end = t
            if best is None or c["mag"] > best["mag"]:
                best = c
        t += 60e3
    if best is None:
        return None
    h = 30e3
    while h >= 1e3:  # refine the greatest phase
        for tt in (best["t"] - h, best["t"] + h):
            c = at(tt)
            if c["alt"] >= -0.5 and c["mag"] > best["mag"]:
                best = c
        h /= 2
    kind = ("total" if best["rm"] > best["rs"] else "annular") if best["sep"] < abs(best["rm"] - best["rs"]) else "partial"
    return {"local_max": best["t"], "local_start": start, "local_end": end, "local_magnitude": round(best["mag"], 3),
            "local_obscuration": round(obscuration(best["rs"], best["rm"], best["sep"]), 4), "sun_altitude": round(best["alt"], 1), "local_type": kind}


# name, peak solar longitude (J2000), zenithal hourly rate, radiant right ascension and declination
METEORS = [
    ("Quadrantids", 283.15, 80, 230, 49), ("Lyrids", 32.32, 18, 271, 34), ("Eta Aquariids", 45.5, 50, 338, -1),
    ("Southern Delta Aquariids", 127, 25, 340, -16), ("Perseids", 140.0, 100, 48, 58), ("Draconids", 195.4, 10, 262, 54),
    ("Orionids", 208, 20, 95, 16), ("Leonids", 235.27, 15, 152, 22), ("Geminids", 262.2, 150, 112, 33), ("Ursids", 270.7, 10, 217, 76),
]


def meteor_peaks(ms: float, until: float) -> list[dict]:
    out = []
    for name, lam, zhr, ra, dec in METEORS:
        t = ms - 864e5
        while True:
            p = sun_lon_time(t, lam)
            if p is None or p > until:
                break
            if p > ms - 864e5:
                out.append({"name": name, "t": p, "zhr": zhr, "ra": ra, "dec": dec})
            t = p + 300 * 864e5
    return sorted(out, key=lambda x: x["t"])


def radiant_best(m: dict, lat: float, lon: float) -> dict:
    """Highest radiant altitude while the Sun is below −12° in the night around the peak."""
    best, best_t = -90.0, None
    t = m["t"] - 12 * 36e5
    while t < m["t"] + 12 * 36e5:
        d = days(t)
        if altitude(d, lat, lon, sun_pos(d)) < -12:
            a = altitude(d, lat, lon, {"ra": m["ra"], "dec": m["dec"]})
            if a > best:
                best, best_t = a, t
        t += 15 * 6e4
    return {"radiant_altitude": round(best, 0) if best_t else None, "best_time": best_t}


def seasons(ms: float, until: float) -> list[dict]:
    out = []
    t = ms
    while True:
        best = None
        for lam in (0, 90, 180, 270):
            p = sun_lon_time(t, lam)
            if p is not None and (best is None or p < best[1]):
                best = (lam, p)
        if best is None or best[1] > until:
            break
        out.append({"lam": best[0], "t": best[1]})
        t = best[1] + 864e5
    return out


def moon_phases(ms: float, until: float, targets=(0, 180)) -> list[dict]:
    out = []
    for target in targets:
        t = ms
        while True:
            p = next_phase(t, target)
            if p is None or p > until:
                break
            out.append({"phase": target, "t": p})
            t = p + 864e5
    return sorted(out, key=lambda x: x["t"])


# Keplerian elements and rates per Julian century: a [AU], e, I, L, longitude of perihelion, node [deg]
PLANETS = {
    "earth": ([1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0], [0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0]),
    "mars": ([1.52371034, 0.0933941, 1.84969142, -4.55343205, -23.94362959, 49.55953891], [0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343]),
    "jupiter": ([5.202887, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909], [-0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106]),
    "saturn": ([9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448], [-0.0012506, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794]),
}


def planet_xyz(name: str, d: float) -> list[float]:
    el, rate = PLANETS[name]
    T = d / 36525
    a, e, I, L, w, O = (x + rate[i] * T for i, x in enumerate(el))
    om, M, Ir, Or = (w - O) * RAD, wrap180(L - w) * RAD, I * RAD, O * RAD
    E = M + e * math.sin(M)
    for _ in range(10):
        E -= (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
    xp, yp = a * (math.cos(E) - e), a * math.sqrt(1 - e * e) * math.sin(E)
    co, so, cO, sO, cI, sI = math.cos(om), math.sin(om), math.cos(Or), math.sin(Or), math.cos(Ir), math.sin(Ir)
    return [
        (co * cO - so * sO * cI) * xp + (-so * cO - co * sO * cI) * yp,
        (co * sO + so * cO * cI) * xp + (-so * sO + co * cO * cI) * yp,
        so * sI * xp + co * sI * yp,
    ]


def planet_dec(name: str, t: float) -> float:
    """Geocentric declination of a planet at t (ms), degrees."""
    d = days(t)
    p, e = planet_xyz(name, d), planet_xyz("earth", d)
    g = [p[i] - e[i] for i in range(3)]
    ob = obliq(d)
    return math.asin((g[1] * math.sin(ob) + g[2] * math.cos(ob)) / math.sqrt(sum(x * x for x in g))) * DEG


def oppositions(ms: float, until: float) -> list[dict]:
    """Oppositions of Mars, Jupiter and Saturn: the planet's geocentric longitude 180° from the Sun."""
    out = []
    for name in ("mars", "jupiter", "saturn"):
        def el(t, name=name):
            d = days(t)
            p, e = planet_xyz(name, d), planet_xyz("earth", d)
            g = [p[i] - e[i] for i in range(3)]
            return wrap180(math.atan2(g[1], g[0]) * DEG - sun_pos(d)["lon"] - 180), math.sqrt(sum(x * x for x in g))

        t = ms
        a = el(t)[0]
        while t < until:
            b = el(t + 864e5)[0]
            if a > 0 >= b and a - b < 90:
                tt = t + 864e5 * a / (a - b)
                out.append({"planet": name, "t": tt, "dist_au": round(el(tt)[1], 3)})
            a = b
            t += 864e5
    return sorted(out, key=lambda x: x["t"])
