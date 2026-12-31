"""Exochronometer — faithful port of the instrument's phase/geometry math.

Pure stdlib (no MLX, no atproto). Constants and formulas match the React app
exactly (exochronometer/src/utils/{timeUtils,moonPhase,geometry,fadeUtils}.js).

This is the *functional* knowledge Octavia can call — deterministic facts he
can reason about in his own voice, instead of prose he would imitate.

  python exochronometer.py                 # print current state (JSON)
  python exochronometer.py --next 24h      # next marks over 24 hours
"""
from __future__ import annotations
from datetime import datetime, timezone
import math
import json
import sys

# ---------------------------------------------------------------------------
# Epochs (UTC) — identical to the React app
# ---------------------------------------------------------------------------
# "Meeting of sun and moon" of December 2014. JS: Date.UTC(2014, 11, 22, 1, 36)
PHASE_EPOCH_MS = 1419212160000.0   # 2014-12-22 01:36:00 UTC (new moon)
# December solstice 2014. JS: Date.UTC(2014, 11, 21, 23, 3)
SOLSTICE_2014_MS = 1419202980000.0  # 2014-12-21 23:03:00 UTC

TROPICAL_YEAR_DAYS = 365.24219
DAY_MS = 86400000.0
YEAR_MS = TROPICAL_YEAR_DAYS * DAY_MS
HOUR_MS = 3600000.0
MINUTE_MS = 60000.0
SYNODIC_MONTH_DAYS = 29.530588853
SYNODIC_MONTH_MS = SYNODIC_MONTH_DAYS * DAY_MS
QUARTER_MOON_MS = SYNODIC_MONTH_MS / 4.0

FADE_FRACTION = 0.03          # 3% of a cycle -> ±10.8° cosine window
FADE_DEGREES = FADE_FRACTION * 360.0


def now_ms() -> float:
    return datetime.now(timezone.utc).timestamp() * 1000.0


def _frac_cycle(t: float, anchor_ms: float, cycle_ms: float) -> float:
    """0..1 position of t within a cycle anchored at anchor_ms."""
    return ((t - anchor_ms) / cycle_ms) % 1.0


def year_degree(t: float) -> float:
    return _frac_cycle(t, SOLSTICE_2014_MS, YEAR_MS) * 360.0


def moon_degree(t: float) -> float:
    return _frac_cycle(t, PHASE_EPOCH_MS, SYNODIC_MONTH_MS) * 360.0


def quarter_moon_degree(t: float) -> float:
    return _frac_cycle(t, PHASE_EPOCH_MS, QUARTER_MOON_MS) * 360.0


def day_degree(t: float) -> float:
    # Unix epoch (0) IS UTC midnight, so the modulo is the UTC day phase.
    return ((t % DAY_MS) / DAY_MS) * 360.0


def hour_degree(t: float) -> float:
    return ((t % HOUR_MS) / HOUR_MS) * 360.0


def minute_degree(t: float) -> float:
    return ((t % MINUTE_MS) / MINUTE_MS) * 360.0


# Unified view: every circle is degree(t) = frac((t - anchor)/cycle) * 360.
# day/hour/minute are anchored at the Unix epoch (a UTC midnight).
CIRCLES = [
    ("year",        "ONE YEAR",     year_degree,        YEAR_MS,        SOLSTICE_2014_MS),
    ("moon",        "MOON CYCLE",   moon_degree,        SYNODIC_MONTH_MS, PHASE_EPOCH_MS),
    ("quarterMoon", "1/4 MOON",     quarter_moon_degree, QUARTER_MOON_MS, PHASE_EPOCH_MS),
    ("day",         "ONE DAY",      day_degree,         DAY_MS,         0.0),
    ("hour",        "ONE HOUR",     hour_degree,        HOUR_MS,        0.0),
    ("minute",      "ONE MINUTE",   minute_degree,      MINUTE_MS,      0.0),
]
CIRCLE_BY_ID = {c[0]: c for c in CIRCLES}


