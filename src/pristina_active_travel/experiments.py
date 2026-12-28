"""Re-run staging -> scoring with changed settings (config.yaml `experiments`) and compare the top-N lists.
Each experiment writes to build/exp/<name>/. Result: build/tables/experiments.csv."""
import math

import pandas as pd

from . import features, scoring, staging
from .config import deep_update, rpath
from .db import connect, reset_log


def _haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres between two lon/lat points."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def _match_share(base, other, radius_m):
    """Share of baseline top-N hexagons that have an experiment top-N hexagon within radius_m."""
    if base.empty or other.empty:
        return float("nan")
    picks = list(zip(other["lat"], other["lon"]))
    matched = sum(any(_haversine_m(la, lo, la2, lo2) <= radius_m for la2, lo2 in picks)
                  for la, lo in zip(base["lat"], base["lon"]))
    return matched / len(base)


def _summary(name, con, base_top, radius):
    top = con.execute("SELECT lat, lon FROM res.ranking").df()
    s = con.execute("SELECT count(*) n, avg(walk_score) w, avg(bike_score) b FROM res.hex_scores").fetchone()
    types = con.execute("SELECT investment_type, count(*) c FROM res.hex_scores GROUP BY 1").df().set_index("investment_type")["c"]
    share = (types / types.sum()).round(3).to_dict()
    return {"experiment": name, "hexagons": s[0], "mean_walk_score": round(s[1], 1), "mean_bike_score": round(s[2], 1),
            "top_matches_baseline": None if base_top is None else round(_match_share(base_top, top, radius), 2),
            **{f"share_{k}": v for k, v in share.items()}}


def run(cfg):
    build = cfg["paths"]["build"]
    radius = cfg.get("experiment_match_m", 400)
    con = connect(cfg)
    base_top = con.execute("SELECT lat, lon FROM res.ranking").df()
    rows = [_summary("baseline", con, None, radius)]
    con.close()
    for exp in cfg.get("experiments", []):
        name = exp["name"]
        c = deep_update(cfg, exp.get("overrides", {}))
        c["paths"] = {"build": f"{build}/exp/{name}", "database": f"{build}/exp/{name}/pristina.duckdb"}
        print(f"experiments: running {name} ...")
        econ = connect(c)
        reset_log(econ)
        staging.run(c, econ)
        features.run(c, econ)
        scoring.run(c, econ)
        rows.append(_summary(name, econ, base_top, radius))
        econ.close()
    out = rpath(cfg, build) / "tables"
    out.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df.to_csv(out / "experiments.csv", index=False)
    print(df.to_string(index=False))
    return df
