"""Build a tiny fake Pristina (street grid, buildings, hillside DEM, places) so the whole pipeline can be
tested without the real downloads. Run by tests/test_pipeline.py; can also be run on its own:

    uv run python tests/make_synthetic_data.py some/empty/folder
"""
import random
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Point, box

LAT0, LON0 = 42.650, 21.150
DLAT, DLON = 0.0009, 0.0012       # about 100 m by 98 m
N = 20                            # blocks per side


def make(root):
    root = Path(root)
    raw = root / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)

    # ---- OSM xml
    nid = [0]
    nodes, ways = [], []

    def node(lat, lon, tags=None):
        # tiny jitter: a perfect grid compresses 30:1 in a .pbf, which GDAL's reader rejects (real data does not)
        nid[0] += 1
        nodes.append((nid[0], lat + rng.gauss(0, 3e-6), lon + rng.gauss(0, 3e-6), tags or {}))
        return nid[0]

    grid = [[node(LAT0 + i * DLAT, LON0 + j * DLON) for j in range(N + 1)] for i in range(N + 1)]
    wid = [0]

    def way(refs, tags):
        wid[0] += 1
        ways.append((wid[0], refs, tags))

    for i in range(N + 1):
        way(grid[i], {"highway": "tertiary" if i % 10 == 0 else "residential"})
    for j in range(N + 1):
        way([grid[i][j] for i in range(N + 1)], {"highway": "residential"})
    way([grid[3][3], node(LAT0 + 3.5 * DLAT, LON0 + 3 * DLON), grid[4][3]], {"highway": "steps"})
    school_block = (N - 3, N - 4)
    for i in range(N):
        for j in range(N):
            for k in range(3):
                la, lo = LAT0 + i * DLAT + 0.0002, LON0 + j * DLON + 0.0002 + k * 0.0003
                c = [node(la, lo), node(la, lo + 0.00018), node(la + 0.00015, lo + 0.00018), node(la + 0.00015, lo)]
                tags = {"building": "apartments" if (i + j + k) % 7 == 0 else "yes"}
                if rng.random() < 0.7:
                    tags["building:levels"] = str(rng.randint(1, 6))
                if (i, j) == school_block and k == 0:
                    tags["amenity"] = "school"
                way(c + [c[0]], tags)
    node(LAT0 + 10.1 * DLAT, LON0 + 10 * DLON, {"highway": "bus_stop"})
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<osm version="0.6" generator="synthetic">']
    for i, la, lo, tags in nodes:
        t = "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags.items())
        lines.append(f'<node id="{i}" lat="{la:.7f}" lon="{lo:.7f}" version="1" timestamp="2026-01-01T00:00:00Z" uid="1" user="u" changeset="1">{t}</node>')
    for i, refs, tags in ways:
        nd = "".join(f'<nd ref="{r}"/>' for r in refs)
        t = "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags.items())
        lines.append(f'<way id="{i}" version="1" timestamp="2026-01-01T00:00:00Z" uid="1" user="u" changeset="1">{nd}{t}</way>')
    lines.append("</osm>")
    (raw / "synthetic.osm").write_text("\n".join(lines), encoding="utf-8")

    # ---- municipality polygon
    gpd.GeoDataFrame({"id": ["test"], "name": ["Synthetic"]},
                     geometry=[box(LON0 - 0.004, LAT0 - 0.004, LON0 + N * DLON + 0.004, LAT0 + N * DLAT + 0.004)],
                     crs=4326).to_parquet(raw / "pristina_municipality.parquet")

    # ---- DEM: gentle slope south, steeper north of lat 42.658
    res = 0.000277778
    lons = [21.10 + k * res + res / 2 for k in range(432)]
    lats = [42.70 - k * res - res / 2 for k in range(288)]
    grid_z = [
        [550 + 3000 * (lat - 42.65) + 8000 * max(lat - 42.658, 0) + rng.gauss(0, 0.5) for _ in lons]
        for lat in lats
    ]
    with rasterio.open(raw / "dem.tif", "w", driver="GTiff", height=len(lats), width=len(lons), count=1,
                       dtype="float32", crs="EPSG:4326", transform=from_origin(21.10, 42.70, res, res), nodata=-32768) as ds:
        ds.write(pd.DataFrame(grid_z, dtype="float32").to_numpy(), 1)   # rasterio needs an array buffer

    # ---- Overture-like places
    def place(i, lat, lon, conf, primary, hier):
        return {"id": f"p{i}", "confidence": conf, "geometry": Point(lon, lat), "basic_category": primary,
                "names": {"primary": f"place {i}"},
                "taxonomy": {"primary": primary, "hierarchy": hier, "alternates": []}}
    rows = [
        place(1, LAT0 + 15 * DLAT, LON0 + 5 * DLON, 0.9, "elementary_school", ["education", "school", "elementary_school"]),
        place(2, LAT0 + 2 * DLAT, LON0 + 15 * DLON, 0.2, "high_school", ["education", "school", "high_school"]),
        place(3, LAT0 + 5 * DLAT, LON0 + 5 * DLON, 0.9, "driving_school", ["education", "driving_school"]),
        place(4, LAT0 + 8 * DLAT, LON0 + 8 * DLON, 0.8, "grocery_store", ["retail", "food", "grocery_store"]),
        place(5, LAT0 + 3 * DLAT, LON0 + 12 * DLON, 0.8, "supermarket", ["retail", "food", "supermarket"]),
        place(6, LAT0 + 18 * DLAT, LON0 + 18 * DLON, 0.7, "convenience_store", ["retail", "convenience_store"]),
        place(7, LAT0 + 10 * DLAT, LON0 + 2 * DLON, 0.9, "bus_station", ["travel", "transit", "bus_station"]),
        place(8, LAT0 + 1 * DLAT, LON0 + 1 * DLON, 0.9, "cafe", ["food", "cafe"]),
    ]
    gpd.GeoDataFrame(rows, crs=4326).to_parquet(raw / "places.parquet")
    return root


def synthetic_overrides():
    return {"sources": {"osm_pbf": "data/raw/synthetic.osm", "dem": "data/raw/dem.tif"},
            "modeling": {"n_splits": 3}}


if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else "synthetic_project")
