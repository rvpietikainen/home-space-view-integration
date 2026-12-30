"""Checks of the computing modules against published values. No network, no Home Assistant needed.

Run: python3 -m pytest tests  (or python3 tests/test_offline.py)
"""

from datetime import datetime, timezone
import math
import os
import sys
import types

D = os.path.join(os.path.dirname(__file__), "..", "custom_components", "home_space_view")
pkg = types.ModuleType("hsv")
pkg.__path__ = [D]
sys.modules["hsv"] = pkg

from hsv import astro, feeds, sgp4  # noqa: E402


def ms(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() * 1000


def near(t: float, s: str, minutes: float) -> bool:
    return abs(t - ms(s)) <= minutes * 6e4


def test_eclipses():
    # NASA eclipse catalogue (Espenak): greatest eclipse in UT
    got = astro.eclipses(ms("2027-01-01T00:00"), ms("2028-12-31T23:59"))
    want = [("2027-02-06T15:59", "solar", "annular"), ("2027-02-20T23:13", "lunar", "penumbral"), ("2027-08-02T10:07", "solar", "total"),
            ("2027-08-17T07:14", "lunar", "penumbral"), ("2028-01-12T04:13", "lunar", "partial"), ("2028-01-26T15:08", "solar", "annular"),
            ("2028-07-06T18:20", "lunar", "partial"), ("2028-07-22T02:56", "solar", "total"), ("2028-12-31T16:52", "lunar", "total")]
    assert len(got) == len(want)
    for e, (t, kind, typ) in zip(got, want):
        assert e["kind"] == kind and e["type"] == typ and near(e["t"], t, 5), (e, t)


def test_seasons_and_phases():
    s = astro.seasons(ms("2027-01-01T00:00"), ms("2027-12-31T00:00"))
    for e, t in zip(s, ["2027-03-20T20:24", "2027-06-21T14:10", "2027-09-23T06:01", "2027-12-22T02:42"]):
        assert near(e["t"], t, 15), (e, t)
    p = astro.moon_phases(ms("2027-01-01T00:00"), ms("2027-01-31T00:00"))
    assert near(p[0]["t"], "2027-01-07T20:24", 30) and p[0]["phase"] == 0
    assert near(p[1]["t"], "2027-01-22T12:17", 30) and p[1]["phase"] == 180


def test_oppositions():
    o = {x["planet"]: x for x in astro.oppositions(ms("2027-01-01T00:00"), ms("2027-12-31T00:00"))}
    assert near(o["jupiter"]["t"], "2027-02-10T00:00", 2 * 1440)
    assert near(o["mars"]["t"], "2027-02-19T00:00", 2 * 1440)
    assert near(o["saturn"]["t"], "2027-10-18T00:00", 2 * 1440)


def test_solar_eclipse_from_a_place():
    # the full Meeus ch. 47 Moon reproduces his example 47.a; 2027-08-02: about 6 min 23 s of totality at Luxor, a small partial
    # eclipse in southern Finland, nothing in Lapland's far north
    assert abs(astro.moon_hi(2448724.5 - 2451545.0)["dist"] - 368409.7) < 0.1
    t0 = 1817201220000  # 2027-08-02 10:07 UTC
    lux = astro.solar_local(t0, 25.6872, 32.6396)
    assert lux["local_type"] == "total" and lux["local_obscuration"] == 1.0 and abs(lux["local_max"] - 1817201115000) < 120e3
    hel = astro.solar_local(t0, 60.17, 24.94)
    assert hel["local_type"] == "partial" and 0.06 < hel["local_obscuration"] < 0.11
    assert astro.solar_local(t0, 69.9, 27.0) is None


def test_sgp4_matches_reference():
    omm = {"OBJECT_NAME": "ISS (ZARYA)", "NORAD_CAT_ID": "25544", "EPOCH": "2026-12-29T10:36:28.315296", "MEAN_MOTION": "15.50043346",
           "ECCENTRICITY": ".0006433", "INCLINATION": "51.6327", "RA_OF_ASC_NODE": "53.6515", "ARG_OF_PERICENTER": "180.3438",
           "MEAN_ANOMALY": "179.7547", "BSTAR": ".10797E-3", "OBJECT_ID": "1998-067A", "EPHEMERIS_TYPE": "0", "CLASSIFICATION_TYPE": "U",
           "ELEMENT_SET_NO": "999", "REV_AT_EPOCH": "60202", "MEAN_MOTION_DOT": ".5721E-4", "MEAN_MOTION_DDOT": "0"}
    sat = sgp4.Satellite(omm)
    try:
        from sgp4.api import Satrec, jday
        from sgp4 import omm as OMM
    except ImportError:  # the reference library is optional
        r = sat.teme(sat.epoch)[0]
        assert 6600 < math.sqrt(sum(x * x for x in r)) < 6900
        return
    ref = Satrec()
    OMM.initialize(ref, omm)
    for h in range(0, 72, 6):
        t = sat.epoch + h * 36e5
        dt = datetime.fromtimestamp(t / 1000, timezone.utc)
        jd, fr = jday(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second + dt.microsecond / 1e6)
        _, r, _ = ref.sgp4(jd, fr)
        assert math.dist(r, sat.teme(t)[0]) < 0.01


def test_feeds():
    cme = [{"activityID": "2026-12-28T10:00:00-CME-001", "startTime": "2026-12-28T10:00Z", "sourceLocation": "N10W20", "link": "x",
            "cmeAnalyses": [{"isMostAccurate": True, "time21_5": "2026-12-28T12:00Z", "speed": 900, "longitude": -20, "latitude": 10, "halfAngle": 30, "type": "C",
                             "enlilList": [{"estimatedShockArrivalTime": "2026-12-30T14:00Z", "isEarthGB": True}]}]},
           {"activityID": "no-analysis", "startTime": "2026-12-28T11:00Z", "cmeAnalyses": []}]
    card = feeds.parse_cmes_card(cme)
    assert len(card) == 1 and card[0]["v"] == 900 and card[0]["arr"] == "2026-12-30T14:00Z" and card[0]["gb"] is True and card[0]["ha"] == 30, card
    assert feeds.flare_value("X1.0") > feeds.flare_value("M9.9") > feeds.flare_value("M1") > feeds.flare_value("C9.9")
    g = bytearray(360 * 181)
    g[(65 + 90) * 360 + 25] = 50
    a = feeds.aurora_here(g, 61.0, 25.0)
    assert a["overhead"] == 0 and 25 < a["horizon"] < 50
    assert feeds.utc("2026-12-30T09:22Z") == datetime(2026, 12, 30, 9, 22, tzinfo=timezone.utc)



def test_close_approaches_and_orbits():
    cad = {"fields": ["des", "orbit_id", "jd", "cd", "dist", "dist_min", "dist_max", "v_rel", "v_inf", "t_sigma_f", "h", "diameter", "diameter_sigma", "fullname"],
           "data": [["99942", "220", "2462240.4", "2029-Apr-13 21:46", "0.000254", "0.000254", "0.000254", "7.42", "5.84", "< 00:01", "19.09", "0.34", "0.04",
                     "  99942 Apophis (2004 MN4)"],
                    ["2026 XP5", "2", "2461409.15", "2027-Jan-03 15:39", "0.005635", "0.00561", "0.00566", "7.21", "7.15", "00:09", "25.534", None, None, "  (2026 XP5)"]]}
    q = feeds.parse_cad(cad)[::-1]  # sorted by time: Apophis (2029) last
    assert q[0]["name"] == "99942 Apophis (2004 MN4)" and q[0]["time"] == datetime(2029, 4, 13, 21, 46, tzinfo=timezone.utc)
    assert 0.09 < q[0]["distance_ld"] < 0.11 and 37000 < q[0]["distance_km"] < 39000 and q[0]["diameter_m"] == 340
    assert q[1]["diameter_m"] is None and 15 < q[1]["diameter_min_m"] < q[1]["diameter_max_m"] < 50, q[1]
    # 3I/ATLAS, JPL elements: at the perihelion time the two-body position is q from the Sun; 100 days later it is far out
    d = {"object": {"fullname": "C/2025 N1 (ATLAS)", "kind": "cn"}, "orbit": {"epoch": "2461340.5", "elements": [
        {"name": n, "value": v} for n, v in (("e", "6.123467394525528"), ("a", "-0.2638"), ("q", "1.351998619400212"), ("i", "175.2403121571192"),
                                             ("om", "323.0251782090054"), ("w", "128.7969426041922"), ("tp", "2460977.941795880909"))]}}
    row = feeds.sbdb_row(d)
    assert row[1] == 1 and row[3] > 1 and row[2] < 0 and row[8] == 2460977.941795880909

    def r_at(jd):
        a, e, n = row[2], row[3], math.radians(row[9])
        m, h = n * (jd - row[8]), 0.0
        h = math.asinh(m / e)
        for _ in range(50):
            h -= (e * math.sinh(h) - h - m) / (e * math.cosh(h) - 1)
        return abs(a) * (e * math.cosh(h) - 1)
    assert abs(r_at(row[8]) - 1.352) < 0.002
    assert 4 < r_at(row[8] + 200) < 8  # about 58 km/s ≈ 12 AU a year on the way out
    ell = {"object": {"fullname": "99942 Apophis (2004 MN4)", "kind": "an"}, "orbit": {"epoch": "2461200.5", "elements": [
        {"name": n, "value": v} for n, v in (("e", ".19"), ("a", ".9224"), ("i", "3.34"), ("om", "203.9"), ("w", "126.6"), ("ma", "10"), ("n", "1.1126"))]}}
    assert feeds.sbdb_row(ell) == ["99942 Apophis (2004 MN4)", 0, 0.9224, 0.19, 3.34, 203.9, 126.6, 10.0, 2461200.5, 1.1126]
    assert feeds.sbdb_row({"code": "200", "message": "specified object was not found"}) is None
    assert feeds.interstellar_name("1I", "'Oumuamua (A/2017 U1)") == "1I/ʻOumuamua"
    assert feeds.interstellar_name("2I", "C/2019 Q4 (Borisov)") == "2I/Borisov"
    assert feeds.interstellar_name("3I", "C/2025 N1 (ATLAS)") == "3I/ATLAS"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
