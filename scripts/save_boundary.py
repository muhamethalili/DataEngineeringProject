"""Save the Pristina municipality (and city) polygons from the Overture division file.

    uv run python scripts/save_boundary.py

Reads data/raw/division_area.parquet, writes data/raw/pristina_municipality.parquet and
data/raw/pristina_locality.parquet. Uses geopandas, so no DuckDB extension is needed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pristina_active_travel.config import load_config, rpath  # noqa: E402
from pristina_active_travel.geo import read_geoparquet          # noqa: E402

IDS = {
    "pristina_municipality": "312e4806-eedc-47f5-8fd8-ccd0c6bce66c",   # Komuna e Prishtines
    "pristina_locality": "ea21f615-d473-4e2c-9ded-e36b30d229c5",       # Prishtine (city)
}

cfg = load_config()
g = read_geoparquet(rpath(cfg, "data/raw/division_area.parquet"))
g["name"] = g["names"].map(lambda d: d.get("primary") if isinstance(d, dict) else None)
for out_name, id_ in IDS.items():
    sel = g[g["id"] == id_][["id", "subtype", "name", "geometry"]]
    if len(sel) != 1:
        raise SystemExit(f"Expected exactly one row for {out_name} ({id_}), found {len(sel)}. Search by name instead.")
    sel.to_parquet(rpath(cfg, f"data/raw/{out_name}.parquet"))
    b = sel.total_bounds
    print(f"{out_name}: {sel['name'].iloc[0]!r}, bounds lon {b[0]:.3f}..{b[2]:.3f}, lat {b[1]:.3f}..{b[3]:.3f}")
