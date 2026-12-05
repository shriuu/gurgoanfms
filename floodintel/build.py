"""Turn raw data into data/processed/<area>.json."""
import json
import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import from_bounds

from . import scoring, terrain, weather
from .areas import AREAS

ROOT = Path(__file__).resolve().parent.parent
RAW, OUT = ROOT / "data" / "raw", ROOT / "data" / "processed"
BUFFER_DEG = 0.02  # about 2 km of context around each box


def load_dem(bbox):
    s, w, n, e = bbox
    s, w, n, e = s - BUFFER_DEG, w - BUFFER_DEG, n + BUFFER_DEG, e + BUFFER_DEG
    tiles = [rasterio.open(RAW / f"dem_E0{lon}.tif") for lon in (76, 77)]
    try:
        from rasterio.merge import merge
        data, tf = merge(tiles, bounds=(w, s, e, n), nodata=-9999)
    finally:
        for t in tiles:
            t.close()
    dem = data[0].astype(float)
    if (dem == -9999).any():
        raise ValueError("DEM does not cover the area")
    dy = abs(tf.e) * 111_320
    dx = abs(tf.a) * 111_320 * math.cos(math.radians((s + n) / 2))
    return dem, tf, dy, dx


def in_polygon(x, y, ring):
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def segment_distance_m(p, a, b):
    k = 111_320 * math.cos(math.radians(p[1]))
    ax, ay = (a[0] - p[0]) * k, (a[1] - p[1]) * 111_320
    bx, by = (b[0] - p[0]) * k, (b[1] - p[1]) * 111_320
    vx, vy = bx - ax, by - ay
    t = 0 if vx == vy == 0 else max(0, min(1, -(ax * vx + ay * vy) / (vx * vx + vy * vy)))
    return math.hypot(ax + t * vx, ay + t * vy)


def nearest_m(p, starts, ends):
    """Distance in metres from p=(lon, lat) to the nearest segment; None if there are none."""
    if not len(starts):
        return None
    k = np.array([111_320 * math.cos(math.radians(p[1])), 111_320])
    a, b = (starts - p) * k, (ends - p) * k
    v = b - a
    t = np.clip(-(a * v).sum(1) / np.maximum((v * v).sum(1), 1e-9), 0, 1)
    return float(np.hypot(*(a + t[:, None] * v).T).min())


def segments(lines):
    pairs = [(a, b) for g in lines for a, b in zip(g, g[1:])]
    return (np.array([p[0] for p in pairs], float).reshape(-1, 2),
            np.array([p[1] for p in pairs], float).reshape(-1, 2))


def coords(way):
    return [(round(g["lon"], 6), round(g["lat"], 6)) for g in way.get("geometry", [])]


def build_area(area):
    bbox = AREAS[area]["bbox"]
    dem, tf, dy, dx = load_dem(bbox)
    layers = terrain.analyse(dem, dy, dx)
    osm = json.loads((RAW / f"osm_{area}.json").read_text())
    ways = [(w.get("tags", {}), coords(w), w["id"]) for w in osm["elements"] if w["type"] == "way"]
    industrial = [g for t, g, _ in ways if t.get("landuse") == "industrial" and len(g) > 2]
    drains = [g for t, g, _ in ways if "waterway" in t or t.get("natural") == "water"]
    roads = [g for t, g, _ in ways if "highway" in t]
    ring = max(1, round(30 / dy))
    drain_segments = segments(drains)

    def cell(lon, lat):
        col, row = ~tf * (lon, lat)
        return min(max(int(row), 0), dem.shape[0] - 1), min(max(int(col), 0), dem.shape[1] - 1)

    facilities, total_buildings = [], 0
    s, w, n, e = bbox
    for tags, geom, osm_id in ways:
        if "building" not in tags or len(geom) < 3:
            continue
        total_buildings += 1
        lon = sum(p[0] for p in geom) / len(geom)
        lat = sum(p[1] for p in geom) / len(geom)
        if not (s <= lat <= n and w <= lon <= e):
            continue
        by_tag = tags["building"] in ("industrial", "warehouse", "factory", "manufacture")
        if not (by_tag or any(in_polygon(lon, lat, z) for z in industrial)):
            continue
        cells = [cell(*p) for p in geom] + [cell(lon, lat)]
        r0, r1 = min(c[0] for c in cells) - ring, max(c[0] for c in cells) + ring + 1
        c0, c1 = min(c[1] for c in cells) - ring, max(c[1] for c in cells) + ring + 1
        win = (slice(max(r0, 0), r1), slice(max(c0, 0), c1))
        dist = nearest_m((lon, lat), *drain_segments)
        facilities.append({
            "id": f"{area}-{osm_id}", "osm_id": osm_id, "name": tags.get("name"),
            "lon": round(lon, 6), "lat": round(lat, 6), "geometry": geom,
            "elevation_m": round(float(dem[cell(lon, lat)]), 1),
            "depression_m": round(float(layers["depth"][win].max()), 2),
            "relief_m": round(float(np.median(layers["relief"][win])), 2),
            "flow_cells": int(layers["acc"][win].max()),
            "drain_m": None if dist is None else round(dist),
        })
    scoring.score(facilities)
    for f in facilities:
        f["actions"] = scoring.actions(f)
    facilities.sort(key=lambda f: -f["score"])

    citywide = AREAS[area].get("citywide", False)
    min_depth = 1.0 if citywide else 0.5
    ponds = []
    for r, c in zip(*np.nonzero(layers["depth"] >= min_depth)):
        lon, lat = tf * (c + 0.5, r + 0.5)
        if s <= lat <= n and w <= lon <= e:
            ponds.append([round(lon, 6), round(lat, 6), round(float(layers["depth"][r, c]), 2)])

    history = json.loads((RAW / f"history_{area}.json").read_text())
    top, count = weather.heavy_days(history["daily"]["time"], history["daily"]["precipitation_sum"])
    return {
        "id": area, "name": AREAS[area]["name"], "bbox": bbox,
        "facilities": facilities, "industrial_areas": industrial, "ponds": ponds, "citywide": citywide, "min_depth_m": min_depth, "cell_deg": [abs(tf.a), abs(tf.e)],
        "roads": roads, "water": drains,
        "rain_history": {"from": history["daily"]["time"][0], "to": history["daily"]["time"][-1],
                         "heavy_day_count": count, "top": top},
        "coverage": {"osm_buildings": total_buildings, "industrial_buildings_scored": len(facilities),
                     "mapped_water_features": len(drains), "osm_retrieved": osm.get("_retrieved")},
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for area in AREAS:
        result = build_area(area)
        (OUT / f"{area}.json").write_text(json.dumps(result))
        print(area, result["coverage"], "ponds", len(result["ponds"]),
              "heavy days", result["rain_history"]["heavy_day_count"])


if __name__ == "__main__":
    main()
