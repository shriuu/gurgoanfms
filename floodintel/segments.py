"""Gurugram sectors as map segments.

Outlines come from OpenStreetMap boundaries where mapped (not verified against official records).
A sector known only by a centre point gets the unclaimed ground nearest that point, within
APPROX_RADIUS_M, and is flagged approximate.
"""
import json
import math
import re

import numpy as np

NAME = re.compile(r"^Sector[ -]*(\d+) ?([A-Za-z]?)$")
APPROX_RADIUS_M = 700


def sector_name(tags):
    m = NAME.match(tags.get("name", "").strip())
    return f"Sector {int(m[1])}{m[2].upper()}" if m else None


def assemble(lines):
    """Join way pieces end to end into closed rings; pieces that never close are dropped."""
    pool, rings = [list(x) for x in lines if len(x) > 1], []
    while pool:
        ring = pool.pop()
        while ring[0] != ring[-1]:
            for i, other in enumerate(pool):
                if other[0] == ring[-1] or other[-1] == ring[-1]:
                    ring += other[1:] if other[0] == ring[-1] else other[::-1][1:]
                    pool.pop(i)
                    break
            else:
                break
        if ring[0] == ring[-1] and len(ring) > 3:
            rings.append(ring)
    return rings


def place_name(name, lon, lat):
    """Tell apart repeated sector numbers. Both limits are assumptions from the mapped positions.

    Returns None for Delhi (Dwarka) sectors north of the city.
    """
    if lat > 28.537:
        return None
    number = int(re.search(r"\d+", name)[0])
    if number <= 24 and lat < 28.41 and lon < 76.97:
        return f"{name} (IMT Manesar)"
    return name


def parse(osm):
    """Return (outlined, points): [(name, rings)] and [(name, lon, lat)] for sectors without outlines."""
    line = lambda g: [(p["lon"], p["lat"]) for p in g]
    outlined, points = [], []
    for el in osm["elements"]:
        tags = el.get("tags", {})
        name = sector_name(tags)
        area_like = tags.get("boundary") == "administrative" or tags.get("place") or tags.get("landuse")
        if not name:
            continue
        if el["type"] == "relation" and area_like:
            rings = assemble([line(m["geometry"]) for m in el.get("members", [])
                              if m.get("role") != "inner" and m.get("geometry")])
            if rings:
                outlined.append((name, rings))
        elif el["type"] == "way" and area_like:
            rings = assemble([line(el["geometry"])])
            if rings:
                outlined.append((name, rings))
        elif el["type"] == "node" and tags.get("place"):
            points.append((name, el["lon"], el["lat"]))
    merged = {}
    for name, rings in outlined:
        pts = [p for ring in rings for p in ring]
        key = place_name(name, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        if key:
            merged.setdefault(key, []).extend(rings)
    outlined = list(merged.items())
    points = [(place_name(n, x, y), x, y) for n, x, y in points]
    points = [p for p in points if p[0]]
    have = {n for n, _ in outlined}
    first = {}
    for n, lon, lat in points:
        if n not in have:
            first.setdefault(n, (n, lon, lat))
    return outlined, list(first.values())


def contains(ring, x, y):
    """Vectorised even-odd point-in-polygon."""
    inside = np.zeros(x.shape, bool)
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if y1 != y2:
            inside ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return inside


def label_cells(outlined, points, lons, lats):
    labels = np.full(lons.shape, -1)
    for k, (_, rings) in enumerate(outlined):
        for ring in rings:
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            near = (lons >= min(xs)) & (lons <= max(xs)) & (lats >= min(ys)) & (lats <= max(ys))
            hit = np.zeros(lons.shape, bool)
            hit[near] = contains(ring, lons[near], lats[near])
            labels[hit & (labels < 0)] = k
    best = np.full(lons.shape, float(APPROX_RADIUS_M))
    free = labels < 0
    for k, (_, lon, lat) in enumerate(points, len(outlined)):
        d = np.hypot((lons - lon) * 111_320 * math.cos(math.radians(lat)), (lats - lat) * 111_320)
        closer = free & (d < best)
        labels[closer], best[closer] = k, d[closer]
    return labels


def outline(mask, lons, lats):
    """Rectangles (one per row run) covering an approximate sector, for drawing."""
    half_x = abs(lons[0, 1] - lons[0, 0]) / 2
    half_y = abs(lats[1, 0] - lats[0, 0]) / 2
    rings = []
    for r in np.nonzero(mask.any(axis=1))[0]:
        cols = np.nonzero(mask[r])[0]
        for run in np.split(cols, np.nonzero(np.diff(cols) > 1)[0] + 1):
            w, e = float(lons[r, run[0]] - half_x), float(lons[r, run[-1]] + half_x)
            s, n = float(lats[r, 0] - half_y), float(lats[r, 0] + half_y)
            rings.append([(w, s), (e, s), (e, n), (w, n)])
    return rings


def make(osm, bbox, lons, lats, elevation, depth, facilities):
    """lons/lats/elevation/depth are 2-D DEM grids; facilities carry lon, lat, score, name."""
    s, w, n, e = bbox
    outlined, points = parse(osm)
    labels = label_cells(outlined, points, lons, lats)
    labels[~((lons >= w) & (lons <= e) & (lats >= s) & (lats <= n))] = -1
    names = [x[0] for x in outlined] + [x[0] for x in points]

    owner = {}
    if facilities:
        fx = np.array([f["lon"] for f in facilities])
        fy = np.array([f["lat"] for f in facilities])
        for f, k in zip(facilities, label_cells(outlined, points, fx, fy)):
            owner.setdefault(int(k), []).append(f)

    brief = lambda f: {"name": f.get("name") or f"Unnamed {f['osm_id']}", "score": f["score"]}
    out = []
    for k in np.unique(labels[labels >= 0]):
        k = int(k)
        m = labels == k
        if m.sum() < 20:  # slivers cut off by the area box
            continue
        approximate = k >= len(outlined)
        rings = outline(m, lons, lats) if approximate else outlined[k][1]
        found = sorted(owner.get(k, []), key=lambda f: f["score"])
        all_points = [p for ring in rings for p in ring]
        out.append({
            "id": names[k], "approximate": approximate,
            "rings": [[[round(float(y), 6), round(float(x), 6)] for x, y in ring] for ring in rings],
            "bounds": [[min(p[1] for p in all_points), min(p[0] for p in all_points)],
                       [max(p[1] for p in all_points), max(p[0] for p in all_points)]],
            "highest_m": round(float(elevation[m].max()), 1), "lowest_m": round(float(elevation[m].min()), 1),
            "depression_pct": round(100 * float((depth[m] >= 0.5).mean()), 1),
            "buildings": len(found),
            "highest_building": brief(found[-1]) if found else None,
            "lowest_building": brief(found[0]) if found else None,
        })
    for position, seg in enumerate(sorted(out, key=lambda x: -x["depression_pct"]), 1):
        seg["rank"] = position
    return out


def load(path):
    return json.loads(path.read_text())
