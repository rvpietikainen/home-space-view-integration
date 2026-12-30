"""Near-Earth SGP4 orbit propagator and satellite pass search.

Written for this integration from the published algorithm: Hoots & Roehrich, "Spacetrack Report No. 3" (1980) and
Vallado, Crawford, Hujsak & Kelso, "Revisiting Spacetrack Report #3" (AIAA 2006-6753). WGS-72 constants as used for
NORAD general perturbations element sets. Deep-space objects (period >= 225 min) use the same secular J2 model without
lunar-solar terms; this integration only follows low Earth orbit satellites.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math

from .astro import days, gmst, sun_pos, wrap360

RE = 6378.135
XKE = 60 / math.sqrt(RE**3 / 398600.8)
J2, J3, J4 = 0.001082616, -0.00000253881, -0.00000165597
J3OJ2 = J3 / J2
X2O3 = 2 / 3
TWOPI = 2 * math.pi
VKMS = RE * XKE / 60
R_EARTH = 6371.0


class Satellite:
    """Mean elements from an OMM record (CelesTrak JSON) prepared for propagation."""

    def __init__(self, omm: dict) -> None:
        self.name = omm.get("OBJECT_NAME", "")
        self.norad = int(omm.get("NORAD_CAT_ID", 0))
        epoch = omm["EPOCH"]
        if not epoch.endswith("Z") and "+" not in epoch[10:]:
            epoch += "+00:00"
        self.epoch_dt = datetime.fromisoformat(epoch.replace("Z", "+00:00"))
        self.epoch = self.epoch_dt.timestamp() * 1000
        d2r = math.pi / 180
        no_kozai = float(omm["MEAN_MOTION"]) * TWOPI / 1440
        self.bstar = float(omm.get("BSTAR", 0))
        self.ecco = ecco = float(omm["ECCENTRICITY"])
        self.inclo = float(omm["INCLINATION"]) * d2r
        self.nodeo = float(omm["RA_OF_ASC_NODE"]) * d2r
        self.argpo = float(omm["ARG_OF_PERICENTER"]) * d2r
        self.mo = float(omm["MEAN_ANOMALY"]) * d2r
        eccsq = ecco * ecco
        omeosq = 1 - eccsq
        rteosq = math.sqrt(omeosq)
        cosio = math.cos(self.inclo)
        cosio2 = cosio * cosio
        ak = (XKE / no_kozai) ** X2O3
        d1 = 0.75 * J2 * (3 * cosio2 - 1) / (rteosq * omeosq)
        dl = d1 / (ak * ak)
        adel = ak * (1 - dl * dl - dl * (1 / 3 + 134 * dl * dl / 81))
        dl = d1 / (adel * adel)
        self.no = no_kozai / (1 + dl)
        ao = (XKE / self.no) ** X2O3
        sinio = math.sin(self.inclo)
        po = ao * omeosq
        con42 = 1 - 5 * cosio2
        self.con41 = -con42 - cosio2 - cosio2
        posq = po * po
        rp = ao * (1 - ecco)
        self.cosio, self.sinio = cosio, sinio
        self.deep = TWOPI / self.no >= 225
        self.isimp = rp < 220 / RE + 1 or self.deep
        sfour = 78 / RE + 1
        qzms24 = ((120 - 78) / RE) ** 4
        perige = (rp - 1) * RE
        if perige < 156:
            sfour = 20 if perige < 98 else perige - 78
            qzms24 = ((120 - sfour) / RE) ** 4
            sfour = sfour / RE + 1
        pinvsq = 1 / posq
        tsi = 1 / (ao - sfour)
        self.eta = ao * ecco * tsi
        etasq = self.eta * self.eta
        eeta = ecco * self.eta
        psisq = abs(1 - etasq)
        coef = qzms24 * tsi**4
        coef1 = coef / psisq**3.5
        bstar = 0 if self.deep else self.bstar
        cc2 = coef1 * self.no * (ao * (1 + 1.5 * etasq + eeta * (4 + etasq)) + 0.375 * J2 * tsi / psisq * self.con41 * (8 + 3 * etasq * (8 + etasq)))
        self.cc1 = bstar * cc2
        cc3 = -2 * coef * tsi * J3OJ2 * self.no * sinio / ecco if ecco > 1e-4 else 0
        self.x1mth2 = 1 - cosio2
        self.cc4 = 2 * self.no * coef1 * ao * omeosq * (
            self.eta * (2 + 0.5 * etasq)
            + ecco * (0.5 + 2 * etasq)
            - J2 * tsi / (ao * psisq) * (-3 * self.con41 * (1 - 2 * eeta + etasq * (1.5 - 0.5 * eeta)) + 0.75 * self.x1mth2 * (2 * etasq - eeta * (1 + etasq)) * math.cos(2 * self.argpo))
        )
        self.cc5 = 2 * coef1 * ao * omeosq * (1 + 2.75 * (etasq + eeta) + eeta * etasq)
        cosio4 = cosio2 * cosio2
        temp1 = 1.5 * J2 * pinvsq * self.no
        temp2 = 0.5 * temp1 * J2 * pinvsq
        temp3 = -0.46875 * J4 * pinvsq * pinvsq * self.no
        self.mdot = self.no + 0.5 * temp1 * rteosq * self.con41 + 0.0625 * temp2 * rteosq * (13 - 78 * cosio2 + 137 * cosio4)
        self.argpdot = -0.5 * temp1 * con42 + 0.0625 * temp2 * (7 - 114 * cosio2 + 395 * cosio4) + temp3 * (3 - 36 * cosio2 + 49 * cosio4)
        xhdot1 = -temp1 * cosio
        self.nodedot = xhdot1 + (0.5 * temp2 * (4 - 19 * cosio2) + 2 * temp3 * (3 - 7 * cosio2)) * cosio
        self.omgcof = bstar * cc3 * math.cos(self.argpo)
        self.xmcof = -X2O3 * coef * bstar / eeta if ecco > 1e-4 else 0
        self.nodecf = 3.5 * omeosq * xhdot1 * self.cc1
        self.t2cof = 1.5 * self.cc1
        den = 1 + cosio if abs(cosio + 1) > 1.5e-12 else 1.5e-12
        self.xlcof = -0.25 * J3OJ2 * sinio * (3 + 5 * cosio) / den
        self.aycof = -0.5 * J3OJ2 * sinio
        self.delmo = (1 + self.eta * math.cos(self.mo)) ** 3
        self.sinmao = math.sin(self.mo)
        self.x7thm1 = 7 * cosio2 - 1
        self.d2 = self.d3 = self.d4 = self.t3cof = self.t4cof = self.t5cof = 0.0
        if not self.isimp:
            cc1sq = self.cc1 * self.cc1
            self.d2 = 4 * ao * tsi * cc1sq
            temp = self.d2 * tsi * self.cc1 / 3
            self.d3 = (17 * ao + sfour) * temp
            self.d4 = 0.5 * temp * ao * tsi * (221 * ao + 31 * sfour) * self.cc1
            self.t3cof = self.d2 + 2 * cc1sq
            self.t4cof = 0.25 * (3 * self.d3 + self.cc1 * (12 * self.d2 + 10 * cc1sq))
            self.t5cof = 0.2 * (3 * self.d4 + 12 * self.cc1 * self.d3 + 6 * self.d2 * self.d2 + 15 * cc1sq * (2 * self.d2 + cc1sq))

    def teme(self, ms: float) -> tuple[list[float], list[float]] | None:
        """Position [km] and velocity [km/s] in the TEME frame at a Unix time in milliseconds; None if decayed."""
        s = self
        t = (ms - s.epoch) / 60000
        xmdf = s.mo + s.mdot * t
        argpdf = s.argpo + s.argpdot * t
        nodedf = s.nodeo + s.nodedot * t
        argpm, mm = argpdf, xmdf
        t2 = t * t
        nodem = nodedf + s.nodecf * t2
        tempa = 1 - s.cc1 * t
        tempe = 0 if s.deep else s.bstar * s.cc4 * t
        templ = s.t2cof * t2
        if not s.isimp:
            delomg = s.omgcof * t
            delm = s.xmcof * ((1 + s.eta * math.cos(xmdf)) ** 3 - s.delmo)
            temp = delomg + delm
            mm = xmdf + temp
            argpm = argpdf - temp
            t3 = t2 * t
            t4 = t3 * t
            tempa = tempa - s.d2 * t2 - s.d3 * t3 - s.d4 * t4
            tempe = tempe + s.bstar * s.cc5 * (math.sin(mm) - s.sinmao)
            templ = templ + s.t3cof * t3 + t4 * (s.t4cof + t * s.t5cof)
        am = (XKE / s.no) ** X2O3 * tempa * tempa
        nm = XKE / am**1.5
        em = s.ecco - tempe
        if em >= 1 or em < -0.001 or am < 0.95:
            return None
        em = max(em, 1e-6)
        mm = mm + s.no * templ
        xlm = mm + argpm + nodem
        nodem = math.fmod(nodem, TWOPI)
        argpm = math.fmod(argpm, TWOPI)
        xlm = math.fmod(xlm, TWOPI)
        mm = math.fmod(xlm - argpm - nodem, TWOPI)
        axnl = em * math.cos(argpm)
        temp = 1 / (am * (1 - em * em))
        aynl = em * math.sin(argpm) + temp * s.aycof
        xl = mm + argpm + nodem + temp * s.xlcof * axnl
        u = math.fmod(xl - nodem, TWOPI)
        eo1, tem5, ktr = u, 9999.9, 1
        sineo1 = coseo1 = 0.0
        while abs(tem5) >= 1e-12 and ktr <= 10:
            sineo1, coseo1 = math.sin(eo1), math.cos(eo1)
            tem5 = 1 - coseo1 * axnl - sineo1 * aynl
            tem5 = (u - aynl * coseo1 + axnl * sineo1 - eo1) / tem5
            if abs(tem5) >= 0.95:
                tem5 = 0.95 if tem5 > 0 else -0.95
            eo1 += tem5
            ktr += 1
        ecose = axnl * coseo1 + aynl * sineo1
        esine = axnl * sineo1 - aynl * coseo1
        el2 = axnl * axnl + aynl * aynl
        pl = am * (1 - el2)
        if pl < 0:
            return None
        rl = am * (1 - ecose)
        rdotl = math.sqrt(am) * esine / rl
        rvdotl = math.sqrt(pl) / rl
        betal = math.sqrt(1 - el2)
        temp = esine / (1 + betal)
        sinu = am / rl * (sineo1 - aynl - axnl * temp)
        cosu = am / rl * (coseo1 - axnl + aynl * temp)
        su = math.atan2(sinu, cosu)
        sin2u = (cosu + cosu) * sinu
        cos2u = 1 - 2 * sinu * sinu
        temp = 1 / pl
        temp1 = 0.5 * J2 * temp
        temp2 = temp1 * temp
        mrt = rl * (1 - 1.5 * temp2 * betal * s.con41) + 0.5 * temp1 * s.x1mth2 * cos2u
        su = su - 0.25 * temp2 * s.x7thm1 * sin2u
        xnode = nodem + 1.5 * temp2 * s.cosio * sin2u
        xinc = s.inclo + 1.5 * temp2 * s.cosio * s.sinio * cos2u
        mvt = rdotl - nm * temp1 * s.x1mth2 * sin2u / XKE
        rvdot = rvdotl + nm * temp1 * (s.x1mth2 * cos2u + 1.5 * s.con41) / XKE
        sinsu, cossu = math.sin(su), math.cos(su)
        snod, cnod = math.sin(xnode), math.cos(xnode)
        sini, cosi = math.sin(xinc), math.cos(xinc)
        xmx, xmy = -snod * cosi, cnod * cosi
        ux, uy, uz = xmx * sinsu + cnod * cossu, xmy * sinsu + snod * cossu, sini * sinsu
        vx, vy, vz = xmx * cossu - cnod * sinsu, xmy * cossu - snod * sinsu, sini * cossu
        if mrt < 1:
            return None
        r = [mrt * ux * RE, mrt * uy * RE, mrt * uz * RE]
        v = [(mvt * ux + rvdot * vx) * VKMS, (mvt * uy + rvdot * vy) * VKMS, (mvt * uz + rvdot * vz) * VKMS]
        return r, v

    def ecef(self, ms: float) -> list[float] | None:
        """Earth-fixed position [km]: TEME turned by sidereal time (polar motion ignored)."""
        p = self.teme(ms)
        if p is None:
            return None
        g = -math.radians(gmst(days(ms)))
        x, y, z = p[0]
        return [x * math.cos(g) - y * math.sin(g), x * math.sin(g) + y * math.cos(g), z]


def _ll2v(lat: float, lon: float) -> list[float]:
    a, b = math.radians(lat), math.radians(lon)
    return [math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)]


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def sun_ecef(ms: float) -> list[float]:
    """Unit vector to the Sun in Earth-fixed coordinates."""
    d = days(ms)
    s = sun_pos(d)
    return _ll2v(s["dec"], wrap360(s["ra"] - gmst(d) + 180) - 180)


def in_shadow(r: list[float], sun: list[float]) -> bool:
    """True when a point is inside the Earth's cylindrical shadow."""
    s = _dot(r, sun)
    if s >= 0:
        return False
    perp = [r[i] - sun[i] * s for i in range(3)]
    return math.sqrt(_dot(perp, perp)) < R_EARTH


