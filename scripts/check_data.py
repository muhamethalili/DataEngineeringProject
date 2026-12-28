"""Quick look at the downloaded data. Run from the project root:

    uv run python scripts/check_data.py

Prints row counts, the Overture columns, the most common place categories (use them to tune the
keyword lists under places.groups in config.yaml) and the DEM extent. Needs no DuckDB extensions."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402
import rasterio  # noqa: E402

from pristina_active_travel.config import load_config, rpath  # noqa: E402

cfg = load_config()
src = {k: rpath(cfg, v) for k, v in cfg["sources"].items()}
con = duckdb.connect()

for name, p in src.items():
    print(f"{'ok     ' if p.exists() else 'MISSING'} {name:14} {p}")

places = src["places"]
print("\n--- Overture places:", con.execute(f"SELECT count(*) FROM read_parquet('{places.as_posix()}')").fetchone()[0], "rows")
for col, dtype, *_ in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{places.as_posix()}')").fetchall():
    print(f"  {col:20} {str(dtype)[:80]}")

print("\n--- most common taxonomy.primary values (tune places.groups keywords with these)")
for name, n in con.execute(f"""
    SELECT taxonomy.primary, count(*) c FROM read_parquet('{places.as_posix()}')
    GROUP BY 1 ORDER BY c DESC LIMIT 40""").fetchall():
    print(f"  {n:6}  {name}")

print("\n--- places whose taxonomy mentions school / market / transit")
for kw in ("school", "market", "bus", "transit"):
    rows = con.execute(f"""
        SELECT taxonomy.primary, count(*) FROM read_parquet('{places.as_posix()}')
        WHERE lower(taxonomy.primary) LIKE '%{kw}%' GROUP BY 1 ORDER BY 2 DESC LIMIT 8""").fetchall()
    print(f"  {kw}: {rows}")

if src["dem"].exists():
    with rasterio.open(src["dem"]) as d:
        print("\n--- DEM", d.bounds, d.crs, d.res)
