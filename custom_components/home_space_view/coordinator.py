"""Data coordinators: one per feed, each on its own schedule."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import astro, feeds
from .const import (
    CONF_FLARE_MIN, CONF_NASA_KEY, CONF_NEO_LD, CONF_QUAKE_NEAR_KM, CONF_QUAKE_NEAR_MIN, CONF_QUAKE_WORLD_MIN, DEFAULTS, EVENT_FLARE,
    EVENT_INTERSTELLAR, EVENT_NEO, EVENT_QUAKE, INTERVALS, ISS, ISS_STD_MAG, URL_CAD, URL_CAD_LONG, URL_DONKI, URL_SBDB, URL_FLARE, URL_KP_1M, URL_KP_3H, URL_LL2, URL_MAG, URL_OVATION, URL_SCALES, URL_TLE,
    URL_USGS, URL_WIND,
)
from .sgp4 import Satellite, passes

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=45)


class FeedCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls one source; failures keep the last good data and mark the entities unavailable only when nothing ever came."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, key: str, fetch: Callable[[], Awaitable[dict]]) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"home_space_view {key}", update_interval=INTERVALS[key])
        self.key = key
        self._fetch = fetch

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self._fetch()
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, IndexError) as err:
            msg = _short(err)
            if self.data:
                _LOGGER.debug("%s: keeping the last data after %s", self.name, msg)
                return self.data
            raise UpdateFailed(f"{self.key}: {msg}") from err


def _short(err: Exception) -> str:
    """An error without the request URL, which may carry an API key."""
    if isinstance(err, aiohttp.ClientResponseError):
        return f"HTTP {err.status} from {err.request_info.url.host}"
    return type(err).__name__


class HomeSpaceView:
    """Everything one config entry owns."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.session = async_get_clientsession(hass)
        self.command: dict | None = None
        self.command_listeners: list[Callable[[], None]] = []
        self._seen_quakes: set[str] | None = None
        self._fired_flares: set[str] | None = None
        self._seen_neo: set[str] | None = None
        self._orbits: dict[str, tuple[list, datetime]] = {}  # designation -> (card row, fetched)
        self._daily_at: datetime | None = None
        self._orbit_task: asyncio.Task | None = None
        self._tle_store: Store = Store(hass, 1, f"{entry.domain}.tle")
        self.coordinators: dict[str, FeedCoordinator] = {
            "swpc": FeedCoordinator(hass, entry, "swpc", self._swpc),
            "aurora": FeedCoordinator(hass, entry, "aurora", self._aurora),
            "quakes": FeedCoordinator(hass, entry, "quakes", self._quakes),
            "cme": FeedCoordinator(hass, entry, "cme", self._cme),
            "launches": FeedCoordinator(hass, entry, "launches", self._launches),
            "sats": FeedCoordinator(hass, entry, "sats", self._sats),
            "astro": FeedCoordinator(hass, entry, "astro", self._astro),
            "neo": FeedCoordinator(hass, entry, "neo", self._neo),
        }

    # ------------------------------------------------------------------ settings
    def opt(self, key: str) -> Any:
        return self.entry.options.get(key, self.entry.data.get(key, DEFAULTS.get(key)))

    @property
    def location(self) -> tuple[float, float]:
        lat = self.opt("latitude")
        lon = self.opt("longitude")
        if lat is None or lon is None:
            return self.hass.config.latitude, self.hass.config.longitude
        return float(lat), float(lon)

    @property
    def finnish(self) -> bool:
        return (self.hass.config.language or "en").lower().startswith("fi")

    async def _json(self, url: str) -> Any:
        async with self.session.get(url, timeout=TIMEOUT, headers={"Accept": "application/json"}) as r:
            r.raise_for_status()
            return await r.json(content_type=None)

    # ------------------------------------------------------------------ feeds
    async def _swpc(self) -> dict:
        urls = [URL_KP_1M, URL_KP_3H, URL_SCALES, URL_FLARE, URL_WIND, URL_MAG]
        res = await asyncio.gather(*(self._json(u) for u in urls), return_exceptions=True)
        old = self.coordinators["swpc"].data or {}
        if all(isinstance(x, Exception) for x in res):
            raise res[0]

        def ok(i, fn, *more):
            x = res[i]
            if isinstance(x, Exception):
                return None
            try:
                return fn(x, *more)
            except (KeyError, TypeError, ValueError, IndexError) as err:
                _LOGGER.debug("swpc parse %s: %r", urls[i], err)
                return None

        wind = {}
        if not isinstance(res[4], Exception) or not isinstance(res[5], Exception):
            wind = feeds.parse_wind(res[4] if not isinstance(res[4], Exception) else [], res[5] if not isinstance(res[5], Exception) else [])
        out = {
            "kp": ok(0, feeds.parse_kp_1m) or old.get("kp"),
            "kp3h": ok(1, feeds.parse_kp_3h) or old.get("kp3h"),
            "scales": ok(2, feeds.parse_scales) or old.get("scales"),
            "flare": ok(3, feeds.parse_flare) or old.get("flare"),
            "wind": wind or old.get("wind") or {},
        }
        self._flare_event(out["flare"])
        return out

    def _flare_event(self, f: dict | None) -> None:
        """One event per flare, when its peak class first reaches the threshold. Nothing on the first poll after start."""
        if not f or not f.get("begin"):
            return
        key = f["begin"].isoformat()
        hit = feeds.flare_value(f.get("class")) >= feeds.flare_value(self.opt(CONF_FLARE_MIN))
        if self._fired_flares is None:
            self._fired_flares = {key} if hit else set()
            return
        if hit and key not in self._fired_flares:
            self._fired_flares.add(key)
            self.hass.bus.async_fire(EVENT_FLARE, {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in f.items()})

    async def _aurora(self) -> dict:
        d = await self._json(URL_OVATION)
        grid = await self.hass.async_add_executor_job(feeds.aurora_grid, d)
        lat, lon = self.location
        return {**feeds.aurora_here(grid, lat, lon), "forecast_time": feeds.utc(d.get("Forecast Time")), "observation_time": feeds.utc(d.get("Observation Time"))}

    async def _quakes(self) -> dict:
        wmin, nmin = float(self.opt(CONF_QUAKE_WORLD_MIN)), float(self.opt(CONF_QUAKE_NEAR_MIN))
        span = "week" if self._seen_quakes is None else "day"  # after a start, the last week gives the sensor a value
        feed = f"2.5_{span}" if min(wmin, nmin) < 4.5 else f"4.5_{span}"
        d = await self._json(URL_USGS.format(feed=feed))
        lat, lon = self.location
        q = feeds.parse_quakes(d, lat, lon, wmin, float(self.opt(CONF_QUAKE_NEAR_KM)), nmin)
        ids = {x["id"] for x in q}
        if self._seen_quakes is None:
            self._seen_quakes = ids
        else:
            for x in reversed(q):
                if x["id"] not in self._seen_quakes:
                    self._seen_quakes.add(x["id"])
                    self.hass.bus.async_fire(EVENT_QUAKE, {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in x.items()})
        old = (self.coordinators["quakes"].data or {}).get("latest")
        latest = q[0] if q else old
        day_ago = dt_util.utcnow() - timedelta(days=1)
        return {"latest": latest, "count_24h": sum(1 for x in q if x["time"] >= day_ago), "list": q[:10]}

    async def _cme(self) -> dict:
        now = dt_util.utcnow()
        url = URL_DONKI.format(start=(now - timedelta(days=10)).date().isoformat(), end=now.date().isoformat(), key=self.opt(CONF_NASA_KEY) or "DEMO_KEY")
        rows = await self._json(url)
        return {"list": feeds.parse_cmes(rows, now), "card": feeds.parse_cmes_card(rows)}

    async def _neo(self) -> dict:
        """Asteroids and comets passing Earth within 10 lunar distances in the next 60 days (JPL). An approach within the alert
        distance fires an event once, when it is a week away or, for a new discovery, when it first appears closer than that."""
        now = dt_util.utcnow()
        old = self.coordinators["neo"].data or {}
        q = feeds.parse_cad(await self._json(URL_CAD))
        far, ism = old.get("far"), old.get("interstellar")
        if self._daily_at is None or now - self._daily_at > timedelta(hours=23):
            try:
                far = feeds.parse_cad(await self._json(URL_CAD_LONG))
                ism = await self._interstellar(ism)
                self._daily_at = now
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
                _LOGGER.debug("close approaches, long range: %s", err)
        lim = float(self.opt(CONF_NEO_LD))
        due = [x for x in q if x["distance_ld"] <= lim and now - timedelta(hours=6) <= x["time"] <= now + timedelta(days=7)]
        keys = {f'{x["designation"]}@{x["time"]:%Y-%m-%d}' for x in due}
        if self._seen_neo is None:
            self._seen_neo = keys  # after a start: only what is new from now on
        else:
            for x in due:
                k = f'{x["designation"]}@{x["time"]:%Y-%m-%d}'
                if k not in self._seen_neo:
                    self._seen_neo.add(k)
                    self.hass.bus.async_fire(EVENT_NEO, {k2: (v.isoformat() if isinstance(v, datetime) else v) for k2, v in x.items()})
        out = {"list": q, "far": far or [], "interstellar": ism or []}
        out["orbits"] = self._orbit_rows(out)
        want = [d for d in dict.fromkeys(x["designation"] for x in q + (far or [])) if d not in self._orbits or now - self._orbits[d][1] > timedelta(days=7)]
        if want and not self._orbit_task:
            self._orbit_task = self.entry.async_create_background_task(self.hass, self._neo_orbits(want), "home_space_view orbits")
        return out

    def _orbit_rows(self, data: dict) -> list:
        """The card's rows: SBDB elements plus the JPL approach time, distance and a radius in km."""
        rows = []
        for x in data["list"] + data["far"]:
            o = (self._orbits.get(x["designation"]) or (None,))[0]
            if o and not any(r[0] == o[0] for r in rows):
                dm = x["diameter_m"] or (x["diameter_min_m"] and (x["diameter_min_m"] + x["diameter_max_m"]) / 2)
                rows.append(o + [{"t": x["time"].isoformat(), "ld": x["distance_ld"], "r": round(dm / 2000, 4) if dm else None}])
        return rows

    async def _neo_orbits(self, des: list[str]) -> None:
        """SBDB elements for the objects on the lists, in the background (one request at a time), each kept a week."""
        try:
            for d in des[:40]:
                try:
                    row = feeds.sbdb_row(await self._json(URL_SBDB.format(s=d)))
                except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
                    _LOGGER.debug("sbdb %s: %s", d, err)
                    continue
                if row:
                    self._orbits[d] = (row, dt_util.utcnow())
                await asyncio.sleep(0.5)
            c = self.coordinators["neo"]
            if c.data:
                c.async_set_updated_data({**c.data, "orbits": self._orbit_rows(c.data)})
        finally:
            self._orbit_task = None

    async def _interstellar(self, known: list | None) -> list:
        """Interstellar objects by their IAU numbers 1I, 2I, ... The first round lists the known ones; a later round that finds the
        next number fires an event (there have been three: 2017, 2019, 2025)."""
        out = list(known or [])
        while len(out) < 20:
            n = len(out) + 1
            d = await self._json(URL_SBDB.format(s=f"{n}I"))
            row = feeds.sbdb_row(d)
            if not row:
                break
            el = {e["name"]: e["value"] for e in d["orbit"]["elements"]}
            row[0] = feeds.interstellar_name(f"{n}I", row[0])
            a, e = float(el["a"]), float(el["e"])
            x = {"number": f"{n}I", "name": row[0], "perihelion": dt_util.utc_from_timestamp((float(el["tp"]) - 2440587.5) * 86400).isoformat(),
                 "perihelion_au": round(float(el["q"]), 3), "eccentricity": round(e, 3), "speed_km_s": round(29.7847 / abs(a) ** 0.5, 1), "row": row}
            out.append(x)
            if known is not None:
                self.hass.bus.async_fire(EVENT_INTERSTELLAR, {k: v for k, v in x.items() if k != "row"})
            await asyncio.sleep(0.3)
        return out

    async def _launches(self) -> dict:
        return {"list": feeds.parse_launches(await self._json(URL_LL2), dt_util.utcnow())}

    async def _tle(self) -> dict | None:
        """The ISS element set: cached on disk and downloaded at most once a day."""
        cached = await self._tle_store.async_load() or {}
        now = dt_util.utcnow()
        at = dt_util.parse_datetime(cached.get("fetched") or "")
        tried = dt_util.parse_datetime(cached.get("tried") or "")
        if cached.get("omm") and at and now - at < timedelta(hours=24):
            return cached["omm"]
        if tried and now - tried < timedelta(hours=6):  # after a failed download, wait before asking again
            return cached.get("omm")
        try:
            rows = await self._json(URL_TLE.format(norad=ISS))
            omm = rows[0] if isinstance(rows, list) and rows else None
            if omm and omm.get("MEAN_MOTION"):
                await self._tle_store.async_save({"fetched": now.isoformat(), "omm": omm})
                return omm
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.warning("ISS element set download failed (%s); using the saved one", _short(err))
        await self._tle_store.async_save({**cached, "tried": now.isoformat()})
        return cached.get("omm")

    async def _sats(self) -> dict:
        omm = await self._tle()
        if not omm:
            raise ValueError("no element set for the ISS")
        lat, lon = self.location
        now_ms = dt_util.utcnow().timestamp() * 1000

        def run():
            sat = Satellite(omm)
            ps = passes(sat, lat, lon, now_ms - 15 * 6e4, 72, 10.0, 20e3, ISS_STD_MAG)
            # a pass counts as visible when at least a minute of it is sunlit against a dark sky
            vis = [p for p in ps if p.visible and p.vis_end - p.vis_start >= 60e3]
            return {"epoch": sat.epoch_dt, "passes": vis, "all_passes": len(ps)}

        return await self.hass.async_add_executor_job(run)

    async def _astro(self) -> dict:
        lat, lon = self.location
        now = dt_util.utcnow().timestamp() * 1000
        until = now + 400 * 864e5

        def run():
            ecl = astro.eclipses(now, until)
            for e in ecl:
                if e["kind"] == "lunar":
                    e.update(astro.lunar_eclipse_visible(e, lat, lon))
                else:  # the partial phase seen from home; under 1 % of the Sun covered counts as not visible
                    e.update(astro.solar_local(e["t"], lat, lon) or {})
                    e["visible"] = e.get("local_obscuration", 0) >= 0.01
            met = astro.meteor_peaks(now, until)
            for m in met:
                m.update(astro.radiant_best(m, lat, lon))
                m["visible"] = (m.get("radiant_altitude") or -90) >= 15  # a radiant lower than 15° gives few meteors
            opp = astro.oppositions(now, until)
            for o in opp:
                o["visible"] = 90 - abs(lat - astro.planet_dec(o["planet"], o["t"])) >= 10
            return {
                "eclipses": ecl, "meteors": met, "seasons": astro.seasons(now, until),
                "phases": astro.moon_phases(now, until), "oppositions": opp,
            }

        return await self.hass.async_add_executor_job(run)

    # ------------------------------------------------------------------ card commands
    def send_command(self, cmd: dict) -> None:
        self.command = {**cmd, "t": dt_util.utcnow().isoformat(timespec="seconds")}
        for cb in list(self.command_listeners):
            cb()


def ms_to_dt(ms: float | None) -> datetime | None:
    return None if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc)