# ---------------------------------------------------------------------------
# Geometry (port of utils/geometry.js)
# ---------------------------------------------------------------------------
def gcd(a: int, b: int) -> int:
    a, b = abs(int(a)), abs(int(b))
    while b:
        a, b = b, a % b
    return a


def geometry_list(min_div: int = 3, max_div: int = 8) -> list[dict]:
    """Valid {n/k} shapes: skip in [1, n), skip < n/2, gcd(n, skip) == 1."""
    shapes = []
    for div in range(min_div, max_div + 1):
        for skip in range(1, div):
            if skip >= div / 2:
                continue
            if gcd(div, skip) != 1:
                continue
            shapes.append({
                "divisions": div,
                "skip": skip,
                "regular": skip == 1,
                "node_spacing": 360.0 / div,
                "name": f"{{{div}/{skip}}}",
            })
    return shapes


def node_degrees(divisions: int) -> list[float]:
    return [i * 360.0 / divisions for i in range(divisions)]


def circular_distance(a: float, b: float) -> float:
    d = a - b
    if d > 180:
        d -= 360
    if d < -180:
        d += 360
    return abs(d)


def geometry_opacity(current_deg: float, target_deg: float,
                     fade_fraction: float = FADE_FRACTION) -> float:
    """Cosine-eased opacity; peaks at 1.0 on the vertex, 0 beyond the window."""
    window = fade_fraction * 360.0
    dist = circular_distance(current_deg, target_deg)
    if dist > window:
        return 0.0
    return math.cos((dist / window) * (math.pi / 2))


def regular_opacity(current_deg: float, divisions: int) -> float:
    return max(geometry_opacity(current_deg, nd) for nd in node_degrees(divisions))


def winding_opacity(t: float, current_deg: float, cycle_ms: float,
                    epoch_deg: float, divisions: int, skip: int,
                    fade_fraction: float = FADE_FRACTION) -> float:
    """Star-polygon opacity, epoch-anchored 1-in-k rotation gate (fadeUtils.js)."""
    total = skip * cycle_ms
    cycle_boundary = t - (current_deg / 360.0) * cycle_ms
    epoch_boundary = PHASE_EPOCH_MS - (epoch_deg / 360.0) * cycle_ms
    cycle_index = round((cycle_boundary - epoch_boundary) / cycle_ms)
    rotation = ((cycle_index % skip) + skip) % skip
    k_start = cycle_boundary - rotation * cycle_ms
    offset = t - k_start
    fade_ms = fade_fraction * cycle_ms
    best = 0.0
    for step in range(divisions):
        visit = step * total / divisions
        delta = offset - visit
        if delta > total / 2:
            delta -= total
        if delta < -total / 2:
            delta += total
        if abs(delta) <= fade_ms:
            op = math.cos((delta / fade_ms) * (math.pi / 2))
            best = max(best, op)
    return best


def epoch_degree(circle_id: str) -> float:
    _id, _label, getter, _cycle, _anchor = CIRCLE_BY_ID[circle_id]
    return getter(PHASE_EPOCH_MS)


def active_geometries(t: float, circle_id: str, min_div: int = 3,
                      max_div: int = 8, threshold: float = 0.001) -> list[dict]:
    """Which shapes are lit on a given circle at time t, with opacity."""
    _id, _label, getter, cycle_ms, _anchor = CIRCLE_BY_ID[circle_id]
    deg = getter(t)
    ed = epoch_degree(circle_id)
    active = []
    for g in geometry_list(min_div, max_div):
        if g["regular"]:
            op = regular_opacity(deg, g["divisions"])
        else:
            op = winding_opacity(t, deg, cycle_ms, ed, g["divisions"], g["skip"])
        if op > threshold:
            active.append({**g, "opacity": round(op, 4), "degree": round(deg, 2)})
    return sorted(active, key=lambda x: -x["opacity"])


