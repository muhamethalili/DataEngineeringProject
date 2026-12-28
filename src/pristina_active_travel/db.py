"""DuckDB helpers: connect, write tables, run numbered SQL files, log row counts."""
from string import Template

import duckdb

from .config import SQL_DIR, rpath

SCHEMAS = ("ref", "stg", "feat", "res")


def connect(cfg, read_only=False):
    path = rpath(cfg, cfg["paths"]["database"])
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    if not read_only:
        for s in SCHEMAS:
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {s}")
    return con


def write_df(con, schema, table, df):
    con.register("_tmp_df", df)
    try:
        con.execute(f"CREATE OR REPLACE TABLE {schema}.{table} AS SELECT * FROM _tmp_df")
    finally:
        con.unregister("_tmp_df")


def run_sql(con, pattern, params=None):
    """Run every sql/<pattern> file in name order. $name placeholders come from params."""
    files = sorted(SQL_DIR.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No SQL files match sql/{pattern}")
    for f in files:
        sql = Template(f.read_text(encoding="utf-8")).substitute(params or {})
        con.execute(sql)


def count(con, table):
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def log_step(con, stage, item, rows_in, rows_out, reason):
    """Record one line of the raw -> stg -> feat reconciliation table."""
    con.execute(
        "CREATE TABLE IF NOT EXISTS ref.reconciliation ("
        "stage VARCHAR, item VARCHAR, rows_in BIGINT, rows_out BIGINT, dropped BIGINT, reason VARCHAR)"
    )
    con.execute("DELETE FROM ref.reconciliation WHERE stage = ? AND item = ?", [stage, item])
    con.execute(
        "INSERT INTO ref.reconciliation VALUES (?, ?, ?, ?, ?, ?)",
        [stage, item, int(rows_in), int(rows_out), int(rows_in) - int(rows_out), reason],
    )


def reset_log(con):
    con.execute("DROP TABLE IF EXISTS ref.reconciliation")
    con.execute("DROP TABLE IF EXISTS ref.step_timings")


def log_timing(con, step, seconds):
    """Record how long a pipeline step took (evidence for the performance section)."""
    con.execute("CREATE TABLE IF NOT EXISTS ref.step_timings (step VARCHAR, seconds DOUBLE)")
    con.execute("DELETE FROM ref.step_timings WHERE step = ?", [step])
    con.execute("INSERT INTO ref.step_timings VALUES (?, ?)", [step, round(float(seconds), 2)])
