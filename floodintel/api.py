"""Local prototype API. No authentication: bind to 127.0.0.1 only."""
import datetime as dt
import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import build, buildings, divert, fetch, scoring, segments, terrain, weather
from .areas import AREAS

DB = build.ROOT / "data" / "app.db"
app = FastAPI(title="Flood screening prototype")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript("""
    create table if not exists sites(id integer primary key, area text, name text, lat real, lon real, created text);
    create table if not exists incidents(id integer primary key, area text, observed_at text, lat real, lon real,
      kind text, depth_cm real, source text, note text, created text);
    """)
    return con


def check(area):
    if area not in AREAS:
        raise HTTPException(404, "unknown area")


def inside(area, lat, lon):
    s, w, n, e = AREAS[area]["bbox"]
    if not (s <= lat <= n and w <= lon <= e):
        raise HTTPException(422, "point is outside the study area box")


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


@app.get("/api/areas")
def areas():
    return [{"id": k, **v} for k, v in AREAS.items()]


@app.get("/api/areas/{area}")
def area_data(area: str):
    check(area)
    path = build.OUT / f"{area}.json"
    if not path.exists():
        raise HTTPException(503, "run: python -m floodintel.build")
    return json.loads(path.read_text())


@app.get("/api/areas/{area}/buildings")
def all_buildings(area: str, south: float, west: float, north: float, east: float):
    check(area)
    try:
        return buildings.in_view(area, south, west, north, east)
    except FileNotFoundError:
        raise HTTPException(503, "run: python -m floodintel.buildings")


@lru_cache(maxsize=8)
def segment_list(area):
    dem, tf, _, _, layers = grid(area)
    cols, rows = np.meshgrid(np.arange(dem.shape[1]) + 0.5, np.arange(dem.shape[0]) + 0.5)
    lons, lats = tf * (cols, rows)
    path = fetch.RAW / "sectors.json"
    if not path.exists():
        raise HTTPException(503, "run: python -m floodintel.fetch")
    return {"segments": segments.make(segments.load(path), AREAS[area]["bbox"], lons, lats, dem,
                                      layers["depth"], area_data(area)["facilities"])}


@app.get("/api/areas/{area}/segments")
def get_segments(area: str):
    check(area)
    return segment_list(area)


@app.get("/api/areas/{area}/point")
def point(area: str, lat: float, lon: float):
    check(area)
    inside(area, lat, lon)
    facts = terrain_at(area, lat, lon)
    return {**facts, "actions": scoring.actions(facts)}


@app.get("/api/areas/{area}/divert")
def diversion(area: str, lat: float, lon: float):
    check(area)
    inside(area, lat, lon)
    dem, tf = grid(area)[:2]

    def height(x, y):
        col, row = ~tf * (x, y)
        r, c = int(row), int(col)
        return float(dem[r, c]) if 0 <= r < dem.shape[0] and 0 <= c < dem.shape[1] else None

    return divert.suggest(lon, lat, area_data(area)["water"], height)


@app.get("/api/sewers")
def sewers():
    """Sewer lines the owner has obtained with permission. Nothing is shown until the file exists."""
    path = fetch.RAW / "sewers.geojson"
    if not path.exists():
        return {"available": False, "lines": []}
    lines = []
    for feature in json.loads(path.read_text()).get("features", []):
        g = feature.get("geometry") or {}
        parts = [g["coordinates"]] if g.get("type") == "LineString" else g.get("coordinates", []) if g.get("type") == "MultiLineString" else []
        lines += [[[p[1], p[0]] for p in part] for part in parts]
    return {"available": bool(lines), "lines": lines}


@app.get("/api/areas/{area}/radar")
def radar(area: str):
    check(area)
    path = build.OUT / f"sar_{area}.json"
    return json.loads(path.read_text()) if path.exists() else []


