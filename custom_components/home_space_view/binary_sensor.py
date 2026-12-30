"""Binary sensors: aurora possibly visible now, ISS visible now."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time, async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util

from . import astro
from .const import CONF_AURORA_MIN, CONF_WEATHER
from .coordinator import HomeSpaceView
from .entity import HSVEntity, compass

CLOUDY = {"cloudy", "fog", "rainy", "pouring", "snowy", "snowy-rainy", "hail", "lightning", "lightning-rainy"}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    hsv: HomeSpaceView = entry.runtime_data
    async_add_entities([AuroraVisible(hsv), IssVisible(hsv)])


class AuroraVisible(HSVEntity, BinarySensorEntity):
    """On when the aurora estimate reaches the threshold, the sky is dark and, with a weather entity, not overcast."""

    def __init__(self, hsv: HomeSpaceView) -> None:
        super().__init__(hsv, hsv.coordinators["aurora"], "aurora_visible", "binary_sensor")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_interval(self.hass, self._tick, timedelta(minutes=5)))
        w = self.hsv.opt(CONF_WEATHER)
        if w:
            self.async_on_remove(async_track_state_change_event(self.hass, [w], self._weather))

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    @callback
    def _weather(self, _event: Event) -> None:
        self.async_write_ha_state()

    def _parts(self) -> dict:
        d = self.coordinator.data or {}
        lat, lon = self.hsv.location
        sun = astro.sun_elevation(dt_util.utcnow().timestamp() * 1000, lat, lon)
        out = {"chance": d.get("horizon"), "threshold": self.hsv.opt(CONF_AURORA_MIN), "sun_elevation": round(sun, 1), "dark": sun < -10, "clear": None, "cloud_coverage": None}
        w = self.hsv.opt(CONF_WEATHER)
        st = self.hass.states.get(w) if w else None
        if st and st.state not in ("unknown", "unavailable"):
            cc = st.attributes.get("cloud_coverage")
            out["cloud_coverage"] = cc
            out["clear"] = cc <= 60 if isinstance(cc, (int, float)) else st.state not in CLOUDY
        return out

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        p = self._parts()
        return (p["chance"] or 0) >= float(p["threshold"]) and p["dark"] and p["clear"] is not False

    @property
    def extra_state_attributes(self) -> dict:
        return self._parts()


class IssVisible(HSVEntity, BinarySensorEntity):
    """On during the visible part of an ISS pass; switches exactly at the predicted times."""

    def __init__(self, hsv: HomeSpaceView) -> None:
        super().__init__(hsv, hsv.coordinators["sats"], "iss_visible", "binary_sensor")
        self._unsub = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._arm()
        self.async_on_remove(self._disarm)

    def _disarm(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    def _current(self):
        now = dt_util.utcnow().timestamp() * 1000
        for p in (self.coordinator.data or {}).get("passes", []):
            if p.vis_start <= now <= p.vis_end:
                return p, None
            if p.vis_start > now:
                return None, p
        return None, None

    def _arm(self) -> None:
        self._disarm()
        cur, nxt = self._current()
        at = cur.vis_end if cur else nxt.vis_start if nxt else None
        if at is not None:
            self._unsub = async_track_point_in_utc_time(self.hass, self._fire, datetime.fromtimestamp(at / 1000 + 1, timezone.utc))

    @callback
    def _fire(self, _now: datetime) -> None:
        self._unsub = None
        self.async_write_ha_state()
        self._arm()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._arm()
        super()._handle_coordinator_update()

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self._current()[0] is not None

    @property
    def extra_state_attributes(self) -> dict | None:
        cur, nxt = self._current()
        p = cur or nxt
        if not p:
            return None
        d = p.as_dict()
        return {"visible_start": d["visible_start"], "visible_end": d["visible_end"], "max_elevation": d["visible_max_elevation"],
                "start_direction": compass(p.az_start, self.hsv.finnish), "end_direction": compass(p.az_end, self.hsv.finnish), "magnitude": d["magnitude"]}
