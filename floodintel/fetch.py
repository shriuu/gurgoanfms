"""Download OSM and Open-Meteo data. DEM tiles go in data/raw/dem_E076.tif and dem_E077.tif."""
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .areas import AREAS

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
AGENT = {"User-Agent": "flood-screening-prototype"}


def _get(url, data=None, tries=4):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=AGENT)
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(15 * (attempt + 1))


def centre(area):
    s, w, n, e = AREAS[area]["bbox"]
    return (s + n) / 2, (w + e) / 2


def fetch_osm(area):
    box = ",".join(map(str, AREAS[area]["bbox"]))
    if AREAS[area].get("citywide"):
        # Major roads, water and industrial buildings only, to keep the download small.
        q = f"""[out:json][timeout:170];
way["landuse"="industrial"]({box})->.land;
.land map_to_area->.zones;
(.land;
 way["highway"~"^(motorway|trunk|primary|secondary|tertiary)$"]({box});
 way["waterway"]({box});way["natural"="water"]({box});
 way["building"~"^(industrial|warehouse|factory|manufacture)$"]({box});
 way(area.zones)["building"];);
out tags geom;"""
    else:
        q = f"""[out:json][timeout:120];
(way["building"]({box});way["highway"]({box});way["waterway"]({box});
 way["natural"="water"]({box});way["landuse"="industrial"]({box}););
out tags geom;"""
    return _get("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": q}).encode())


def fetch_forecast(area, tries=4):
    lat, lon = centre(area)
    return _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(
        {"latitude": lat, "longitude": lon, "hourly": "precipitation", "forecast_days": 7,
         "timezone": "Asia/Kolkata"}), tries=tries)


def fetch_history(area):
    lat, lon = centre(area)
    end = dt.date.today() - dt.timedelta(days=7)
    return _get("https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode(
        {"latitude": lat, "longitude": lon, "start_date": "2015-01-01", "end_date": end.isoformat(),
         "daily": "precipitation_sum", "timezone": "Asia/Kolkata"}))


def fetch_sectors():
    q = ('[out:json][timeout:120];nwr["name"~"^Sector[ -]*[0-9]+ ?[A-Za-z]?([ ,].*)?$"]'
         "(28.34,76.76,28.55,77.13);out geom;")
    return _get("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": q}).encode())


def save(name, payload):
    payload["_retrieved"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (RAW / f"{name}.json").write_text(json.dumps(payload))


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    if not (RAW / "sectors.json").exists():
        save("sectors", fetch_sectors())
    for area in AREAS:
        for kind, fn in (("osm", fetch_osm), ("history", fetch_history), ("forecast", fetch_forecast)):
            path = RAW / f"{kind}_{area}.json"
            if kind != "forecast" and path.exists():
                continue
            save(f"{kind}_{area}", fn(area))
            print("fetched", kind, area, path.stat().st_size, flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
