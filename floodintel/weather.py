"""Rainfall watch. This reports WEATHER FORECAST only, never predicted or observed inundation."""

# India Meteorological Department 24 h rainfall categories (mm). Confirm against current IMD guidance.
DAILY = [(204.5, "extremely heavy"), (115.6, "very heavy"), (64.5, "heavy")]
HOURLY_INTENSE_MM = 20.0  # assumption, not calibrated for any site


def category(mm_24h):
    return next((name for limit, name in DAILY if mm_24h >= limit), None)


def watch(times, values):
    """Summarise an hourly forecast into calendar days with a watch level."""
    days = {}
    for t, v in zip(times, values):
        days.setdefault(t[:10], []).append(v)
    out = []
    for day, hours in days.items():
        known = [v for v in hours if v is not None]
        if not known:
            out.append({"date": day, "total_mm": None, "peak_mm_h": None, "level": "no data"})
            continue
        total, peak = sum(known), max(known)
        cat = category(total)
        level = "prepare" if cat or peak >= HOURLY_INTENSE_MM else "monitor" if total >= 15 else "none"
        out.append({"date": day, "total_mm": round(total, 1), "peak_mm_h": round(peak, 1),
                    "category": cat, "level": level, "complete": len(known) == 24})
    return out


def heavy_days(times, values, top=15):
    rows = [{"date": t, "mm": v, "category": category(v)}
            for t, v in zip(times, values) if v is not None and category(v)]
    return sorted(rows, key=lambda r: -r["mm"])[:top], len(rows)
