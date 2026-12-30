"""Home Space View: space weather, earthquakes and sky events for automations, and commands for the card."""

from __future__ import annotations

import asyncio
import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, EVENT_COMMAND
from .coordinator import HomeSpaceView

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.CALENDAR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type HSVConfigEntry = ConfigEntry[HomeSpaceView]

# service fields -> the card's command keys
FIELDS = {
    "view": "view", "latitude": "lat", "longitude": "lon", "zoom": "zoom", "text": "text", "find": "find", "follow": "follow",
    "pass": "pass", "time": "time", "azimuth": "az", "altitude": "alt", "preset": "preset", "card": "card", "hold": "hold",
    "marker_minutes": "duration",
}
SHOW_SCHEMA = vol.Schema({
    vol.Optional("view"): cv.string,
    vol.Optional("latitude"): vol.All(vol.Coerce(float), vol.Range(-90, 90)),
    vol.Optional("longitude"): vol.All(vol.Coerce(float), vol.Range(-180, 180)),
    vol.Optional("zoom"): vol.All(vol.Coerce(float), vol.Range(0.3, 60)),
    vol.Optional("text"): cv.string,
    vol.Optional("find"): cv.string,
    vol.Optional("follow"): cv.string,
    vol.Optional("pass"): cv.string,
    vol.Optional("time"): cv.string,
    vol.Optional("azimuth"): vol.All(vol.Coerce(float), vol.Range(-360, 360)),
    vol.Optional("altitude"): vol.All(vol.Coerce(float), vol.Range(-10, 90)),
    vol.Optional("preset"): cv.string,
    vol.Optional("card"): cv.string,
    vol.Optional("hold"): vol.All(vol.Coerce(float), vol.Range(0, 3600)),
    vol.Optional("marker_minutes"): vol.All(vol.Coerce(float), vol.Range(0, 1440)),
})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def show(call: ServiceCall) -> None:
        cmd = {FIELDS[k]: v for k, v in call.data.items() if k in FIELDS and v not in (None, "")}
        if "duration" in cmd:
            cmd["duration"] = cmd["duration"] * 60
        if ("lat" in cmd) != ("lon" in cmd):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="lat_lon_pair")
        if not cmd:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="empty_command")
        entries = [e for e in hass.config_entries.async_loaded_entries(DOMAIN)]
        for e in entries:
            e.runtime_data.send_command(cmd)
        hass.bus.async_fire(EVENT_COMMAND, cmd)

    hass.services.async_register(DOMAIN, "show", show, schema=SHOW_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HSVConfigEntry) -> bool:
    hsv = HomeSpaceView(hass, entry)
    entry.runtime_data = hsv
    # a feed that is down at start must not keep the others from loading: each refreshes on its own and retries
    await asyncio.gather(*(c.async_refresh() for c in hsv.coordinators.values()))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: HSVConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HSVConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
