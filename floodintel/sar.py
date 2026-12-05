"""Sentinel-1 open-water change detection (threshold method). SATELLITE OBSERVATION, not ground truth.

Smooth dry surfaces and radar shadow can look like water; water between buildings is often invisible.
"""
import json
import urllib.request

import numpy as np
import rasterio
from rasterio.warp import transform, transform_bounds
from rasterio.windows import Window, from_bounds

from . import build, fetch
from .areas import AREAS

DIR = build.ROOT / "data" / "sar"
API = "https://planetarycomputer.microsoft.com/api"
ORBIT = 27  # one orbit only, so viewing geometry matches
WATER_DB, DROP_DB, MIN_PIXELS = -17.0, 3.0, 5  # uncalibrated assumptions
YEARS = {
    "2025": {"baseline": ["2025-05-06", "2025-05-18", "2025-05-30"], "control": "2025-06-11",
             "events": ["2025-08-10", "2025-09-03", "2025-09-15"]},
    "2026": {"baseline": ["2026-05-01", "2026-05-13", "2026-05-25"], "control": "2026-06-06",
             "events": ["2026-08-12", "2026-08-24", "2026-09-05"]},
}


def scene_href(date):
    body = {"collections": ["sentinel-1-rtc"], "bbox": [76.76, 28.34, 77.13, 28.55],
            "datetime": f"{date}T00:00:00Z/{date}T23:59:59Z",
            "query": {"sat:relative_orbit": {"eq": ORBIT}}}
    req = urllib.request.Request(API + "/stac/v1/search", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **fetch.AGENT})
    with urllib.request.urlopen(req, timeout=90) as r:
        items = json.load(r)["features"]
    if len(items) != 1:
        raise ValueError(f"{date}: expected one scene covering the areas, found {len(items)}")
    return items[0]["assets"]["vv"]["href"], items[0]["properties"]["datetime"]


def download():
    DIR.mkdir(parents=True, exist_ok=True)
    token = fetch._get(API + "/sas/v1/token/sentinel-1-rtc")["token"]
    dates = [d for y in YEARS.values() for d in (*y["baseline"], y["control"], *y["events"])]
    for date in dates:
        missing = {a: v for a, v in AREAS.items() if not (DIR / f"{a}_{date}.tif").exists()}
        if not missing:
            continue
        href, when = scene_href(date)
        with rasterio.open(f"{href}?{token}") as src:
            for area, info in missing.items():
                s, w, n, e = info["bbox"]
                win = from_bounds(*transform_bounds("EPSG:4326", src.crs, w, s, e, n), src.transform)
                win = win.round_offsets().round_lengths()
                data = src.read(1, window=win, boundless=True, fill_value=src.nodata)
                profile = dict(driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
                               dtype=data.dtype, crs=src.crs, nodata=src.nodata, compress="deflate",
                               transform=src.window_transform(win))
                with rasterio.open(DIR / f"{area}_{date}.tif", "w", **profile) as out:
                    out.write(data, 1)
                    out.update_tags(acquired=when)
        print("read", date, flush=True)


def smooth_db(power):
    """3x3 mean of linear power (speckle reduction), then decibels. NaN = no data."""
    valid = np.isfinite(power) & (power > 0)
    values = np.where(valid, power, 0.0)
    total, count = np.zeros(power.shape), np.zeros(power.shape)
    pv, pc = np.pad(values, 1), np.pad(valid.astype(float), 1)
    h, w = power.shape
    for r in range(3):
        for c in range(3):
            total += pv[r:r + h, c:c + w]
            count += pc[r:r + h, c:c + w]
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(valid, 10 * np.log10(total / count), np.nan)


def drop_small(mask, minimum):
    out, seen = np.zeros(mask.shape, bool), np.zeros(mask.shape, bool)
    h, w = mask.shape
    for start in zip(*np.nonzero(mask)):
        if seen[start]:
            continue
        seen[start] = True
        group, stack = [], [start]
        while stack:
            r, c = stack.pop()
            group.append((r, c))
            for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if 0 <= rr < h and 0 <= cc < w and mask[rr, cc] and not seen[rr, cc]:
                    seen[rr, cc] = True
                    stack.append((rr, cc))
        if len(group) >= minimum:
            for cell in group:
                out[cell] = True
    return out


