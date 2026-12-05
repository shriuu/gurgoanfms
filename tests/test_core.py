import numpy as np
import pytest
from fastapi.testclient import TestClient

from floodintel import api, build, scoring, terrain, weather


def bowl():  # synthetic surface, not real data
    y, x = np.mgrid[-5:6, -5:6]
    dem = 10 + (x**2 + y**2) * 0.0 + x * 0.1
    dem[4:7, 4:7] -= 2
    return dem


def test_fill_finds_only_the_pit():
    out = terrain.analyse(bowl(), 30, 30)
    assert out["depth"][5, 5] > 1
    assert out["depth"][0, 0] == 0 and out["depth"][1, 8] == 0


def test_flow_accumulates_downhill():
    dem = np.tile(np.arange(10, 0, -1.0), (3, 1))
    acc = terrain.flow_accumulation(dem, 30, 30)
    assert acc[1, 9] > acc[1, 1]


def test_percentiles_give_no_depression_zero():
    assert scoring.percentile_ranks([0, 0, 0, 2]) == [0, 0, 0, 1]


def test_weather_levels_and_missing_data():
    times = [f"2027-07-01T{h:02}:00" for h in range(24)]
    assert weather.watch(times, [3.0] * 24)[0]["level"] == "prepare"
    assert weather.watch(times, [0.0] * 24)[0]["level"] == "none"
    assert weather.watch(times, [None] * 24)[0]["level"] == "no data"


def test_point_in_polygon():
    square = [(0, 0), (1, 0), (1, 1), (0, 1)]
    assert build.in_polygon(0.5, 0.5, square)
    assert not build.in_polygon(2, 0.5, square)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB", tmp_path / "t.db")
    return TestClient(api.app)


def test_incident_roundtrip_and_validation(client):
    good = {"observed_at": "2026-08-07T10:00", "lat": 28.468, "lon": 77.05,
            "kind": "waterlogging", "source": "test"}
    assert client.post("/api/areas/idc16/incidents", json=good).status_code == 201
    assert len(client.get("/api/areas/idc16/incidents").json()) == 1
    assert client.post("/api/areas/idc16/incidents", json={**good, "lat": 0}).status_code == 422
    assert client.get("/api/areas/nope/incidents").status_code == 404


def test_rejects_foreign_host(client):
    assert client.get("/api/areas", headers={"host": "evil.example"}).status_code == 400


@pytest.mark.skipif(not (build.OUT / "farukhnagar.json").exists(), reason="needs built data")
def test_user_site_gets_terrain_facts_and_no_index(client):
    r = client.post("/api/areas/farukhnagar/sites", json={"name": "t", "lat": 28.44, "lon": 76.81})
    assert r.status_code == 201
    site = client.get("/api/areas/farukhnagar/sites").json()[0]
    assert {"elevation_m", "depression_m", "relief_m", "flow_cells", "actions"} <= site.keys()
    assert "score" not in site


def test_radar_flags_only_new_dark_patches():
    from floodintel import sar
    base = np.full((20, 20), -8.0)
    event = base.copy()
    event[2:6, 2:6] = -22      # new patch
    event[12, 12] = -22        # single speckle pixel
    base[15:19, 15:19] = event[15:19, 15:19] = -22  # permanent water
    mask = sar.new_water(event, base)
    assert mask.sum() == 16 and mask[3, 3] and not mask[12, 12] and not mask[16, 16]


def test_nearest_distance():
    starts, ends = build.segments([[(77.0, 28.0), (77.0, 28.01)]])
    assert abs(build.nearest_m((77.0, 28.005), starts, ends)) < 1
    assert build.nearest_m((77.0, 28.0), *build.segments([])) is None


def test_optical_classes():
    from floodintel import optical
    px = lambda *v: np.array(v, float)
    # water, vegetation, bare soil, cloud
    out = optical.classify(px(1800, 1600, 2000, 2000), px(1600, 1400, 2500, 2000),
                           px(1300, 5000, 3000, 2000), px(1100, 2500, 4000, 2000), px(6, 4, 5, 9))
    assert out.tolist() == [1, 2, 3, 0]


def test_buildings_filtered_to_view(client, monkeypatch):
    from floodintel import buildings
    ring = [(77.0, 28.4), (77.001, 28.4), (77.001, 28.401)]
    monkeypatch.setattr(buildings, "index", lambda area: [(1, 77.0007, 28.4003, ring), (2, 76.0, 28.0, ring)])
    r = client.get("/api/areas/city/buildings?south=28.39&west=76.99&north=28.41&east=77.01").json()
    assert r["total"] == 1 and not r["truncated"]


def test_sectors_outlined_and_approximate():
    from floodintel import segments
    lons, lats = np.meshgrid(np.linspace(77.0005, 77.0195, 20), np.linspace(28.0095, 28.0005, 10))
    elevation = np.where(lons < 77.01, 200.0, 210.0) + np.arange(20) * 0.1
    depth = np.where(lons < 77.01, 1.0, 0.0)
    geo = lambda *pts: [{"lon": x, "lat": y} for x, y in pts]
    osm = {"elements": [  # synthetic: one outline in two pieces, one point-only sector
        {"type": "relation", "tags": {"name": "Sector 1", "boundary": "administrative"}, "members": [
            {"role": "outer", "geometry": geo((77.0, 28.0), (77.01, 28.0), (77.01, 28.01))},
            {"role": "outer", "geometry": geo((77.01, 28.01), (77.0, 28.01), (77.0, 28.0))}]},
        {"type": "node", "tags": {"name": "Sector 2a", "place": "suburb"}, "lon": 77.015, "lat": 28.005},
        {"type": "node", "tags": {"name": "Sector 9 Police Station", "place": "x"}, "lon": 77.0, "lat": 28.0}]}
    facilities = [{"lon": 77.002, "lat": 28.002, "score": 10, "osm_id": 1},
                  {"lon": 77.003, "lat": 28.003, "score": 90, "osm_id": 2}]
    out = {s["id"]: s for s in segments.make(osm, (28.0, 77.0, 28.01, 77.02), lons, lats, elevation, depth, facilities)}
    assert set(out) == {"Sector 1", "Sector 2A"}
    one, two = out["Sector 1"], out["Sector 2A"]
    assert not one["approximate"] and two["approximate"] and one["rank"] == 1
    assert one["highest_building"]["score"] == 90 and one["lowest_building"]["score"] == 10
    assert one["highest_m"] > one["lowest_m"] and two["highest_building"] is None


def test_diversion_gravity_pumping_and_unknown():
    from floodintel import divert
    drain = [[(77.005, 27.999), (77.005, 28.001)]]
    downhill = lambda x, y: 210 - (x - 77.0) * 1000
    ridge = lambda x, y: 220 if 77.002 < x < 77.003 else downhill(x, y)
    assert divert.suggest(77.0, 28.0, drain, downhill)["method"] == "gravity"
    assert divert.suggest(77.0, 28.0, drain, ridge)["method"] == "pumping"
    assert divert.suggest(77.0, 28.0, [], downhill)["method"] == "unknown"
