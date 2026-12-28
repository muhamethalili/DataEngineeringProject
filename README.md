# Pristina walking and cycling investment pipeline

Scores every H3 hexagon of the Municipality of Prishtina for walking and cycling (terrain-priced travel
time to schools, shops and transit), classifies the kind of street investment it needs, and ranks the
blocks to fix first. Everything comes from open data: OSM, Overture Maps, Copernicus DEM, Census 2024.

## Set up (once)

```powershell
uv sync                                   # installs everything in pyproject.toml
uv run python scripts/check_data.py       # are all downloads there and readable?
uv run python scripts/save_boundary.py    # writes the two boundary polygons
```

Folder layout and what each file does: see section 12 of the guide. Put the downloads in `data/raw/`
(flat, no subfolders). If `uv sync` fails on a package, your Python version may be too new: put
`3.12` in `.python-version` and run `uv sync` again.

## Run

```powershell
uv run python run_pipeline.py all          # extract, staging, features, scoring, modeling, maps, validate
uv run python run_pipeline.py staging      # or one step at a time
uv run python run_pipeline.py experiments  # sensitivity runs listed in config.yaml
uv run streamlit run app.py                # dashboard (stop it before rebuilding: DuckDB allows one writer)
uv run pytest tests                        # tests on a synthetic city, no real data needed
```

`all` takes a few minutes on the real data (the first run also converts the OSM file to Parquet).
Use `--force` to redo that conversion.

## Before you trust the first result

1. **Tune the destination keywords.** Staging prints how many Overture places fall into each group and
   the top taxonomy values. Adjust `places.groups` in `config.yaml` until schools, shops and bus stops look right.
2. **Fill in the census share** (`era.census_old_share`, or `census_csv` + `census_old_periods`) from Tab 4.13.
   Until then the era proxy uses building attributes only.
3. **Read the smoke-test numbers** in `ref.reconciliation` / `build/reports/data_quality.md`: building
   count, how many buildings have levels, how many places were dropped and why.

## What is a proxy or an assumption

Every value marked ASSUMPTION in `config.yaml` is a modelling choice, not a measurement: hex size, the
bike speed model, destination weights, the score decay (full score within 5 minutes, zero beyond 20), the
typology thresholds, the DEM smoothing and the era proxy. The era proxy is built from census share,
building type, levels and footprint size because Kosovo OSM has no building age. Change them in one
place and use `experiments` to see how much the top-20 list moves.

## Outputs (all in `build/`, safe to delete and rebuild)

- `pristina.duckdb`: tables in schemas `ref` (manifest, reconciliation), `stg`, `feat`, `res`
- `tables/top20.csv`, `hex_scores.csv`, `type_summary.csv`, `reconciliation.csv`, `experiments.csv`
- `maps/walkability.html`, `typology.html`, `school_access.html`, `terrain.html`
- `reports/data_quality.md`