def new_water(event_db, base_db):
    mask = (event_db < WATER_DB) & (base_db >= WATER_DB) & (base_db - event_db >= DROP_DB)
    return drop_small(mask, MIN_PIXELS)


def read(area, date):
    with rasterio.open(DIR / f"{area}_{date}.tif") as src:
        data = src.read(1).astype(float)
        data[data == src.nodata] = np.nan
        return data, src.transform, src.crs, src.tags().get("acquired")


def depression_lookup(area, shape, tf, crs):
    """For each radar pixel: is it inside a DEM depression of 0.5 m or more? Also lon/lat of pixels."""
    dem, dem_tf, dy, dx = build.load_dem(AREAS[area]["bbox"])
    depth = build.terrain.analyse(dem, dy, dx)["depth"]
    cols, rows = np.meshgrid(np.arange(shape[1]) + 0.5, np.arange(shape[0]) + 0.5)
    xs, ys = tf * (cols.ravel(), rows.ravel())
    lon, lat = transform(crs, "EPSG:4326", xs, ys)
    lon, lat = np.array(lon), np.array(lat)
    c, r = ~dem_tf * (lon, lat)
    r, c = r.astype(int), c.astype(int)
    s, w, n, e = AREAS[area]["bbox"]
    in_box = ((lat >= s) & (lat <= n) & (lon >= w) & (lon <= e)).reshape(shape)
    return (depth[r, c] >= 0.5).reshape(shape), in_box, lon.reshape(shape), lat.reshape(shape)


def rain_before(area, date, days=3):
    d = json.loads((fetch.RAW / f"history_{area}.json").read_text())["daily"]
    i = d["time"].index(date)
    return round(sum(v or 0 for v in d["precipitation_sum"][i - days:i]), 1)


def compare(water, low, valid):
    """Is detected water more common inside DEM depressions than outside? lift 1.0 = no better than chance."""
    n = int(water.sum())
    base = float(low[valid].mean())
    share = float(low[water].mean()) if n else None
    return {"water_pixels": n, "share_in_depressions": None if share is None else round(share, 3),
            "area_share_depressions": round(base, 3),
            "lift": round(share / base, 2) if n >= 30 and base > 0 else None}


def analyse_area(area):
    results = []
    for year, plan in YEARS.items():
        stack = []
        for date in plan["baseline"]:
            data, tf, crs, _ = read(area, date)
            stack.append(smooth_db(data))
        base = np.median(np.stack(stack), axis=0)
        low, in_box, lon, lat = depression_lookup(area, base.shape, tf, crs)
        for role, date in [("dry control", plan["control"])] + [("event", d) for d in plan["events"]]:
            data, tf2, _, when = read(area, date)
            if data.shape != base.shape or tf2 != tf:
                raise ValueError(f"{area} {date}: grid differs from baseline")
            db = smooth_db(data)
            valid = in_box & np.isfinite(db) & np.isfinite(base) & (base >= WATER_DB)
            water = new_water(db, base) & valid
            row = {"date": date, "acquired": when, "role": role, "rain_prior_3d_mm": rain_before(area, date),
                   "hectares": round(float(water.sum()) * abs(tf.a * tf.e) / 10_000, 1),
                   "share_of_area_pct": round(100 * float(water.sum()) / max(1, int(valid.sum())), 2),
                   "pixel_m": abs(tf.a), **compare(water, low, valid),
                   "points": [[round(float(x), 5), round(float(y), 5)] for x, y in zip(lon[water], lat[water])]}
            results.append(row)
    return results


def main():
    download()
    for area in AREAS:
        rows = analyse_area(area)
        (build.OUT / f"sar_{area}.json").write_text(json.dumps(rows))
        print(area)
        for r in rows:
            print("  ", r["date"], r["role"], "rain3d", r["rain_prior_3d_mm"], "ha", r["hectares"],
                  "pct", r["share_of_area_pct"], "lift", r["lift"])


if __name__ == "__main__":
    main()
