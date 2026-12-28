"""One entry point for the whole pipeline.

    uv run python run_pipeline.py all            # rebuild everything from config.yaml
    uv run python run_pipeline.py staging        # or a single step
    uv run python run_pipeline.py experiments    # sensitivity runs (needs a finished baseline)

Steps: extract, staging, features, scoring, modeling, maps, validate, experiments, all
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from pristina_active_travel import experiments, extract, features, maps, modeling, scoring, staging, validate  # noqa: E402
from pristina_active_travel.config import load_config  # noqa: E402
from pristina_active_travel.db import connect, log_timing, reset_log  # noqa: E402

STEPS = ["extract", "staging", "features", "scoring", "modeling", "maps", "validate"]


def run_step(name, cfg, con, force):
    t0 = time.time()
    if name == "extract":
        extract.run(cfg, con, force=force)
    elif name == "staging":
        staging.run(cfg, con)
    elif name == "features":
        features.run(cfg, con)
    elif name == "scoring":
        scoring.run(cfg, con)
    elif name == "modeling":
        modeling.run(cfg, con)
    elif name == "maps":
        maps.build_maps(cfg, con)
    elif name == "validate":
        validate.run(cfg, con)
    seconds = time.time() - t0
    log_timing(con, name, seconds)
    print(f"-- {name} done in {seconds:.1f}s\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=STEPS + ["experiments", "all"])
    ap.add_argument("--config", default=None, help="path to a config file (default: config.yaml)")
    ap.add_argument("--force", action="store_true", help="redo the OSM export even if the Parquet files exist")
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.step == "experiments":
        experiments.run(cfg)
        return
    con = connect(cfg)
    if args.step == "all":
        reset_log(con)
    for name in (STEPS if args.step == "all" else [args.step]):
        run_step(name, cfg, con, args.force)
    con.close()


if __name__ == "__main__":
    main()
