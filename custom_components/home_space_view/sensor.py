"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import HomeSpaceView, ms_to_dt
from .entity import HSVEntity, compass, device


@dataclass(frozen=True, kw_only=True)
class HSVSensorDescription(SensorEntityDescription):
    source: str
    value: Callable[[dict, HomeSpaceView], Any]
    attrs: Callable[[dict, HomeSpaceView], dict] | None = None


def _iso(x):
    return x.isoformat() if isinstance(x, datetime) else x


def _scale(letter: str):
    return lambda d, h: (d.get("scales") or {}).get(letter)


def _first_future(items: list, key: str):
    now = dt_util.utcnow()
    return next((x for x in items if x[key] >= now), None)


def _next_pass(d: dict, h: HomeSpaceView):
    now = dt_util.utcnow().timestamp() * 1000
    return next((p for p in d.get("passes", []) if p.vis_end >= now), None)


def _pass_attrs(d: dict, h: HomeSpaceView) -> dict:
    p = _next_pass(d, h)
    out = {"element_set_epoch": _iso(d.get("epoch")), "passes_above_10_deg_72h": d.get("all_passes")}
    if p:
        out.update(p.as_dict())
        out["start_direction"] = compass(p.az_start, h.finnish)
        out["end_direction"] = compass(p.az_end, h.finnish)
        out["visible_minutes"] = round((p.vis_end - p.vis_start) / 6e4, 1)
        out["upcoming"] = [x.as_dict()["visible_start"] for x in d.get("passes", [])[:6]]
    return out


def _next_eclipse(d: dict, h: HomeSpaceView):
    now = dt_util.utcnow().timestamp() * 1000
    return next((e for e in d.get("eclipses", []) if e["t"] >= now - 3 * 36e5), None)


def _eclipse_attrs(d: dict, h: HomeSpaceView) -> dict:
    e = _next_eclipse(d, h)
    if not e:
        return {}
    out = {"kind": e["kind"], "type": e["type"], "gamma": round(e["gamma"], 3)}
    if e["kind"] == "lunar":
        out.update({"magnitude": round(e["mag"], 2), "visible_at_home": e.get("visible"), "moon_altitude_at_middle": e.get("moon_altitude")})
    else:  # as seen from home: the partial phase with the Sun up, its greatest moment and the covered fraction of the Sun
        out["visible_at_home"] = e.get("visible")
        if e.get("local_max"):
            iso = lambda ms: dt_util.utc_from_timestamp(ms / 1000).isoformat(timespec="seconds")  # noqa: E731
            out.update({"home_type": e["local_type"], "home_start": iso(e["local_start"]), "home_greatest": iso(e["local_max"]), "home_end": iso(e["local_end"]),
                        "home_magnitude": e["local_magnitude"], "home_obscuration_pct": round(e["local_obscuration"] * 100, 1), "sun_altitude_at_greatest": e["sun_altitude"]})
    return out


def _cme(d: dict, h: HomeSpaceView):
    return _first_future(d.get("list", []), "arrival")


def _neo(d: dict, h: HomeSpaceView):
    return _first_future(d.get("list", []), "time")


def _neo_attrs(d: dict, h: HomeSpaceView) -> dict:
    x = _neo(d, h) or {}
    out = {k: v for k, v in x.items() if k not in ("time",)}
    now = dt_util.utcnow()
    out["approaches"] = [{"name": a["name"], "time": _iso(a["time"]), "distance_ld": a["distance_ld"], "diameter_m": a["diameter_m"] or [a["diameter_min_m"], a["diameter_max_m"]],
                          "speed_km_s": a["speed_km_s"]} for a in d.get("list", []) if a["time"] >= now][:10]
    closest = min((a for a in d.get("list", []) if a["time"] >= now), key=lambda a: a["distance_ld"], default=None)
    out["closest_60d"] = {"name": closest["name"], "time": _iso(closest["time"]), "distance_ld": closest["distance_ld"]} if closest else None
    out["within_1_ld_100_years"] = [{"name": a["name"], "time": _iso(a["time"]), "distance_ld": a["distance_ld"], "diameter_m": a["diameter_m"] or [a["diameter_min_m"], a["diameter_max_m"]]}
                                    for a in d.get("far", [])]
    out["orbits"] = d.get("orbits", [])
    return out


