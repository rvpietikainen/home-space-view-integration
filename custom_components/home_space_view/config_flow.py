"""Config and options flow."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AURORA_MIN, CONF_CAL_HOME_ONLY, CONF_FLARE_MIN, CONF_NASA_KEY, CONF_NEO_LD, CONF_QUAKE_NEAR_KM, CONF_QUAKE_NEAR_MIN, CONF_QUAKE_WORLD_MIN, CONF_WEATHER, DEFAULTS, DOMAIN,
)


def _num(lo: float, hi: float, step: float, unit: str | None = None) -> selector.NumberSelector:
    cfg = selector.NumberSelectorConfig(min=lo, max=hi, step=step, mode=selector.NumberSelectorMode.BOX)
    if unit:
        cfg["unit_of_measurement"] = unit
    return selector.NumberSelector(cfg)


def _schema(hass, cur: dict[str, Any]) -> vol.Schema:
    lat = cur.get("latitude", hass.config.latitude)
    lon = cur.get("longitude", hass.config.longitude)
    weather = cur.get(CONF_WEATHER)
    return vol.Schema({
        vol.Required("location", default={"latitude": lat, "longitude": lon}): selector.LocationSelector(selector.LocationSelectorConfig(radius=False)),
        vol.Optional(CONF_WEATHER, description={"suggested_value": weather} if weather else None): selector.EntitySelector(selector.EntitySelectorConfig(domain="weather")),
        vol.Required(CONF_AURORA_MIN, default=cur.get(CONF_AURORA_MIN, DEFAULTS[CONF_AURORA_MIN])): _num(1, 100, 1, "%"),
        vol.Required(CONF_QUAKE_WORLD_MIN, default=cur.get(CONF_QUAKE_WORLD_MIN, DEFAULTS[CONF_QUAKE_WORLD_MIN])): _num(4.5, 9.5, 0.1),
        vol.Required(CONF_QUAKE_NEAR_KM, default=cur.get(CONF_QUAKE_NEAR_KM, DEFAULTS[CONF_QUAKE_NEAR_KM])): _num(0, 5000, 50, "km"),
        vol.Required(CONF_QUAKE_NEAR_MIN, default=cur.get(CONF_QUAKE_NEAR_MIN, DEFAULTS[CONF_QUAKE_NEAR_MIN])): _num(2.5, 9.5, 0.1),
        vol.Required(CONF_FLARE_MIN, default=cur.get(CONF_FLARE_MIN, DEFAULTS[CONF_FLARE_MIN])): selector.SelectSelector(
            selector.SelectSelectorConfig(options=["C1", "M1", "M5", "X1", "X10"], mode=selector.SelectSelectorMode.DROPDOWN)),
        vol.Required(CONF_NEO_LD, default=cur.get(CONF_NEO_LD, DEFAULTS[CONF_NEO_LD])): _num(0.05, 10, 0.05),
        vol.Required(CONF_CAL_HOME_ONLY, default=cur.get(CONF_CAL_HOME_ONLY, DEFAULTS[CONF_CAL_HOME_ONLY])): selector.BooleanSelector(),
        vol.Required(CONF_NASA_KEY, default=cur.get(CONF_NASA_KEY, DEFAULTS[CONF_NASA_KEY])): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
    })


def _clean(user: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in user.items() if k != "location"}
    loc = user.get("location") or {}
    out["latitude"], out["longitude"] = loc.get("latitude"), loc.get("longitude")
    return out


class HomeSpaceViewConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            return self.async_create_entry(title="Home Space View", data={}, options=_clean(user_input))
        return self.async_show_form(step_id="user", data_schema=_schema(self.hass, {}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HomeSpaceViewOptionsFlow()


class HomeSpaceViewOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=_clean(user_input))
        return self.async_show_form(step_id="init", data_schema=_schema(self.hass, dict(self.config_entry.options)))