# ---------------------------------------------------------------------------
# Marks — the closed-form instants the indicator coincides with a vertex.
# A mark on circle c with regular polygon {n/1} is at
#   t = anchor + (i/n + m) * cycle,  i in 0..n-1, m integer.
# ---------------------------------------------------------------------------
def marks_in_range(circle_id: str, divisions: int, t0: float, t1: float) -> list[float]:
    """Regular-polygon {n/1} mark timestamps within [t0, t1]."""
    _id, _label, getter, cycle_ms, anchor = CIRCLE_BY_ID[circle_id]
    out = []
    for i in range(divisions):
        phase = i / divisions
        # smallest m such that anchor + (phase + m)*cycle >= t0
        m = math.ceil((t0 - anchor) / cycle_ms - phase)
        t = anchor + (phase + m) * cycle_ms
        while t <= t1:
            out.append(t)
            m += 1
            t = anchor + (phase + m) * cycle_ms
    return sorted(out)


def next_mark(circle_id: str, divisions: int, t: float) -> tuple[float, int]:
    """Timestamp + node index of the next {n/1} mark strictly after t."""
    _id, _label, getter, cycle_ms, anchor = CIRCLE_BY_ID[circle_id]
    best, best_i = None, None
    for i in range(divisions):
        phase = i / divisions
        m = math.floor((t - anchor) / cycle_ms - phase)
        cand = anchor + (phase + m) * cycle_ms
        if cand <= t:
            cand = anchor + (phase + m + 1) * cycle_ms
        if best is None or cand < best:
            best, best_i = cand, i
    return best, best_i


def find_convergences(t0: float, t1: float, tolerance_ms: float = 30000.0,
                      pairs=None) -> list[dict]:
    """Coincidences of marks across two circles (a "meaningful event").

    Default pairs compare the day circle against every other circle at the
    {3/1}..{8/1} regular division. Marks within `tolerance_ms` of each other
    are a convergence.
    """
    if pairs is None:
        pairs = []
        for n in range(3, 9):
            pairs.append((("day", n), ("hour", n)))
            pairs.append((("day", n), ("year", n)))
            pairs.append((("day", n), ("moon", n)))
    out = []
    for (c1, n1), (c2, n2) in pairs:
        m1 = marks_in_range(c1, n1, t0, t1)
        m2 = marks_in_range(c2, n2, t0, t1)
        for a in m1:
            for b in m2:
                if abs(a - b) <= tolerance_ms and a != b:
                    out.append({
                        "time_ms": (a + b) / 2.0,
                        "a": {"circle": c1, "divisions": n1, "time_ms": a},
                        "b": {"circle": c2, "divisions": n2, "time_ms": b},
                    })
    out.sort(key=lambda x: x["time_ms"])
    return out


# ---------------------------------------------------------------------------
# State summaries (structured facts, not prose)
# ---------------------------------------------------------------------------
def _iso(t_ms: float) -> str:
    return datetime.fromtimestamp(t_ms / 1000.0, tz=timezone.utc).isoformat()


def state(t: float = None, min_div: int = 3, max_div: int = 8) -> dict:
    t = t if t is not None else now_ms()
    circles = {}
    for cid, label, getter, cycle_ms, anchor in CIRCLES:
        deg = getter(t)
        circles[cid] = {
            "label": label,
            "degree": round(deg, 3),
            "active": active_geometries(t, cid, min_div, max_div),
        }
    return {
        "time_utc": _iso(t),
        "circles": circles,
    }


