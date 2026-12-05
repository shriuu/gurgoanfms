"""Sentinel-2 cross-check of Sentinel-1 city detections. Index thresholds are uncalibrated."""
import json
import urllib.request

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject, transform, transform_bounds
from rasterio.windows import from_bounds

from . import build, fetch, sar
from .areas import AREAS

DIR = build.ROOT / "data" / "optical"
BANDS = ["B02", "B03", "B04", "B08", "B11", "SCL"]
TILE = "43RFM"
# radar pass -> (optical date near it, May reference)
PAIRS = {"2025-09-15": ("2025-09-15", "2025-05-18"), "2026-09-05": ("2026-09-10", "2026-05-15")}


def download():
    DIR.mkdir(parents=True, exist_ok=True)
    token = fetch._get(sar.API + "/sas/v1/token/sentinel-2-l2a")["token"]
    s, w, n, e = AREAS["city"]["bbox"]
    for date in sorted({d for pair in PAIRS.values() for d in pair}):
        if all((DIR / f"{date}_{b}.tif").exists() for b in BANDS):
            continue
        body = {"collections": ["sentinel-2-l2a"], "datetime": f"{date}T00:00:00Z/{date}T23:59:59Z",
                "bbox": [w, s, e, n], "query": {"s2:mgrs_tile": {"eq": TILE}}}
        req = urllib.request.Request(sar.API + "/stac/v1/search", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **fetch.AGENT})
        with urllib.request.urlopen(req, timeout=90) as r:
            assets = json.load(r)["features"][0]["assets"]
        for band in BANDS:
            with rasterio.open(f"{assets[band]['href']}?{token}") as src:
                win = from_bounds(*transform_bounds("EPSG:4326", src.crs, w, s, e, n), src.transform)
                win = win.round_offsets().round_lengths()
                data = src.read(1, window=win)
                profile = dict(driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
                               dtype=data.dtype, crs=src.crs, compress="deflate",
                               transform=src.window_transform(win))
                with rasterio.open(DIR / f"{date}_{band}.tif", "w", **profile) as out:
                    out.write(data, 1)
        print("read", date, flush=True)


def on_grid(date, band, shape, tf, crs):
    out = np.zeros(shape, "float32")
    with rasterio.open(DIR / f"{date}_{band}.tif") as src:
        reproject(src.read(1).astype("float32"), out, src_transform=src.transform, src_crs=src.crs,
                  dst_transform=tf, dst_crs=crs, resampling=Resampling.nearest)
    return out


def classify(green, red, nir, swir, scl):
    """0 invalid or cloud, 1 water, 2 vegetation, 3 other (bare, built, mixed). Inputs are raw DN."""
    g, r, n, s = (np.clip(x - 1000.0, 1, None) for x in (green, red, nir, swir))  # baseline 04.00+ offset
    mndwi, ndvi = (g - s) / (g + s), (n - r) / (n + r)
    out = np.where(mndwi > 0, 1, np.where(ndvi > 0.35, 2, 3))
    out[np.isin(scl, [0, 1, 3, 8, 9, 10]) | (green == 0)] = 0
    return out


def radar_mask(date):
    plan = sar.YEARS[date[:4]]
    base = np.median(np.stack([sar.smooth_db(sar.read("city", d)[0]) for d in plan["baseline"]]), axis=0)
    data, tf, crs, _ = sar.read("city", date)
    db = sar.smooth_db(data)
    s, w, n, e = AREAS["city"]["bbox"]
    cols, rows = np.meshgrid(np.arange(db.shape[1]) + 0.5, np.arange(db.shape[0]) + 0.5)
    lon, lat = transform(crs, "EPSG:4326", *(tf * (cols.ravel(), rows.ravel())))
    lon, lat = np.array(lon).reshape(db.shape), np.array(lat).reshape(db.shape)
    inside = (lat >= s) & (lat <= n) & (lon >= w) & (lon <= e)
    return sar.new_water(db, base) & inside, inside, tf, crs, lon, lat


def largest_patches(mask, count=3):
    seen, groups = np.zeros(mask.shape, bool), []
    for start in zip(*np.nonzero(mask)):
        if seen[start]:
            continue
        seen[start] = True
        group, stack = [], [start]
        while stack:
            r, c = stack.pop()
            group.append((r, c))
            for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if 0 <= rr < mask.shape[0] and 0 <= cc < mask.shape[1] and mask[rr, cc] and not seen[rr, cc]:
                    seen[rr, cc] = True
                    stack.append((rr, cc))
        groups.append(np.array(group))
    return sorted(groups, key=len, reverse=True)[:count]


def shares(classes, mask):
    values = classes[mask]
    valid = values[values > 0]
    names = {1: "water", 2: "vegetation", 3: "other"}
    return {**{v: round(100 * float((valid == k).mean()), 1) for k, v in names.items()},
            "cloud_or_invalid": round(100 * float((values == 0).mean()), 1)}


def chip(date, tf, crs, shape, centre, mask, path, half=60):
    r, c = centre
    rows, cols = slice(max(r - half, 0), r + half), slice(max(c - half, 0), c + half)
    rgb = np.stack([on_grid(date, b, shape, tf, crs)[rows, cols] for b in ("B04", "B03", "B02")])
    rgb = np.clip((rgb - 1000) / 2500 * 255, 0, 255).astype("uint8")
    m = mask[rows, cols]
    edge = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
    marked = rgb.copy()
    marked[:, edge] = np.array([255, 0, 160], "uint8")[:, None]
    both = np.concatenate([rgb, np.full((3, rgb.shape[1], 4), 255, "uint8"), marked], axis=2)
    both = both.repeat(3, axis=1).repeat(3, axis=2)
    with rasterio.open(path, "w", driver="PNG", height=both.shape[1], width=both.shape[2], count=3,
                       dtype="uint8") as out:
        out.write(both)


def main():
    download()
    report = {}
    for pass_date, (near, may) in PAIRS.items():
        mask, inside, tf, crs, lon, lat = radar_mask(pass_date)
        now = classify(*(on_grid(near, b, mask.shape, tf, crs) for b in ("B03", "B04", "B08", "B11", "SCL")))
        before = classify(*(on_grid(may, b, mask.shape, tf, crs) for b in ("B03", "B04", "B08", "B11", "SCL")))
        row = {"optical": near, "reference": may, "radar_hectares": round(mask.sum() / 100, 1),
               "inside_patches": shares(now, mask), "same_pixels_in_may": shares(before, mask),
               "city_overall": shares(now, inside), "largest": []}
        for i, group in enumerate(largest_patches(mask)):
            r, c = (int(v) for v in np.median(group, axis=0))
            one = np.zeros(mask.shape, bool)
            one[group[:, 0], group[:, 1]] = True
            png = f"{pass_date}_patch{i + 1}.png"
            chip(near, tf, crs, mask.shape, (r, c), mask, DIR / png)
            row["largest"].append({"hectares": round(len(group) / 100, 1), "lat": round(float(lat[r, c]), 4),
                                   "lon": round(float(lon[r, c]), 4), "classes": shares(now, one), "image": png})
        report[pass_date] = row
    (build.OUT / "optical_check.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