@dataclass
class Pass:
    """A pass over the observer. Times are Unix milliseconds; vis_* is the part that can be seen."""

    start: float
    end: float
    max_time: float
    max_el: float
    vis_start: float | None = None
    vis_end: float | None = None
    az_start: float = 0.0
    az_end: float = 0.0
    vis_max_el: float = 0.0
    min_range: float = 0.0
    magnitude: float | None = None

    @property
    def visible(self) -> bool:
        return self.vis_start is not None

    def as_dict(self) -> dict:
        def iso(ms):
            return None if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()

        return {
            "start": iso(self.start), "end": iso(self.end), "max_time": iso(self.max_time), "max_elevation": round(self.max_el, 1),
            "visible_start": iso(self.vis_start), "visible_end": iso(self.vis_end), "visible_max_elevation": round(self.vis_max_el, 1),
            "start_azimuth": round(self.az_start), "end_azimuth": round(self.az_end),
            "magnitude": None if self.magnitude is None else round(self.magnitude, 1),
        }


def sun_elevation(ms: float, lat: float, lon: float) -> float:
    return math.degrees(math.asin(max(-1.0, min(1.0, _dot(sun_ecef(ms), _ll2v(lat, lon))))))


def passes(sat: Satellite, lat: float, lon: float, t0: float, hours: float, min_el: float = 10.0, step: float = 20e3, std_mag: float | None = None) -> list[Pass]:
    """Passes above min_el in the next `hours`. The visible part is where the satellite is sunlit and the Sun is below −6°.

    std_mag is the satellite's magnitude at 1000 km range and half phase; with it each visible pass gets a brightness
    estimate for a diffusely reflecting sphere at the closest point of its visible part (an approximation).
    """
    up = _ll2v(lat, lon)
    obs = [R_EARTH * x for x in up]
    east = [-math.sin(math.radians(lon)), math.cos(math.radians(lon)), 0.0]
    north = [up[1] * east[2] - up[2] * east[1], up[2] * east[0] - up[0] * east[2], up[0] * east[1] - up[1] * east[0]]
    out: list[Pass] = []
    cur: Pass | None = None
    t = t0
    while t < t0 + hours * 36e5:
        r = sat.ecef(t)
        if r is None:
            break
        rel = [r[i] - obs[i] for i in range(3)]
        dist = math.sqrt(_dot(rel, rel))
        el = math.degrees(math.asin(_dot(rel, up) / dist))
        if el > 0:
            az = wrap360(math.degrees(math.atan2(_dot(rel, east), _dot(rel, north))))
            if cur is None:
                cur = Pass(start=t, end=t, max_time=t, max_el=el)
            if el > cur.max_el:
                cur.max_el, cur.max_time = el, t
            if el >= min_el:
                sun = sun_ecef(t)
                lit = not in_shadow(r, sun)
                dark = math.degrees(math.asin(_dot(sun, up))) < -6
                if lit and dark:
                    if cur.vis_start is None:
                        cur.vis_start, cur.az_start, cur.min_range = t, az, dist
                    cur.vis_end, cur.az_end = t, az
                    if el > cur.vis_max_el:
                        cur.vis_max_el = el
                    if dist <= cur.min_range:
                        cur.min_range = dist
                        if std_mag is not None:
                            # phase angle at the satellite between the Sun and the observer
                            to_obs = [-x / dist for x in rel]
                            beta = math.acos(max(-1.0, min(1.0, _dot(to_obs, sun))))
                            f = (math.sin(beta) + (math.pi - beta) * math.cos(beta)) / math.pi
                            cur.magnitude = std_mag + 5 * math.log10(dist / 1000) - 2.5 * math.log10(max(f, 1e-4) * math.pi)
            cur.end = t
        elif cur is not None:
            if cur.max_el >= min_el:
                out.append(cur)
            cur = None
        t += step
    return out
