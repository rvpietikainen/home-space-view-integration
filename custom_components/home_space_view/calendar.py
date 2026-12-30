"""A calendar of sky events, so automations can use Home Assistant's calendar trigger with an offset."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import ATTRIBUTION, CONF_CAL_HOME_ONLY
from .coordinator import HomeSpaceView
from .entity import compass, device

T = {
    "en": {
        "solar": {"total": "Total solar eclipse", "annular": "Annular solar eclipse", "hybrid": "Hybrid solar eclipse", "partial": "Partial solar eclipse"},
        "lunar": {"total": "Total lunar eclipse", "partial": "Partial lunar eclipse", "penumbral": "Penumbral lunar eclipse"},
        "solar_note": "Greatest eclipse on Earth at {t}. Not visible at home.", "solar_not": " (not visible at home)",
        "solar_home": {"partial": " (at home partial, {p} %)", "total": " (total at home)", "annular": " (annular at home)"},
        "solar_vis": "At home from {s} to {e}, greatest at {m}: {p} % of the Sun covered (magnitude {g}), Sun {a}° high. Greatest eclipse on Earth at {t}.",
        "not_home": "Not visible at home.",
        "lunar_vis": "Visible at home: {v}. Moon altitude at the middle {a}°.", "yes": "yes", "no": "no",
        "meteor": "{n} peak (ZHR {z})", "radiant": "Radiant at most {a}° high in the dark hours around the peak.", "radiant_no": "The radiant does not rise in the dark here.",
        "season": {0: "March equinox", 90: "June solstice", 180: "September equinox", 270: "December solstice"},
        "phase": {0: "New Moon", 180: "Full Moon"},
        "opp": "{p} at opposition", "opp_note": "Closest and brightest around now: {d} AU away, up all night.",
        "planet": {"mars": "Mars", "jupiter": "Jupiter", "saturn": "Saturn"},
        "iss": "ISS visible (mag {m})", "iss_note": "From {a} to {b}, at most {e}° high.",
        "launch": "Launch: {m}", "launch_note": "{r} · status {s}",
        "neo": "Close approach: {n} ({d} LD)", "neo_note": "{km} km from Earth ({d} lunar distances) at {v} km/s, {size}. Time ±{s}. NASA/JPL CNEOS.",
        "size_known": "diameter {a} m", "size_est": "about {a}–{b} m across (from brightness)",
        "cme": "CME arrival (WSA-Enlil estimate)", "cme_note": "Speed {v} km/s{gb}. Model arrival times are typically off by ±10 h.", "gb": ", glancing blow",
    },
    "fi": {
        "solar": {"total": "Täydellinen auringonpimennys", "annular": "Rengasmainen auringonpimennys", "hybrid": "Hybridi-auringonpimennys", "partial": "Osittainen auringonpimennys"},
        "lunar": {"total": "Täydellinen kuunpimennys", "partial": "Osittainen kuunpimennys", "penumbral": "Puolivarjokuunpimennys"},
        "solar_note": "Pimennyksen keskikohta Maassa klo {t}. Ei näy kotona.", "solar_not": " (ei näy kotona)",
        "solar_home": {"partial": " (kotona osittainen, {p} %)", "total": " (kotona täydellinen)", "annular": " (kotona rengasmainen)"},
        "solar_vis": "Kotona klo {s}–{e}, suurimmillaan klo {m}: {p} % auringosta peittyy (suuruus {g}), aurinko {a}° korkealla. Pimennyksen keskikohta Maassa klo {t}.",
        "not_home": "Ei näy kotona.",
        "lunar_vis": "Näkyy kotona: {v}. Kuun korkeus keskikohdassa {a}°.", "yes": "kyllä", "no": "ei",
        "meteor": "{n} huippu (ZHR {z})", "radiant": "Säteilypiste korkeimmillaan {a}° pimeinä tunteina huipun ympärillä.", "radiant_no": "Säteilypiste ei nouse täällä pimeän aikana.",
        "season": {0: "Kevätpäiväntasaus", 90: "Kesäpäivänseisaus", 180: "Syyspäiväntasaus", 270: "Talvipäivänseisaus"},
        "phase": {0: "Uusikuu", 180: "Täysikuu"},
        "opp": "{p} oppositiossa", "opp_note": "Lähimmillään ja kirkkaimmillaan: {d} AU:n päässä, taivaalla koko yön.",
        "planet": {"mars": "Mars", "jupiter": "Jupiter", "saturn": "Saturnus"},
        "iss": "ISS näkyy (kirkkaus {m})", "iss_note": "Suunnasta {a} suuntaan {b}, korkeimmillaan {e}°.",
        "launch": "Laukaisu: {m}", "launch_note": "{r} · tila {s}",
        "neo": "Lähiohitus: {n} ({d} LD)", "neo_note": "{km} km Maasta ({d} Kuun etäisyyttä), nopeus {v} km/s, {size}. Aika ±{s}. NASA/JPL CNEOS.",
        "size_known": "läpimitta {a} m", "size_est": "noin {a}–{b} m (kirkkaudesta arvioitu)",
        "cme": "CME saapuu (WSA-Enlil-arvio)", "cme_note": "Nopeus {v} km/s{gb}. Mallin saapumisaika heittää tyypillisesti ±10 h.", "gb": ", sivuosuma",
    },
}
SOUTH_SEASONS = {"fi": {0: "Syyspäiväntasaus", 90: "Talvipäivänseisaus", 180: "Kevätpäiväntasaus", 270: "Kesäpäivänseisaus"}}


def _sigma(t: str | None, fi: bool) -> str:
    """JPL's 3-sigma time uncertainty, '< 00:01', 'HH:MM' or 'D_HH:MM', in words."""
    if not t:
        return "?"
    if t.strip().startswith("<"):
        return "alle minuutin" if fi else "under a minute"
    d, _, hm = t.strip().rpartition("_")
    h, _, m = hm.partition(":")
    parts = [(int(d), "vrk" if fi else "d")] if d else []
    parts += [(int(h), "h"), (int(m), "min")]
    return " ".join(f"{n} {u}" for n, u in parts if n) or ("alle minuutin" if fi else "under a minute")


