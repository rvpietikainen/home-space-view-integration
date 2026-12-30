"""Constants for Home Space View."""

from datetime import timedelta

DOMAIN = "home_space_view"

CONF_WEATHER = "weather_entity"
CONF_AURORA_MIN = "aurora_min"
CONF_QUAKE_WORLD_MIN = "quake_world_min"
CONF_QUAKE_NEAR_KM = "quake_near_km"
CONF_QUAKE_NEAR_MIN = "quake_near_min"
CONF_FLARE_MIN = "flare_min"
CONF_NASA_KEY = "nasa_api_key"

DEFAULTS = {
    CONF_AURORA_MIN: 20,
    CONF_QUAKE_WORLD_MIN: 6.0,
    CONF_QUAKE_NEAR_KM: 1500,
    CONF_QUAKE_NEAR_MIN: 4.0,
    CONF_FLARE_MIN: "M1",
    CONF_NASA_KEY: "DEMO_KEY",
}

SWPC = "https://services.swpc.noaa.gov"
URL_KP_1M = f"{SWPC}/json/planetary_k_index_1m.json"
URL_KP_3H = f"{SWPC}/products/noaa-planetary-k-index.json"
URL_SCALES = f"{SWPC}/products/noaa-scales.json"
URL_FLARE = f"{SWPC}/json/goes/primary/xray-flares-latest.json"
URL_WIND = f"{SWPC}/products/summary/solar-wind-speed.json"
URL_MAG = f"{SWPC}/products/summary/solar-wind-mag-field.json"
URL_OVATION = f"{SWPC}/json/ovation_aurora_latest.json"
URL_USGS = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{feed}.geojson"
URL_DONKI = "https://api.nasa.gov/DONKI/CME?startDate={start}&endDate={end}&api_key={key}"
URL_LL2 = "https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=10&mode=list"
# CelesTrak asks for one download per element set when it changes, at most every two hours; this fetches once a day
URL_TLE = "https://celestrak.org/NORAD/elements/gp.php?CATNR={norad}&FORMAT=json"

ISS = 25544
ISS_STD_MAG = -1.8  # magnitude at 1000 km and half phase, as commonly used for pass predictions

INTERVALS = {
    "swpc": timedelta(minutes=5),
    "aurora": timedelta(minutes=15),
    "quakes": timedelta(minutes=5),
    "cme": timedelta(hours=3),
    "launches": timedelta(hours=2),
    "sats": timedelta(minutes=30),
    "astro": timedelta(hours=12),
}

EVENT_QUAKE = f"{DOMAIN}_earthquake"
EVENT_FLARE = f"{DOMAIN}_solar_flare"
EVENT_COMMAND = DOMAIN  # the card listens to this event (admin users) or to the command sensor (everyone)

ATTRIBUTION = "NOAA SWPC, NASA CCMC DONKI, USGS, The Space Devs, CelesTrak"
