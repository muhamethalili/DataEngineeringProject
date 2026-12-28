"""Build a demo warehouse from the synthetic city, so the dashboard and the API can be tried
without the real downloads (also used by the Docker image).

    uv run python scripts/build_demo_db.py

The synthetic inputs go to build/demo/data/raw, so the real downloads in data/raw stay untouched;
the resulting database is the usual build/pristina.duckdb.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import make_synthetic_data as syn  # noqa: E402
from pristina_active_travel import extract, features, maps, modeling, scoring, staging, validate  # noqa: E402
from pristina_active_travel.config import load_config  # noqa: E402
from pristina_active_travel.db import connect, reset_log  # noqa: E402


def main():
    syn.make(ROOT / "build" / "demo")
    raw = "build/demo/data/raw"
    ov = syn.synthetic_overrides()
    ov["sources"] = {
        "osm_pbf": f"{raw}/synthetic.osm",
        "dem": f"{raw}/dem.tif",
        "places": f"{raw}/places.parquet",
        "municipality": f"{raw}/pristina_municipality.parquet",
        "roads": f"{raw}/roads.parquet",
        "buildings": f"{raw}/buildings.parquet",
        "osm_pois": f"{raw}/osm_pois.parquet",
    }
    cfg = load_config(root=ROOT, overrides=ov)
    con = connect(cfg)
    reset_log(con)
    extract.run(cfg, con)
    staging.run(cfg, con)
    features.run(cfg, con)
    scoring.run(cfg, con)
    modeling.run(cfg, con)
    maps.build_maps(cfg, con)
    validate.run(cfg, con)
    con.close()
    print("demo database written to", ROOT / cfg["paths"]["database"])


if __name__ == "__main__":
    main()