def _dt(ms: float) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([SkyCalendar(entry.runtime_data)])


class SkyCalendar(CalendarEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "sky_events"
    _attr_attribution = ATTRIBUTION

    def __init__(self, hsv: HomeSpaceView) -> None:
        self.hsv = hsv
        self._attr_unique_id = f"{hsv.entry.entry_id}_sky_events"
        self._attr_device_info = device(hsv)
        self.entity_id = "calendar.home_space_view_sky_events"

    async def async_added_to_hass(self) -> None:
        for key in ("astro", "sats", "launches", "cme", "neo"):
            self.async_on_remove(self.hsv.coordinators[key].async_add_listener(self._updated))

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self.hsv.coordinators["astro"].data is not None

    def _events(self) -> list[CalendarEvent]:
        fi = self.hsv.finnish
        L = T["fi" if fi else "en"]
        lat, _ = self.hsv.location
        out: list[CalendarEvent] = []
        a = self.hsv.coordinators["astro"].data or {}
        home_only = bool(self.hsv.opt(CONF_CAL_HOME_ONLY))
        hm = lambda ms: (lambda x: f"{x.day}.{x.month}.{x.year} {x:%H.%M}" if fi else f"{x:%Y-%m-%d %H:%M}")(dt_util.as_local(_dt(ms)))  # noqa: E731
        hh = lambda ms: dt_util.as_local(_dt(ms)).strftime("%H.%M" if fi else "%H:%M")  # noqa: E731
        num = lambda x, n=0: f"{x:.{n}f}".replace(".", "," if fi else ".")  # noqa: E731
        for e in a.get("eclipses", []):
            if home_only and e.get("visible") is False:
                continue
            if e["kind"] == "solar":
                if e.get("visible"):
                    pc = e["local_obscuration"] * 100
                    out.append(CalendarEvent(start=_dt(e["local_start"]), end=_dt(max(e["local_end"], e["local_start"] + 6e4)),
                                             summary=L["solar"][e["type"]] + L["solar_home"][e["local_type"]].format(p=num(pc, 1 if pc < 10 else 0)),
                                             description=L["solar_vis"].format(s=hh(e["local_start"]), e=hh(e["local_end"]), m=hh(e["local_max"]), p=num(pc, 1 if pc < 10 else 0),
                                                                               g=num(e["local_magnitude"], 3), a=round(e["sun_altitude"]), t=hm(e["t"])), uid=f"eclipse-{int(e['t'])}"))
                else:
                    out.append(CalendarEvent(start=_dt(e["t"]), end=_dt(e["t"] + 6e4), summary=L["solar"][e["type"]] + L["solar_not"], description=L["solar_note"].format(t=hm(e["t"])), uid=f"eclipse-{int(e['t'])}"))
            else:
                half = (e.get("half_pen") or 60) * 6e4
                out.append(CalendarEvent(start=_dt(e["t"] - half), end=_dt(e["t"] + half), summary=L["lunar"][e["type"]],
                                         description=L["lunar_vis"].format(v=L["yes"] if e.get("visible") else L["no"], a=e.get("moon_altitude")), uid=f"eclipse-{int(e['t'])}"))
        for m in a.get("meteors", []):
            if home_only and m.get("visible") is False:
                continue
            ra = m.get("radiant_altitude")
            out.append(CalendarEvent(start=_dt(m["t"]), end=_dt(m["t"] + 36e5), summary=L["meteor"].format(n=m["name"], z=m["zhr"]),
                                     description=L["radiant"].format(a=int(ra)) if ra is not None and ra > 0 else L["radiant_no"], uid=f"meteor-{m['name']}-{int(m['t'] // 864e5)}"))
        seasons = SOUTH_SEASONS.get("fi" if fi else "", L["season"]) if lat < 0 else L["season"]
        for s in a.get("seasons", []):
            out.append(CalendarEvent(start=_dt(s["t"]), end=_dt(s["t"] + 6e4), summary=seasons[s["lam"]], uid=f"season-{int(s['t'] // 864e5)}"))
        for p in a.get("phases", []):
            out.append(CalendarEvent(start=_dt(p["t"]), end=_dt(p["t"] + 6e4), summary=L["phase"][p["phase"]], uid=f"phase-{int(p['t'] // 36e5)}"))
        for o in a.get("oppositions", []):
            if home_only and o.get("visible") is False:
                continue
            day = dt_util.as_local(_dt(o["t"])).date()
            out.append(CalendarEvent(start=day, end=day + timedelta(days=1), summary=L["opp"].format(p=L["planet"][o["planet"]]),
                                     description=L["opp_note"].format(d=o["dist_au"]) + ("" if o.get("visible", True) else " " + L["not_home"]), uid=f"opposition-{o['planet']}-{day.isoformat()}"))
        for p in (self.hsv.coordinators["sats"].data or {}).get("passes", []):
            mag = "?" if p.magnitude is None else f"{p.magnitude:.1f}".replace(".", "," if fi else ".")
            out.append(CalendarEvent(start=_dt(p.vis_start), end=_dt(max(p.vis_end, p.vis_start + 6e4)), summary=L["iss"].format(m=mag),
                                     description=L["iss_note"].format(a=compass(p.az_start, fi), b=compass(p.az_end, fi), e=round(p.vis_max_el)), uid=f"iss-{int(p.vis_start // 6e4)}"))
        for x in (self.hsv.coordinators["launches"].data or {}).get("list", []):
            end = x["window_end"] if x["window_end"] and x["window_end"] > x["time"] else x["time"] + timedelta(minutes=1)
            out.append(CalendarEvent(start=x["time"], end=end, summary=L["launch"].format(m=x["mission"]), description=L["launch_note"].format(r=x["rocket"], s=x["status"]), uid=f"launch-{x['id']}"))
        for c in (self.hsv.coordinators["cme"].data or {}).get("list", []):
            out.append(CalendarEvent(start=c["arrival"], end=c["arrival"] + timedelta(hours=1), summary=L["cme"],
                                     description=L["cme_note"].format(v=round(c["speed"] or 0), gb=L["gb"] if c["glancing_blow"] else ""), uid=f"cme-{c['id']}"))

        nd = self.hsv.coordinators["neo"].data or {}
        for x in {f'{x["designation"]}@{x["time"]:%Y%m%d}': x for x in nd.get("list", []) + nd.get("far", []) if x["distance_ld"] <= 1}.values():
            size = (L["size_known"].format(a=x["diameter_m"]) if x["diameter_m"] else
                    L["size_est"].format(a=x["diameter_min_m"], b=x["diameter_max_m"]) if x["diameter_min_m"] else "")
            dd = f'{x["distance_ld"]:.2f}'.replace(".", "," if fi else ".")
            v = f'{x["speed_km_s"]:.1f}'.replace(".", "," if fi else ".")
            out.append(CalendarEvent(start=x["time"], end=x["time"] + timedelta(minutes=1), summary=L["neo"].format(n=x["name"], d=dd),
                                     description=L["neo_note"].format(km=f'{x["distance_km"]:,}'.replace(",", " "), d=dd, v=v, size=size, s=_sigma(x["time_uncertainty"], fi)),
                                     uid=f'neo-{x["designation"]}-{x["time"]:%Y%m%d}'))

        def key(ev: CalendarEvent):
            return ev.start_datetime_local

        return sorted(out, key=key)

    @property
    def event(self) -> CalendarEvent | None:
        now = dt_util.now()
        return next((e for e in self._events() if e.end_datetime_local > now), None)

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        return [e for e in self._events() if e.end_datetime_local > start_date and e.start_datetime_local < end_date]
