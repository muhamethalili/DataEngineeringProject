"""Step 4: access scores, investment typology, priority ranking (SQL), then export tables and maps."""
from .config import rpath
from .db import count, log_step, run_sql


def score_params(cfg):
    s = cfg["scoring"]
    mode = s["primary_mode"]
    if mode not in ("walk", "bike"):
        raise ValueError("scoring.primary_mode must be 'walk' or 'bike'")
    t = s["typology"]
    w = s["group_weights"]
    return {
        "walk_good": s["walk"]["good_min"], "walk_max": s["walk"]["max_min"],
        "bike_good": s["bike"]["good_min"], "bike_max": s["bike"]["max_min"],
        "w_school": w["school"], "w_shop": w["shop"], "w_transit": w["transit"],
        "primary_score": f"{mode}_score", "primary_school_min": f"{mode}_school_min",
        "good_score": t["good_score"][mode], "school_far_min": t["school_far_min"][mode],
        "low_intersections": t["low_intersections_per_km2"], "steep_grade": t["steep_p90_grade"],
        "old_stock": t["old_stock"], "era_weight": s["priority"]["era_weight"],
        "top_n": s["top_n"],
    }


def export_tables(cfg, con):
    out = rpath(cfg, cfg["paths"]["build"]) / "tables"
    out.mkdir(parents=True, exist_ok=True)
    con.execute("SELECT * FROM res.ranking").df().to_csv(out / f"top{cfg['scoring']['top_n']}.csv", index=False)
    con.execute("SELECT * FROM res.hex_scores").df().to_csv(out / "hex_scores.csv", index=False)
    con.execute("SELECT * FROM res.type_summary").df().to_csv(out / "type_summary.csv", index=False)


def run(cfg, con):
    run_sql(con, "3?_res_*.sql", score_params(cfg))
    log_step(con, "res", "hexagons ranked (priority above 0)", count(con, "res.hex_scores"),
             con.execute("SELECT count(*) FROM res.hex_scores WHERE priority_rank IS NOT NULL").fetchone()[0],
             "no_action hexagons are scored but not ranked")
    export_tables(cfg, con)
    print(f"scoring: {count(con, 'res.hex_scores')} hexagons scored, top {count(con, 'res.ranking')} saved")
    print(con.execute("SELECT * FROM res.type_summary").df().to_string(index=False))
