"""Step 5: reconciliation table and data-quality checks. Reads the warehouse, writes build/tables and build/reports."""
from .config import rpath
from .db import count


def checks(cfg, con):
    res = []

    def add(name, ok, detail):
        res.append((name, bool(ok), detail))

    for t in ("stg.buildings", "stg.places", "stg.road_nodes", "stg.road_edges", "feat.hex_features", "res.hex_scores", "res.ranking"):
        try:
            n = count(con, t)
            add(f"{t} is not empty", n > 0, f"{n} rows")
        except Exception as e:      # table missing
            add(f"{t} exists", False, str(e).splitlines()[0])
    q = lambda sql: con.execute(sql).fetchone()[0]
    try:
        add("no hexagon without id", q("SELECT count(*) FROM feat.hex_features WHERE hex_id IS NULL") == 0, "")
        add("scores within 0-100", q("SELECT count(*) FROM res.hex_scores WHERE walk_score NOT BETWEEN 0 AND 100 OR bike_score NOT BETWEEN 0 AND 100") == 0, "")
        n_rank, top_n = count(con, "res.ranking"), cfg["scoring"]["top_n"]
        add(f"top-{top_n} list is full", n_rank == top_n, f"{n_rank} rows (fewer means fewer than {top_n} hexagons need action)")
        unreachable = q("SELECT 100.0 * count(*) FILTER (WHERE primary_school_min IS NULL) / count(*) FROM res.hex_scores")
        add("schools reachable from most hexagons", unreachable < 50, f"{unreachable:.1f}% of hexagons have no reachable school")
        add("every ranked hexagon has a rank", q("SELECT count(*) FROM res.hex_scores WHERE priority_score > 0 AND priority_rank IS NULL") == 0, "")
        stuck = q("SELECT 100.0 * count(*) FILTER (WHERE snap_walk_m IS NULL) / count(*) FROM feat.hex_features")
        add("hexagon centres snap to streets", stuck < 20, f"{stuck:.1f}% of hexagon centres are farther than snap_max_m from a street")
    except Exception as e:
        add("result checks ran", False, str(e).splitlines()[0])
    return res


def run(cfg, con):
    recon = con.execute("SELECT stage, item, rows_in, rows_out, dropped, reason FROM ref.reconciliation").df()
    results = checks(cfg, con)
    tables = rpath(cfg, cfg["paths"]["build"]) / "tables"
    reports = rpath(cfg, cfg["paths"]["build"]) / "reports"
    tables.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    recon.to_csv(tables / "reconciliation.csv", index=False)
    lines = ["# Data quality report", "", "## Checks", ""]
    for name, ok, detail in results:
        lines.append(f"- [{'x' if ok else ' '}] {name}" + (f": {detail}" if detail else ""))
    lines += ["", "## Reconciliation (every dropped row explained)", "", recon.to_markdown(index=False) if hasattr(recon, "to_markdown") and _has_tabulate() else recon.to_string(index=False)]
    (reports / "data_quality.md").write_text("\n".join(lines), encoding="utf-8")
    failed = [r for r in results if not r[1]]
    print(f"validate: {len(results) - len(failed)}/{len(results)} checks passed; report in {reports}")
    for name, _, detail in failed:
        print(f"  FAILED: {name} {detail}")
    return not failed


def _has_tabulate():
    try:
        import tabulate  # noqa: F401
        return True
    except ImportError:
        return False
