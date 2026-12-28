"""End-to-end test on a synthetic city: every step runs and the results make sense."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
sys.path.insert(0, str(HERE))

import make_synthetic_data as syn                                       # noqa: E402
from pristina_active_travel import experiments, extract, features, maps, modeling, scoring, staging, validate  # noqa: E402
from pristina_active_travel.config import load_config                    # noqa: E402
from pristina_active_travel.db import connect, reset_log                 # noqa: E402


def run_all(root, osm_file):
    ov = syn.synthetic_overrides()
    ov["sources"]["osm_pbf"] = osm_file
    ov["experiments"] = [{"name": "res10", "overrides": {"h3": {"resolution": 10}}},
                         {"name": "bike", "overrides": {"scoring": {"primary_mode": "bike"}}}]
    cfg = load_config(root=root, overrides=ov)
    con = connect(cfg)
    reset_log(con)
    extract.run(cfg, con)
    staging.run(cfg, con)
    features.run(cfg, con)
    scoring.run(cfg, con)
    modeling.run(cfg, con)
    maps.build_maps(cfg, con)
    assert validate.run(cfg, con)
    return cfg, con


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic")
    syn.make(root)
    return run_all(root, "data/raw/synthetic.osm")


def test_counts_and_reconciliation(project):
    cfg, con = project
    q = lambda s: con.execute(s).fetchone()[0]
    assert q("SELECT count(*) FROM stg.buildings") == 1200
    assert q("SELECT count(*) FROM stg.places") == 7              # 5 Overture + OSM school + OSM bus stop
    rec = con.execute("SELECT * FROM ref.reconciliation").df()
    assert (rec["rows_in"] - rec["rows_out"] == rec["dropped"]).all()
    assert (rec["dropped"] >= 0).all()


def test_terrain_is_steeper_in_the_north(project):
    _, con = project
    south, north = con.execute(
        "SELECT avg(p90_grade) FILTER (WHERE lat < 42.656), avg(p90_grade) FILTER (WHERE lat > 42.664) FROM feat.hex_features").fetchone()
    assert 0.02 < south < 0.05 and 0.08 < north < 0.12


def test_time_to_school_grows_away_from_the_school(project):
    _, con = project
    # the only high-confidence school is in the north-west; the south-east corner is far from it
    near, far = con.execute(
        "SELECT min(walk_school_min), max(walk_school_min) FROM feat.hex_features").fetchone()
    assert near < 6 and far > 15


def test_scores_ranking_and_types(project):
    cfg, con = project
    assert con.execute("SELECT count(*) FROM res.hex_scores WHERE walk_score NOT BETWEEN 0 AND 100").fetchone()[0] == 0
    ranking = con.execute("SELECT * FROM res.ranking ORDER BY priority_rank").df()
    assert list(ranking["priority_rank"]) == list(range(1, len(ranking) + 1))
    assert (ranking["investment_type"] != "no_action").all()
    assert ranking["priority_score"].is_monotonic_decreasing
    types = set(con.execute("SELECT DISTINCT investment_type FROM res.hex_scores").df()["investment_type"])
    assert types <= {"no_action", "retrofit_active_travel", "school_route_upgrade", "infill_connect"}
    assert len(types) >= 3


def test_outputs_written(project):
    cfg, _ = project
    build = Path(cfg["_root"]) / "build"
    for f in ["tables/top20.csv", "tables/reconciliation.csv", "reports/data_quality.md",
              "maps/walkability.html", "maps/typology.html", "maps/school_access.html", "maps/terrain.html"]:
        assert (build / f).exists(), f


def test_modeling_reports_random_and_spatial(project):
    _, con = project
    cv = set(con.execute("SELECT DISTINCT cv FROM res.model_scores").df()["cv"])
    assert cv == {"random", "spatial"}


def test_experiments_run_and_compare(project):
    cfg, _ = project
    df = experiments.run(cfg)
    assert list(df["experiment"]) == ["baseline", "res10", "bike"]
    assert df.loc[df["experiment"] == "res10", "hexagons"].iloc[0] > df.loc[df["experiment"] == "baseline", "hexagons"].iloc[0]


@pytest.mark.skipif(shutil.which("osmium") is None, reason="osmium-tool not installed")
def test_real_pbf_format_reads(tmp_path):
    syn.make(tmp_path)
    raw = tmp_path / "data" / "raw"
    subprocess.run(["osmium", "cat", str(raw / "synthetic.osm"), "-o", str(raw / "synthetic.osm.pbf"), "--overwrite"], check=True)
    cfg, con = run_all(tmp_path, "data/raw/synthetic.osm.pbf")
    assert con.execute("SELECT count(*) FROM stg.buildings").fetchone()[0] == 1200
