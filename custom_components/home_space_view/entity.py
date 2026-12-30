"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import FeedCoordinator, HomeSpaceView

COMPASS = {
    "en": ["N", "NE", "E", "SE", "S", "SW", "W", "NW"],
    "fi": ["P", "KO", "I", "KA", "E", "LO", "L", "LU"],
}


def compass(az: float, finnish: bool) -> str:
    return COMPASS["fi" if finnish else "en"][int((az % 360 + 22.5) // 45) % 8]


def device(hsv: HomeSpaceView) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, hsv.entry.entry_id)}, name="Home Space View", entry_type=DeviceEntryType.SERVICE, manufacturer="Home Space View")


class HSVEntity(CoordinatorEntity[FeedCoordinator]):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, hsv: HomeSpaceView, coordinator: FeedCoordinator, key: str, platform: str) -> None:
        super().__init__(coordinator)
        self.hsv = hsv
        self._attr_translation_key = key
        self._attr_unique_id = f"{hsv.entry.entry_id}_{key}"
        self._attr_device_info = device(hsv)
        self.entity_id = f"{platform}.home_space_view_{key}"  # English ids whatever the language
