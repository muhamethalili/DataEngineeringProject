"""Small deterministic tests of the core calculations and edge cases."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pristina_active_travel.config import load_config          # noqa: E402
from pristina_active_travel.extract import parse_tags            # noqa: E402
from pristina_active_travel.features import (bike_minutes, largest_component, snap,  # noqa: E402
                                             time_to_nearest, walk_minutes)
from pristina_active_travel.staging import classify, era_building_score, smooth_profile  # noqa: E402

CFG = load_config()


def test_walk_speed_follows_tobler():
    # 100 m at -5% grade is the fastest case: 6 km/h = 1.0 minute
    assert walk_minutes([100.0], [-0.05], [False], CFG)[0] == pytest.approx(1.0, abs=1e-9)
    flat = walk_minutes([100.0], [0.0], [False], CFG)[0]
    assert 1.15 < flat < 1.25                      # about 5 km/h
    up = walk_minutes([100.0], [0.10], [False], CFG)[0]
    assert up > flat * 1.3                         # uphill is clearly slower
    steps = walk_minutes([100.0], [0.0], [True], CFG)[0]
    assert steps == pytest.approx(flat * 2, abs=1e-9)            # stairs halve the speed


def test_bike_is_slower_uphill_and_faster_downhill():
    flat = bike_minutes([100.0], [0.0], CFG)[0]
    assert bike_minutes([100.0], [0.08], CFG)[0] > flat
    assert bike_minutes([100.0], [-0.05], CFG)[0] < flat
    assert flat == pytest.approx(100 / (15 * 1000 / 60), abs=1e-9)


def test_extreme_grades_stay_bounded():
    # the clip keeps an absurd grade from producing a zero or negative travel time
    assert bike_minutes([100.0], [5.0], CFG)[0] > 0
    assert bike_minutes([100.0], [-5.0], CFG)[0] > 0
    assert walk_minutes([100.0], [9.0], [False], CFG)[0] > 0


def test_time_to_nearest_uses_closest_destination_and_access_leg():
    # line of nodes 0-1-2-3, each step 1 minute in both directions
    arcs = pd.DataFrame({"s": [0, 1, 2, 1, 2, 3], "d": [1, 2, 3, 0, 1, 2], "w": [1.0] * 6})
    t = time_to_nearest(arcs, 4, [3], [0.5])
    assert t == pytest.approx([3.5, 2.5, 1.5, 0.5])
    t2 = time_to_nearest(arcs, 4, [0, 3], [0.5, 0.5])
    assert t2 == pytest.approx([0.5, 1.5, 1.5, 0.5])


def test_one_way_cost_is_directional():
    # uphill from 0 to 1 costs 5, downhill back costs 1: from node 1 to destination at 0 costs 1
    arcs = pd.DataFrame({"s": [0, 1], "d": [1, 0], "w": [5.0, 1.0]})
    t = time_to_nearest(arcs, 2, [0], [1e-6])
    assert t[1] == pytest.approx(1.0, abs=1e-3)
    t = time_to_nearest(arcs, 2, [1], [1e-6])
    assert t[0] == pytest.approx(5.0, abs=1e-3)


def test_unreachable_node_stays_infinite():
    # node 2 is not connected to the street with the destination
    arcs = pd.DataFrame({"s": [0], "d": [1], "w": [1.0]})
    t = time_to_nearest(arcs, 3, [1], [0.0])
    assert t[0] == pytest.approx(1.0)
    assert t[2] == float("inf")


def test_largest_component_ignores_the_disconnected_island():
    arcs = pd.DataFrame({"s": [0, 1, 3], "d": [1, 0, 4], "w": [1.0, 1.0, 1.0]})
    assert largest_component(arcs, 5) == [True, True, False, False, False]


def test_snap_finds_the_nearest_node_and_ignores_far_points():
    nodes = [(0.0, 0.0), (10.0, 0.0), (1000.0, 0.0)]
    node, dist = snap([(1.0, 0.0), (500.0, 0.0)], nodes, [True, True, True], 50.0, "EPSG:32634")
    assert node == [0, -1]
    assert dist[0] == pytest.approx(1.0)
    assert dist[1] == float("inf")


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
    d = [10.0 * i for i in range(20)]
    z = [100 + 0.05 * x for x in d]
    zs = smooth_profile(d, z, 25)
    assert zs[5:-5] == pytest.approx(z[5:-5])


def test_era_score_stays_between_zero_and_one():
    cfg = load_config()
    footprint = pd.Series([20.0, 150.0, 4000.0])
    btype = pd.Series(["apartments", "yes", "unknown_type"])
    levels = pd.Series([float("nan"), 3.0, 10.0])
    score = era_building_score(cfg, footprint, btype, levels)
    assert len(score) == 3
    assert all(0.0 <= v <= 1.0 for v in score)
    assert score.iloc[0] > score.iloc[2]          # small, unknown-type building looks older


def test_read_geoparquet_falls_back_when_geo_metadata_is_missing(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import shapely
    from pristina_active_travel.geo import read_geoparquet
    wkb = shapely.to_wkb([shapely.Point(21.1, 42.6), shapely.Point(21.2, 42.7)])
    pq.write_table(pa.table({"id": ["a", "b"], "geometry": pa.array(list(wkb), type=pa.binary())}), tmp_path / "plain.parquet")
    g = read_geoparquet(tmp_path / "plain.parquet")
    assert len(g) == 2 and g.crs.to_epsg() == 4326 and abs(g.geometry.iloc[0].x - 21.1) < 1e-9
