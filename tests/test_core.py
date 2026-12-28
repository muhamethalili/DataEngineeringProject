"""Small deterministic tests of the core calculations."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pristina_active_travel.config import load_config          # noqa: E402
from pristina_active_travel.extract import parse_tags            # noqa: E402
from pristina_active_travel.features import bike_minutes, time_to_nearest, walk_minutes  # noqa: E402
from pristina_active_travel.staging import classify, smooth_profile  # noqa: E402

CFG = load_config()


def test_walk_speed_follows_tobler():
    # 100 m at -5% grade is the fastest case: 6 km/h = 1.0 minute
    assert abs(walk_minutes(np.array([100.0]), np.array([-0.05]), np.array([False]), CFG)[0] - 1.0) < 1e-9
    flat = walk_minutes(np.array([100.0]), np.array([0.0]), np.array([False]), CFG)[0]
    assert 1.15 < flat < 1.25                      # about 5 km/h
    up = walk_minutes(np.array([100.0]), np.array([0.10]), np.array([False]), CFG)[0]
    assert up > flat * 1.3                         # uphill is clearly slower
    steps = walk_minutes(np.array([100.0]), np.array([0.0]), np.array([True]), CFG)[0]
    assert abs(steps - flat * 2) < 1e-9            # stairs halve the speed


def test_bike_is_slower_uphill_and_faster_downhill():
    L = np.array([100.0])
    flat = bike_minutes(L, np.array([0.0]), CFG)[0]
    assert bike_minutes(L, np.array([0.08]), CFG)[0] > flat
    assert bike_minutes(L, np.array([-0.05]), CFG)[0] < flat
    assert abs(flat - 100 / (15 * 1000 / 60)) < 1e-9


def test_time_to_nearest_uses_closest_destination_and_access_leg():
    # line of nodes 0-1-2-3, each step 1 minute in both directions
    arcs = pd.DataFrame({"s": [0, 1, 2, 1, 2, 3], "d": [1, 2, 3, 0, 1, 2], "w": [1.0] * 6})
    t = time_to_nearest(arcs, 4, np.array([3]), np.array([0.5]))
    assert np.allclose(t, [3.5, 2.5, 1.5, 0.5])
    t2 = time_to_nearest(arcs, 4, np.array([0, 3]), np.array([0.5, 0.5]))
    assert np.allclose(t2, [0.5, 1.5, 1.5, 0.5])


def test_one_way_cost_is_directional():
    # uphill from 0 to 1 costs 5, downhill back costs 1: from node 1 to destination at 0 costs 1
    arcs = pd.DataFrame({"s": [0, 1], "d": [1, 0], "w": [5.0, 1.0]})
    t = time_to_nearest(arcs, 2, np.array([0]), np.array([0.0 + 1e-6]))
    assert abs(t[1] - 1.0) < 1e-3
    t = time_to_nearest(arcs, 2, np.array([1]), np.array([0.0 + 1e-6]))
    assert abs(t[0] - 5.0) < 1e-3


def test_parse_tags():
    s = '"building:levels"=>"3","roof:shape"=>"flat"'
    assert parse_tags(s) == {"building:levels": "3", "roof:shape": "flat"}
    assert parse_tags(None) == {}


def test_classify_places_with_exclusions():
    g = CFG["places"]["groups"]
    assert classify("elementary_school education > school", g) == "school"
    assert classify("driving_school education > driving_school", g) is None
    assert classify("grocery_store retail", g) == "shop"
    assert classify("bus_station travel > transit", g) == "transit"
    assert classify("cafe food", g) is None


def test_smooth_profile_keeps_a_constant_slope():
    d = np.arange(0, 200, 10.0)
    z = 100 + 0.05 * d
    zs = smooth_profile(d, z, 25)
    assert np.allclose(zs[5:-5], z[5:-5])


def test_read_geoparquet_falls_back_when_geo_metadata_is_missing(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import shapely
    from pristina_active_travel.geo import read_geoparquet
    wkb = shapely.to_wkb(np.array([shapely.Point(21.1, 42.6), shapely.Point(21.2, 42.7)], dtype=object))
    pq.write_table(pa.table({"id": ["a", "b"], "geometry": pa.array(wkb, type=pa.binary())}), tmp_path / "plain.parquet")
    g = read_geoparquet(tmp_path / "plain.parquet")
    assert len(g) == 2 and g.crs.to_epsg() == 4326 and abs(g.geometry.iloc[0].x - 21.1) < 1e-9