@app.get("/api/areas/{area}/forecast")
def forecast(area: str):
    check(area)
    path = fetch.RAW / f"forecast_{area}.json"
    data = json.loads(path.read_text()) if path.exists() else None
    age = None if not data else dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(data["_retrieved"])
    refresh_failed = False
    if age is None or age > dt.timedelta(hours=3):
        try:
            data = fetch.fetch_forecast(area, tries=1)
            fetch.save(f"forecast_{area}", data)
        except Exception:
            refresh_failed = True
    if not data:
        raise HTTPException(503, "no forecast available")
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date().isoformat()
    days = [d for d in weather.watch(data["hourly"]["time"], data["hourly"]["precipitation"]) if d["date"] >= today]
    return {"kind": "weather forecast", "source": "Open-Meteo", "retrieved": data["_retrieved"],
            "stale": refresh_failed, "days": days}


@lru_cache(maxsize=8)
def grid(area):
    dem, tf, dy, dx = build.load_dem(AREAS[area]["bbox"])
    return dem, tf, dy, dx, terrain.analyse(dem, dy, dx)


def terrain_at(area, lat, lon):
    dem, tf, dy, dx, layers = grid(area)
    col, row = ~tf * (lon, lat)
    r, c = int(row), int(col)
    k = max(1, round(30 / dy))
    win = (slice(max(r - k, 0), r + k + 1), slice(max(c - k, 0), c + k + 1))
    return {"elevation_m": round(float(dem[r, c]), 1),
            "depression_m": round(float(layers["depth"][win].max()), 2),
            "relief_m": round(float(np.median(layers["relief"][win])), 2),
            "flow_cells": int(layers["acc"][win].max()), "drain_m": drain_distance(area, lat, lon)}


def drain_distance(area, lat, lon):
    water = area_data(area)["water"]
    d = min((build.segment_distance_m((lon, lat), a, b) for g in water for a, b in zip(g, g[1:])), default=None)
    return None if d is None else round(d)


class Site(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    lat: float
    lon: float


@app.get("/api/areas/{area}/sites")
def list_sites(area: str):
    check(area)
    with closing(db()) as con:
        rows = [dict(r) for r in con.execute("select * from sites where area=? order by id", (area,))]
    for r in rows:
        r.update(terrain_at(area, r["lat"], r["lon"]))
        r["actions"] = scoring.actions(r)
    return rows


@app.post("/api/areas/{area}/sites", status_code=201)
def add_site(area: str, site: Site):
    check(area)
    inside(area, site.lat, site.lon)
    with closing(db()) as con, con:
        cur = con.execute("insert into sites(area,name,lat,lon,created) values(?,?,?,?,?)",
                          (area, site.name, site.lat, site.lon, now()))
    return {"id": cur.lastrowid}


class Incident(BaseModel):
    observed_at: dt.datetime
    lat: float
    lon: float
    kind: Literal["waterlogging", "drain overflow", "premises flooding", "access blocked", "no water observed"]
    depth_cm: Optional[float] = Field(None, ge=0, le=1000)
    source: str = Field(min_length=1, max_length=200)
    note: str = Field("", max_length=2000)


@app.get("/api/areas/{area}/incidents")
def list_incidents(area: str):
    check(area)
    with closing(db()) as con:
        return [dict(r) for r in con.execute(
            "select * from incidents where area=? order by observed_at desc", (area,))]


@app.post("/api/areas/{area}/incidents", status_code=201)
def add_incident(area: str, item: Incident):
    check(area)
    inside(area, item.lat, item.lon)
    with closing(db()) as con, con:
        cur = con.execute(
            "insert into incidents(area,observed_at,lat,lon,kind,depth_cm,source,note,created) values(?,?,?,?,?,?,?,?,?)",
            (area, item.observed_at.isoformat(), item.lat, item.lon, item.kind, item.depth_cm,
             item.source, item.note, now()))
    return {"id": cur.lastrowid}


app.mount("/", StaticFiles(directory=Path(build.ROOT / "web"), html=True), name="web")
