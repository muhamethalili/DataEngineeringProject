"""Measure representative queries on the results warehouse and write build/reports/performance.md.

    uv run python scripts/benchmark.py

Every query is a parameterised statement of the kind the API and the dashboard run. The same filter
is timed on the indexed table and on an unindexed copy, and the pipeline step timings recorded in
ref.step_timings are listed at the end.
"""
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import duckdb  # noqa: E402

from pristina_active_travel.config import load_config, rpath  # noqa: E402

REPEATS = 15


def timed(con, sql, params, repeats=REPEATS):
    seconds = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        con.execute(sql, params).fetchall()
        seconds.append(time.perf_counter() - t0)
    return statistics.median(seconds) * 1000.0        # milliseconds


def main():
    cfg = load_config()
    db = rpath(cfg, cfg["paths"]["database"])
    con = duckdb.connect(str(db))          # read-write: the script creates one temporary table for the comparison
    hex_id = con.execute("SELECT hex_id FROM res.hex_scores LIMIT 1").fetchone()[0]

    queries = [
        ("Point lookup of one hexagon (API GET /hexagons/{id})",
         "SELECT * FROM res.hex_scores WHERE hex_id = ?", [hex_id]),
        ("Ranked top-20 list (API GET /ranking)",
         "SELECT * FROM res.ranking ORDER BY priority_rank LIMIT 20", []),
        ("Filtered list: type + minimum walk score (API GET /hexagons)",
         "SELECT hex_id, walk_score FROM res.hex_scores WHERE investment_type = ? AND walk_score >= ? "
         "ORDER BY walk_score LIMIT 100", ["school_route_upgrade", 30.0]),
        ("City summary (API GET /summary)",
         "SELECT count(*), avg(walk_score), count(*) FILTER (WHERE investment_type <> 'no_action') "
         "FROM res.hex_scores", []),
        ("Type summary (API GET /type-summary)",
         "SELECT investment_type, count(*) FROM res.hex_scores GROUP BY 1", []),
        ("Interventions of one hexagon (API GET /interventions)",
         "SELECT * FROM app.interventions WHERE hex_id = ?", [hex_id]),
    ]
    rows = [(name, timed(con, sql, params)) for name, sql, params in queries]

    # indexed table vs an unindexed copy of it, same filter
    con.execute("CREATE TEMP TABLE plain_scores AS SELECT * FROM res.hex_scores")
    idx_ms = timed(con, queries[2][1], queries[2][2])
    plain_ms = timed(con, "SELECT hex_id, walk_score FROM plain_scores WHERE investment_type = ? "
                          "AND walk_score >= ? ORDER BY walk_score LIMIT 100", queries[2][2])
    n_hex = con.execute("SELECT count(*) FROM res.hex_scores").fetchone()[0]

    timings = []
    try:
        timings = con.execute("SELECT step, seconds FROM ref.step_timings ORDER BY seconds DESC").fetchall()
    except duckdb.Error:
        pass
    con.close()

    reports = rpath(cfg, cfg["paths"]["build"]) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Performance measurements",
        "",
        f"Table size: {n_hex} scored hexagons. Each query is the median of {REPEATS} runs (ms).",
        "",
        "| Query | Median (ms) |",
        "|---|---|",
    ]
    lines += [f"| {name} | {ms:.2f} |" for name, ms in rows]
    lines += [
        "",
        "## Index effect on the filtered list",
        "",
        f"- `res.hex_scores` with indexes: **{idx_ms:.2f} ms**",
        f"- identical unindexed copy: **{plain_ms:.2f} ms**",
        "",
        "DuckDB scans a columnar table of this size in well under a millisecond, so the index is not the",
        "main cost at this scale; it keeps point lookups and the ordered top-N list stable when the table",
        "grows, and every API query is bounded by LIMIT/OFFSET.",
        "",
        "## Pipeline step timings (ref.step_timings)",
        "",
        "| Step | Seconds |",
        "|---|---|",
    ]
    lines += [f"| {step} | {sec:.1f} |" for step, sec in timings] or ["| (not recorded yet) | |"]
    out = reports / "performance.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nbenchmark: written to {out}")


if __name__ == "__main__":
    main()
