"""Terrain screening on a DEM grid. Pure numpy so it can be tested on synthetic surfaces.

This is NOT a hydraulic model: no rainfall volume, infiltration, drains or culverts.
"""
import heapq

import numpy as np

NEIGHBOURS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def fill_depressions(dem, eps=1e-4):
    """Priority-flood (Barnes et al. 2014). Edge cells are outlets. eps keeps filled flats draining."""
    h, w = dem.shape
    filled = dem.astype(float).copy()
    seen = np.zeros(dem.shape, bool)
    heap = []
    for r in range(h):
        for c in range(w):
            if r in (0, h - 1) or c in (0, w - 1):
                seen[r, c] = True
                heapq.heappush(heap, (filled[r, c], r, c))
    while heap:
        z, r, c = heapq.heappop(heap)
        for dr, dc in NEIGHBOURS:
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w and not seen[rr, cc]:
                seen[rr, cc] = True
                filled[rr, cc] = max(filled[rr, cc], z + eps)
                heapq.heappush(heap, (filled[rr, cc], rr, cc))
    return filled


def flow_accumulation(filled, dy, dx):
    """D8: number of cells (including itself) draining through each cell."""
    h, w = filled.shape
    acc = np.ones(filled.shape)
    for idx in np.argsort(filled, axis=None)[::-1]:
        r, c = divmod(int(idx), w)
        best, target = 0.0, None
        for dr, dc in NEIGHBOURS:
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w:
                drop = (filled[r, c] - filled[rr, cc]) / np.hypot(dr * dy, dc * dx)
                if drop > best:
                    best, target = drop, (rr, cc)
        if target:
            acc[target] += acc[r, c]
    return acc


def local_relief(dem, radius):
    """Elevation minus the mean of the surrounding square window. Negative = lower than surroundings."""
    pad = np.pad(dem.astype(float), radius, mode="edge")
    summed = np.pad(pad.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    k = 2 * radius + 1
    total = summed[k:, k:] - summed[:-k, k:] - summed[k:, :-k] + summed[:-k, :-k]
    return dem - total / (k * k)


def analyse(dem, dy, dx):
    filled = fill_depressions(dem)
    depth = filled - dem
    depth[depth < 0.05] = 0
    return {"depth": depth, "acc": flow_accumulation(filled, dy, dx),
            "relief": local_relief(dem, max(1, round(300 / ((dx + dy) / 2))))}
