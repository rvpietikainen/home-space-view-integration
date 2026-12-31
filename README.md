# Home Space View integration

Space weather, earthquakes and sky events as Home Assistant entities, events and a calendar, so automations can react
to them, and a `home_space_view.show` action that steers the [Home Space View card](https://github.com/rvpietikainen/home-space-view).
Works on its own; the card is optional.

No account is needed. All sources are public:

| Source | What | How often |
|---|---|---|
| NOAA SWPC | Kp index, NOAA G/R/S scales and 3-day forecast, X-ray flares, solar wind, OVATION aurora | 5 min (aurora 15 min) |
| USGS | Earthquakes | 5 min |
| NASA DONKI | CME arrival estimates (WSA-Enlil) | 3 h |
| The Space Devs (Launch Library 2) | Upcoming launches | 2 h |
| CelesTrak | ISS orbital elements | once a day, kept on disk |
| Computed here | Eclipses, meteor shower peaks, Moon phases, equinoxes and solstices, oppositions, ISS passes | 12 h / 30 min |

## Install

*Settings → Marketplace → Add from link* → `rvpietikainen/home-space-view-integration` (type *Integration*) → install.
On Home Assistant 2026.10 or older use HACS instead: ⋮ → *Custom repositories* → this repository, category *Integration*.
Restart Home Assistant, then *Settings → Devices & services → Add integration* → **Home Space View**.

Options: the place to compute for (default: home), an optional weather entity for cloud cover, the aurora threshold,
earthquake limits (anywhere from magnitude 6.0, or within 1500 km from magnitude 4.0), the class from which a flare
event fires, the close-approach alert distance (default 1 lunar distance), whether the calendar lists only sky events visible at home (default: everything, with invisible ones marked), and a NASA API key. `DEMO_KEY` works but is shared per IP address (30 requests an hour, 50 a day); a free
key from [api.nasa.gov](https://api.nasa.gov) avoids running out.

## Entities

| Entity | State | Notes |
|---|---|---|
| `sensor.home_space_view_kp_index` | Kp, 1-minute estimate | attribute `kp_3h`: the official 3-hour value |
| `sensor.home_space_view_geomagnetic_storm` | NOAA G scale 0–5 | `forecast`: G for the next 3 days |
| `sensor.home_space_view_radio_blackout` | NOAA R scale 0–5 | forecast probabilities |
| `sensor.home_space_view_solar_radiation_storm` | NOAA S scale 0–5 | forecast probability |
| `sensor.home_space_view_solar_flare` | peak class of the latest flare, e.g. `M2.3` | begin, peak, end, current class |
| `sensor.home_space_view_solar_wind_speed` | km/s | |
| `sensor.home_space_view_imf_bz` | nT | southward (negative) Bz feeds aurora |
| `sensor.home_space_view_aurora_chance` | % | see below |
| `sensor.home_space_view_cme_arrival` | time | WSA-Enlil model estimate; typically off by ±10 h. Attribute `cmes`: every CME of the last 10 days with a measured direction, which the card draws from instead of asking NASA itself (not kept in the history) |
| `sensor.home_space_view_earthquake` | magnitude of the latest matching quake | place, time, depth, distance, tsunami flag, link |
| `sensor.home_space_view_iss_pass` | start of the next visible ISS pass | directions, highest point, estimated magnitude, minutes |
| `sensor.home_space_view_next_eclipse` | time of the next eclipse | kind, type, `visible_at_home`; lunar: Moon altitude at the middle; solar: `home_type`, `home_start`, `home_greatest`, `home_end`, `home_magnitude`, `home_obscuration_pct` |
| `sensor.home_space_view_next_launch` | time | rocket, mission, status, window end |
| `sensor.home_space_view_next_close_approach` | time of the next asteroid or comet passing within 10 lunar distances (60 days ahead) | name, distance in km and lunar distances (LD), speed, size (measured, or a range from the brightness H for albedo 0.05–0.25); `approaches`: the next ten; `within_1_ld_100_years`: known objects of about 35 m and up (H < 24) passing inside the Moon's distance in the next 100 years; `orbits`: for the card |
| `sensor.home_space_view_interstellar_objects` | how many are known (3 at the end of 2026) | name, perihelion, eccentricity, speed far from the Sun; `orbits`: for the card |
| `binary_sensor.home_space_view_aurora_visible` | on: aurora possible now | chance ≥ threshold, Sun below −10°, and not overcast if a weather entity is set |
| `binary_sensor.home_space_view_iss_visible` | on during a visible ISS pass | switches at the predicted times |
| `calendar.home_space_view_sky_events` | | eclipses, meteor peaks, new and full Moons, equinoxes and solstices, oppositions, ISS passes, launches, CME arrivals, close approaches inside the Moon's distance (decades ahead for the larger ones) |
| `sensor.home_space_view_command` | the last card command | for the card's `control_entity` |

**What is computed and what is estimated.** Feeds are shown as published. Eclipse times and types, Moon phases,
seasons, oppositions and meteor peaks are computed with low-precision formulas (Meeus, Standish): good to minutes, not
seconds. A solar eclipse as seen from home (start, greatest moment, end, how much of the Sun is covered, the Sun's altitude) comes from the
full Meeus ch. 47 Moon, checked against JPL Horizons and the 2027-08-02 totality at Luxor (6 min 25 s computed, 6 min 23 s published);
under 1 % covered counts as not visible. A meteor shower counts as visible when its radiant gets above 15° in the dark (Sun below −12°).
ISS passes come from SGP4 with the day's elements: a pass is listed as visible when at least a minute of it is sunlit
against a sky darker than −6° Sun altitude; the magnitude is an estimate for a diffusely reflecting sphere. The aurora
chance is OVATION's probability up to 9° poleward of the place, weighted down with distance, a rule of thumb for aurora
low in the poleward sky; attribute `overhead` is OVATION's value straight above. Close-approach times and distances are
JPL's, from orbits integrated with the planets' pull (CNEOS); the card draws the objects from two-body elements, which
place them well enough to see where they are but not the fine geometry of a pass.

## Events

| Event | When | Data |
|---|---|---|
| `home_space_view_earthquake` | a new quake matches the limits | `magnitude`, `place`, `time`, `latitude`, `longitude`, `depth_km`, `distance_km`, `tsunami`, `alert`, `url` |
| `home_space_view_solar_flare` | a flare's peak first reaches the set class | `class`, `begin`, `max`, `end`, `flux` |
| `home_space_view_close_approach` | an object will pass within the alert distance (option, default 1 LD) in the next 7 days: a week ahead, or as soon as a new discovery is listed | `name`, `designation`, `time`, `distance_ld`, `distance_km`, `speed_km_s`, `h`, `diameter_m`, `diameter_min_m`, `diameter_max_m`, `time_uncertainty` |
| `home_space_view_interstellar_object` | the IAU numbers a new interstellar object (4I, 5I, ...); checked daily | `number`, `name`, `perihelion`, `perihelion_au`, `eccentricity`, `speed_km_s` |

No events fire for what is already in the feeds when Home Assistant starts.

## Action: `home_space_view.show`

Flies every Home Space View card whose `control_entity` is `sensor.home_space_view_command` (and, for admin users, every
card listening to the `home_space_view` event). Fields: `view` (earth, sky, moon, mars, solar, or a name to find),
`latitude`/`longitude`, `zoom`, `text` with `marker_minutes`, `find`, and for the sky view `follow`, `pass`, `time`,
`azimuth`, `altitude`; `preset`, `hold`, `card`.

## Examples

Push when aurora may be visible at home (push, not speech):

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.home_space_view_aurora_visible
    to: "on"
actions:
  - action: notify.mobile_app_phone
    data:
      title: Aurora possible
      message: >
        {{ states('sensor.home_space_view_aurora_chance') }} % on the northern horizon,
        Kp {{ states('sensor.home_space_view_kp_index') }}.
```

Ten minutes before a visible ISS pass:

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.home_space_view_iss_pass
      offset: "-00:10:00"
actions:
  - action: notify.mobile_app_phone
    data:
      message: >
        ISS from {{ state_attr('sensor.home_space_view_iss_pass', 'start_direction') }}
        at {{ as_timestamp(states('sensor.home_space_view_iss_pass')) | timestamp_custom('%H:%M') }},
        up to {{ state_attr('sensor.home_space_view_iss_pass', 'visible_max_elevation') }}°.
```

During the pass, turn the card's sky view to follow it:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.home_space_view_iss_visible
    to: "on"
actions:
  - action: home_space_view.show
    data: {view: sky, follow: ISS, hold: 600}
```

A large earthquake: fly the card there with a headline:

```yaml
triggers:
  - trigger: event
    event_type: home_space_view_earthquake
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.magnitude >= 6.5 }}"
actions:
  - action: home_space_view.show
    data:
      view: earth
      latitude: "{{ trigger.event.data.latitude }}"
      longitude: "{{ trigger.event.data.longitude }}"
      zoom: 5
      text: "M{{ trigger.event.data.magnitude }} {{ trigger.event.data.place }}"
      hold: 300
```

The evening before a meteor shower peak, using the calendar trigger:

```yaml
triggers:
  - trigger: calendar
    event: start
    entity_id: calendar.home_space_view_sky_events
    offset: "-12:00:00"
conditions:
  - condition: template
    value_template: "{{ 'ZHR' in trigger.calendar_event.summary }}"
actions:
  - action: notify.mobile_app_phone
    data:
      message: "{{ trigger.calendar_event.summary }}: {{ trigger.calendar_event.description }}"
```

A geomagnetic storm watch for tomorrow:

```yaml
triggers:
  - trigger: template
    value_template: >
      {{ (state_attr('sensor.home_space_view_geomagnetic_storm', 'forecast') or [])
         | selectattr('g', 'ge', 2) | list | count > 0 }}
```

## Credits

Data: NOAA Space Weather Prediction Center, NASA CCMC DONKI, U.S. Geological Survey, The Space Devs, CelesTrak, NASA/JPL
CNEOS close-approach data and the JPL Small-Body Database (no key needed).
Algorithms: Hoots & Roehrich, Spacetrack Report No. 3, and Vallado et al. 2006 (SGP4); J. Meeus, Astronomical
Algorithms; E. M. Standish, Keplerian Elements for Approximate Positions of the Major Planets; IMO meteor shower list.

MIT licence.

Built with Claude Code (Anthropic's AI coding assistant), directed and tested by the author.

If it brightens your dashboard, you can [buy me a coffee on Ko-fi](https://ko-fi.com/ravpie) ☕
