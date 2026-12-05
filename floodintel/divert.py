"""Screening suggestion for where surface water might be taken. NOT a drainage design.

Uses mapped surface drains and water bodies (OpenStreetMap) and a 30 m surface model. It knows nothing
about invert levels, capacity, sewers, land ownership or buried services.
"""
import math

import numpy as np

SEARCH_M = 1500
RIDGE_TOLERANCE_M = 0.5


def metres(a, b):
    return math.hypot((b[0] - a[0]) * 111_320 * math.cos(math.radians(a[1])), (b[1] - a[1]) * 111_320)


def suggest(lon, lat, water, height):
    """water: list of [(lon, lat)] lines; height(lon, lat) -> metres or None outside the elevation grid."""
    here = height(lon, lat)
    candidates = []
    for line in water:
        for a, b in zip(line, line[1:] or line):
            steps = max(1, int(metres(a, b) // 30))
            for t in np.linspace(0, 1, steps + 1):
                p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                d = metres((lon, lat), p)
                if d <= SEARCH_M and height(*p) is not None:
                    candidates.append((d, p))
    candidates.sort()
    nearest = None
    for d, p in candidates:
        end = height(*p)
        path = [height(lon + (p[0] - lon) * t, lat + (p[1] - lat) * t)
                for t in np.linspace(0, 1, max(2, int(d // 30) + 1))]
        rise = max(v for v in path if v is not None) - here
        option = {"to": [round(float(p[1]), 6), round(float(p[0]), 6)], "distance_m": round(d),
                  "fall_m": round(here - end, 1), "rise_on_line_m": round(max(0.0, rise), 1)}
        nearest = nearest or option
        if end < here and rise <= RIDGE_TOLERANCE_M:
            return {**option, "method": "gravity", "steps": [
                f"Survey a route about {option['distance_m']} m towards the mapped drain or water body",
                f"Confirm the fall with levels (surface model suggests {option['fall_m']} m, within its error)",
                "Check the receiving drain's capacity and get the authority's permission",
                "Clear inlets and the channel before the monsoon"]}
    if nearest:
        return {**nearest, "method": "pumping", "steps": [
            "No downhill straight line to a mapped drain was found: plan for temporary or fixed pumping",
            f"Nearest mapped drain or water body is about {nearest['distance_m']} m away",
            "Confirm a permitted discharge point and pump head with a drainage engineer",
            "Raise stock and electrical equipment while this is unresolved"]}
    return {"method": "unknown", "steps": [
        f"No drain or water body is mapped within {SEARCH_M} m",
        "Find the real outlet on site and record it before planning any diversion"]}