def _ism_attrs(d: dict, h: HomeSpaceView) -> dict:
    return {"objects": [{k: v for k, v in x.items() if k != "row"} for x in d.get("interstellar", [])], "orbits": [x["row"] for x in d.get("interstellar", [])]}


def _launch(d: dict, h: HomeSpaceView):
    now = dt_util.utcnow()
    return next((x for x in d.get("list", []) if (x["window_end"] or x["time"]) >= now), None)


SENSORS: tuple[HSVSensorDescription, ...] = (
    HSVSensorDescription(
        key="kp_index", source="swpc", state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value=lambda d, h: (d.get("kp") or {}).get("kp"),
        attrs=lambda d, h: {"time": _iso((d.get("kp") or {}).get("time")), "kp_3h": (d.get("kp3h") or {}).get("kp"), "kp_3h_time": _iso((d.get("kp3h") or {}).get("time"))},
    ),
    HSVSensorDescription(
        key="geomagnetic_storm", source="swpc", state_class=SensorStateClass.MEASUREMENT, value=_scale("g"),
        attrs=lambda d, h: {"text": (d.get("scales") or {}).get("g_text"), "forecast": [{"date": f["date"], "g": f["g"]} for f in (d.get("scales") or {}).get("forecast", [])]},
    ),
    HSVSensorDescription(
        key="radio_blackout", source="swpc", state_class=SensorStateClass.MEASUREMENT, value=_scale("r"),
        attrs=lambda d, h: {"text": (d.get("scales") or {}).get("r_text"), "forecast": [{"date": f["date"], "minor_probability": f["r_minor_prob"], "major_probability": f["r_major_prob"]} for f in (d.get("scales") or {}).get("forecast", [])]},
    ),
    HSVSensorDescription(
        key="solar_radiation_storm", source="swpc", state_class=SensorStateClass.MEASUREMENT, value=_scale("s"),
        attrs=lambda d, h: {"text": (d.get("scales") or {}).get("s_text"), "forecast": [{"date": f["date"], "probability": f["s_prob"]} for f in (d.get("scales") or {}).get("forecast", [])]},
    ),
    HSVSensorDescription(
        key="solar_flare", source="swpc", value=lambda d, h: (d.get("flare") or {}).get("class"),
        attrs=lambda d, h: {k: _iso(v) for k, v in (d.get("flare") or {}).items() if k != "class"},
    ),
    HSVSensorDescription(
        key="solar_wind_speed", source="swpc", native_unit_of_measurement="km/s", state_class=SensorStateClass.MEASUREMENT,
        value=lambda d, h: (d.get("wind") or {}).get("speed"), attrs=lambda d, h: {"time": _iso((d.get("wind") or {}).get("time"))},
    ),
    HSVSensorDescription(
        key="imf_bz", source="swpc", native_unit_of_measurement="nT", state_class=SensorStateClass.MEASUREMENT,
        value=lambda d, h: (d.get("wind") or {}).get("bz"), attrs=lambda d, h: {"bt": (d.get("wind") or {}).get("bt")},
    ),
    HSVSensorDescription(
        key="aurora_chance", source="aurora", native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
        value=lambda d, h: d.get("horizon"),
        attrs=lambda d, h: {"overhead": d.get("overhead"), "forecast_time": _iso(d.get("forecast_time")), "observation_time": _iso(d.get("observation_time"))},
    ),
    HSVSensorDescription(
        key="next_close_approach", source="neo", device_class=SensorDeviceClass.TIMESTAMP, value=lambda d, h: (_neo(d, h) or {}).get("time"),
        attrs=_neo_attrs,
    ),
    HSVSensorDescription(
        key="interstellar_objects", source="neo", state_class=SensorStateClass.MEASUREMENT, value=lambda d, h: len(d.get("interstellar") or []) or None,
        attrs=_ism_attrs,
    ),
    HSVSensorDescription(
        key="cme_arrival", source="cme", device_class=SensorDeviceClass.TIMESTAMP, value=lambda d, h: (_cme(d, h) or {}).get("arrival"),
        attrs=lambda d, h: {k: _iso(v) for k, v in (_cme(d, h) or {}).items() if k != "arrival"} | {"model": "WSA-Enlil", "typical_error_hours": 10, "cmes": d.get("card") or []},
    ),
    HSVSensorDescription(
        key="earthquake", source="quakes", suggested_display_precision=1,
        value=lambda d, h: (d.get("latest") or {}).get("magnitude"),
        attrs=lambda d, h: {k: _iso(v) for k, v in (d.get("latest") or {}).items() if k != "magnitude"} | {"matching_24h": d.get("count_24h")},
    ),
    HSVSensorDescription(
        key="iss_pass", source="sats", device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda d, h: ms_to_dt((_next_pass(d, h) or None) and _next_pass(d, h).vis_start), attrs=_pass_attrs,
    ),
    HSVSensorDescription(
        key="next_eclipse", source="astro", device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda d, h: ms_to_dt((_next_eclipse(d, h) or {}).get("t")), attrs=_eclipse_attrs,
    ),
    HSVSensorDescription(
        key="next_launch", source="launches", device_class=SensorDeviceClass.TIMESTAMP, value=lambda d, h: (_launch(d, h) or {}).get("time"),
        attrs=lambda d, h: {k: _iso(v) for k, v in (_launch(d, h) or {}).items() if k not in ("time", "id")},
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    hsv: HomeSpaceView = entry.runtime_data
    ents: list[SensorEntity] = [HSVSensor(hsv, d) for d in SENSORS]
    ents.append(CommandSensor(hsv))
    async_add_entities(ents)


class HSVSensor(HSVEntity, SensorEntity):
    entity_description: HSVSensorDescription
    _unrecorded_attributes = frozenset({"cmes", "orbits", "approaches", "within_1_ld_100_years"})  # lists for the card: no need to keep them in the history

    def __init__(self, hsv: HomeSpaceView, desc: HSVSensorDescription) -> None:
        super().__init__(hsv, hsv.coordinators[desc.source], desc.key, "sensor")
        self.entity_description = desc

    @property
    def native_value(self):
        d = self.coordinator.data
        return None if d is None else self.entity_description.value(d, self.hsv)

    @property
    def extra_state_attributes(self) -> dict | None:
        d = self.coordinator.data
        if d is None or not self.entity_description.attrs:
            return None
        return self.entity_description.attrs(d, self.hsv)


class CommandSensor(SensorEntity):
    """The last command for the card. Cards with control_entity set to this sensor follow it."""

    _attr_has_entity_name = True
    _attr_translation_key = "command"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, hsv: HomeSpaceView) -> None:
        self.hsv = hsv
        self._attr_unique_id = f"{hsv.entry.entry_id}_command"
        self._attr_device_info = device(hsv)
        self.entity_id = "sensor.home_space_view_command"

    async def async_added_to_hass(self) -> None:
        self.hsv.command_listeners.append(self._changed)
        self.async_on_remove(lambda: self.hsv.command_listeners.remove(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        c = self.hsv.command
        if not c:
            return None
        bits = [str(c.get(k)) for k in ("view", "find", "follow", "pass", "text") if c.get(k)]
        if "lat" in c:
            bits.append(f"{c['lat']:.2f} {c['lon']:.2f}")
        return (" · ".join(bits) or "command")[:250]

    @property
    def extra_state_attributes(self) -> dict | None:
        return {"command": self.hsv.command} if self.hsv.command else None
