"""All building outlines for viewing. The city is fetched in tiles; downloads stop at a size cap."""
import json
import time
import urllib.parse
from functools import lru_cache

from . import build, fetch
from .areas import AREAS

CITY_FILE = fetch.RAW / "city_buildings.json"
TILES, CAP_BYTES, LIMIT = 4, 300_000_000, 4000


def download():
    s, w, n, e = AREAS["city"]["bbox"]
    parts = fetch.RAW / "building_tiles"
    parts.mkdir(parents=True, exist_ok=True)
    found, used = {}, 0
    for i in range(TILES):
        for j in range(TILES):
            path = parts / f"{i}_{j}.json"
            if not path.exists():
                if used > CAP_BYTES * 0.9:
                    raise RuntimeError("approved download size nearly reached; stopping")
                box = (s + i * (n - s) / TILES, w + j * (e - w) / TILES,
                       s + (i + 1) * (n - s) / TILES, w + (j + 1) * (e - w) / TILES)
                q = f'[out:json][timeout:170];way["building"]({",".join(f"{v:.5f}" for v in box)});out geom qt;'
                data = fetch._get("https://overpass-api.de/api/interpreter",
                                  urllib.parse.urlencode({"data": q}).encode())
                if data.get("remark"):  # Overpass reports timeouts here with partial results
                    raise RuntimeError(f"tile {i}_{j} incomplete: {data['remark']}")
                path.write_text(json.dumps(data))
                print("tile", i, j, len(data["elements"]), flush=True)
                time.sleep(5)
            used += path.stat().st_size
            for el in json.loads(path.read_text())["elements"]:
                ring = build.coords(el)
                if len(ring) >= 3:
                    found[el["id"]] = ring
    CITY_FILE.write_text(json.dumps(list(found.items())))
    print("buildings", len(found), "raw MB", round(used / 1e6, 1))


@lru_cache(maxsize=8)
def index(area):
    """[(osm_id, lon, lat, ring)] for one area."""
    if area == "city":
        rows = json.loads(CITY_FILE.read_text())
    else:
        osm = json.loads((fetch.RAW / f"osm_{area}.json").read_text())
        rows = [(w["id"], build.coords(w)) for w in osm["elements"] if "building" in w.get("tags", {})]
    return [(i, sum(p[0] for p in g) / len(g), sum(p[1] for p in g) / len(g), g) for i, g in rows if len(g) >= 3]


def in_view(area, south, west, north, east):
    rings = [g for _, lon, lat, g in index(area) if south <= lat <= north and west <= lon <= east]
    return {"total": len(rings), "truncated": len(rings) > LIMIT, "rings": rings[:LIMIT]}


if __name__ == "__main__":
    download()
