"""Re-run staging -> scoring with changed settings (config.yaml `experiments`) and compare the top-N lists.
Each experiment writes to build/exp/<name>/. Result: build/tables/experiments.csv."""
import numpy as np
import pandas as pd

from . import features, scoring, staging
from .config import deep_update, rpath
from .db import connect, reset_log


def _match_share(base, other, radius_m):
    """Share of baseline top-N hexagons that have an experiment top-N hexagon within radius_m."""
    if base.empty or other.empty:
        return float("nan")
    la1, lo1 = np.radians(base["lat"].to_numpy())[:, None], np.radians(base["lon"].to_numpy())[:, None]
    la2, lo2 = np.radians(other["lat"].to_numpy())[None, :], np.radians(other["lon"].to_numpy())[None, :]
    a = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    dist = 2 * 6371000 * np.arcsin(np.sqrt(a))
    return float((dist.min(axis=1) <= radius_m).mean())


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
