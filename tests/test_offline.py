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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