def state_text(t: float = None) -> str:
    """Compact, structured fact block — injected as data, worded by the model."""
    s = state(t)
    lines = [f"Exochronometer state @ {s['time_utc']} (UTC):"]
    for cid, info in s["circles"].items():
        deg = info["degree"]
        act = ", ".join(f"{g['name']}@{g['opacity']}" for g in info["active"])
        act = act if act else "—"
        lines.append(f"  {info['label']:12s} {deg:7.2f}°   active: {act}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Moon phase names (port of MoonPhase.phaseName)
# ---------------------------------------------------------------------------
def moon_phase_name(phase: float) -> str:
    if phase < 0.0625:
        return "New Moon"
    if phase < 0.1875:
        return "Waxing Crescent"
    if phase < 0.3125:
        return "First Quarter"
    if phase < 0.4375:
        return "Waxing Gibbous"
    if phase < 0.5625:
        return "Full Moon"
    if phase < 0.6875:
        return "Waning Gibbous"
    if phase < 0.8125:
        return "Last Quarter"
    if phase < 0.9375:
        return "Waning Crescent"
    return "New Moon"


# ---------------------------------------------------------------------------
# The PeakCalendar — the year circle's geometric-peak calendar.
# Port of ExochronometerCore/PeakCalendar.swift (Farey_8 → 22 months).
# ---------------------------------------------------------------------------
def _peak_farey8() -> list[tuple[int, int]]:
    """Every reduced fraction p/q (q in 1..8, 0 <= p < q), ascending."""
    reduced: list[tuple[int, int]] = []
    seen = set()
    for q in range(1, 9):
        for p in range(0, q):
            g = gcd(p, q)
            rp, rq = p // g, q // g
            v = rp / rq
            if v not in seen:
                seen.add(v)
                reduced.append((rp, rq))
    reduced.sort(key=lambda f: f[0] / f[1])
    return reduced


def _peak_root_name(q: int) -> str:
    return {3: "Tert", 4: "Quart", 5: "Quint", 6: "Hex", 7: "Sept", 8: "Oct"}.get(q, "")


def _peak_suffix_name(p: int) -> str:
    return {1: "one", 2: "ava", 3: "is", 4: "yr", 5: "une", 6: "em", 7: "oz"}.get(p, "")


def _peak_name(p: int, q: int) -> str:
    if q == 1:
        return "Initia"
    if q == 2:
        return "Meridia"
    return _peak_root_name(q) + _peak_suffix_name(p)


def _peak_root_letter(q: int) -> str:
    return {3: "T", 4: "Q", 5: "Q", 6: "H", 7: "S", 8: "O"}.get(q, "")


def _peak_suffix_letter(p: int) -> str:
    # '-oz' takes Z because its natural 'O' collides with '-one'.
    return {1: "O", 2: "A", 3: "I", 4: "Y", 5: "U", 6: "E", 7: "Z"}.get(p, "")


def _peak_shorthand(p: int, q: int) -> str:
    if q == 1:
        return "IN"
    if q == 2:
        return "ME"
    if q == 4:
        # Quart's peaks (numerators 1, 3) both collide with a Quint peak, so it
        # always carries the 'R' of quaRt.
        return "QR" + _peak_suffix_letter(p)
    if q == 5:
        # Quint disambiguates only on the numerators Quart also has.
        return ("QN" if p in (1, 3) else "Q") + _peak_suffix_letter(p)
    return _peak_root_letter(q) + _peak_suffix_letter(p)


def build_peak_months() -> list[dict]:
    fracs = _peak_farey8()
    months = []
    for i, (p, q) in enumerate(fracs):
        start = p / q
        end = fracs[i + 1][0] / fracs[i + 1][1] if i + 1 < len(fracs) else 1.0
        months.append({
            "number": i + 1,
            "name": _peak_name(p, q),
            "shorthand": _peak_shorthand(p, q),
            "numerator": p,
            "harmonic": q,
            "opening_degree": start * 360.0,
            "length_days": (end - start) * TROPICAL_YEAR_DAYS,
            "coinciding_harmonics": [h for h in range(3, 9) if h % q == 0],
            "fraction_label": f"{p}/{q}",
        })
    return months


PEAK_MONTHS = build_peak_months()


def peak_calendar_position(t: float) -> dict:
    """Which exochronometer month/day an instant falls in (solstice-anchored)."""
    frac = (year_degree(t) / 360.0) % 1.0
    index = 0
    for i, m in enumerate(PEAK_MONTHS):
        if m["opening_degree"] / 360.0 <= frac:
            index = i
        else:
            break
    m = PEAK_MONTHS[index]
    start = m["opening_degree"] / 360.0
    end = (PEAK_MONTHS[index + 1]["opening_degree"] / 360.0
           if index + 1 < len(PEAK_MONTHS) else 1.0)
    days_elapsed = (frac - start) * TROPICAL_YEAR_DAYS
    day = max(1, int(days_elapsed) + 1)
    through = (frac - start) / (end - start) if end > start else 0.0
    next_m = PEAK_MONTHS[index + 1] if index + 1 < len(PEAK_MONTHS) else PEAK_MONTHS[0]
    return {
        "month_number": m["number"],
        "month_name": m["name"],
        "shorthand": m["shorthand"],
        "day_of_month": day,
        "fraction_through_month": round(through, 4),
        "opening_fraction": m["fraction_label"],
        "coinciding_harmonics": m["coinciding_harmonics"],
        "next_month": next_m["name"],
    }


def moment(t: float = None) -> dict:
    """The complete instrument reading at an instant: standard calendar,
    exochronometer calendar, moon phase, and all six circle angles. Pass `t`
    (epoch ms) to read any moment — past, present, or future (time travel)."""
    t = t if t is not None else now_ms()
    dt_utc = datetime.fromtimestamp(t / 1000.0, tz=timezone.utc)
    dt_local = dt_utc.astimezone()
    phase = (moon_degree(t) / 360.0) % 1.0
    angles = {cid: round(getter(t), 3) for cid, _l, getter, _c, _a in CIRCLES}
    active = {}
    for cid, _l, _getter, _c, _a in CIRCLES:
        active[cid] = [f"{g['name']}@{g['opacity']}"
                       for g in active_geometries(t, cid)]
    return {
        "time_ms": t,
        "utc_iso": dt_utc.isoformat(timespec="seconds"),
        "local_iso": dt_local.isoformat(timespec="seconds"),
        "weekday": dt_local.strftime("%A"),
        "standard_calendar": {
            "date": dt_local.strftime("%Y-%m-%d"),
            "time": dt_local.strftime("%H:%M:%S"),
            "weekday": dt_local.strftime("%A"),
            "timezone": dt_local.strftime("%Z"),
        },
        "exo_calendar": peak_calendar_position(t),
        "moon_phase": moon_phase_name(phase),
        "angles_degrees": angles,
        "active_geometries": active,
    }


def moment_text(t: float = None) -> str:
    """One compact, structured line-block for the model's context."""
    m = moment(t)
    ang = m["angles_degrees"]
    ec = m["exo_calendar"]
    sc = m["standard_calendar"]
    lines = [f"Exochronometer moment @ {m['local_iso']} ({m['weekday']}):"]
    lines.append(f"  standard: {sc['date']} {sc['weekday']} "
                 f"{sc['time']} {sc['timezone']}")
    lines.append(f"  exo calendar: {ec['month_name']} ({ec['shorthand']}), "
                 f"day {ec['day_of_month']} of month "
                 f"({ec['fraction_through_month']*100:.1f}% through) → "
                 f"next {ec['next_month']}")
    lines.append(f"  moon: {m['moon_phase']}")
    lines.append(f"  angles: year {ang['year']}° · moon {ang['moon']}° · "
                 f"quarterMoon {ang['quarterMoon']}° · day {ang['day']}° · "
                 f"hour {ang['hour']}° · minute {ang['minute']}°")
    return "\n".join(lines)


if __name__ == "__main__":
    t = now_ms()
    if "--next" in sys.argv:
        idx = sys.argv.index("--next")
        horizon_h = float(sys.argv[idx + 1][:-1]) if idx + 1 < len(sys.argv) else 24.0
        horizon_ms = horizon_h * HOUR_MS
        print(f"# Next regular-polygon marks over {horizon_h}h from now:")
        for cid, _label, _getter, _cycle, _anchor in CIRCLES:
            for n in (3, 4, 5, 6, 7, 8):
                nm, _ = next_mark(cid, n, t)
                if nm <= t + horizon_ms:
                    print(f"  {cid:12s} {{{n}/1}} -> {_iso(nm)}")
    else:
        print(json.dumps(state(t), indent=2))
