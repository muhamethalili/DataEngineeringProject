"""Step 1: check the downloaded files, write the source manifest, export roads and buildings from OSM.

Raw files are never edited. The OSM export only converts the PBF into Parquet tables.
"""
import hashlib
import re
from datetime import datetime, timezone

import geopandas as gpd
import pandas as pd
import pyogrio

from .config import rpath
from .geo import read_geoparquet
from .db import log_step, write_df

TAG_RE = re.compile(r'"([^"]+)"=>"((?:[^"\\]|\\.)*)"')


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def parse_tags(s):
    """GDAL's OSM driver stores extra tags as '"key"=>"value","key2"=>"value2"'."""
    if not isinstance(s, str) or not s:
        return {}
    return {k: v for k, v in TAG_RE.findall(s)}


def build_manifest(cfg, con):
    """Record size, date and SHA-256 of every source file in ref.manifest."""
    rows, missing = [], []
    for name, rel in cfg["sources"].items():
        p = rpath(cfg, rel)
        if p.exists():
            st = p.stat()
            rows.append({
                "name": name, "path": rel, "bytes": st.st_size,
                "modified_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                "sha256": sha256(p),
            })
        else:
            missing.append(name)
    manifest = pd.DataFrame(rows)
    for k, v in (cfg.get("source_notes") or {}).items():
        manifest.loc[len(manifest)] = {"name": f"note:{k}", "path": "", "bytes": 0, "modified_utc": "", "sha256": str(v)}
    write_df(con, "ref", "manifest", manifest)
    return missing


def _bbox(cfg, pad=0.02):
    muni = read_geoparquet(rpath(cfg, cfg["sources"]["municipality"]))
    if muni.crs is None:
        muni = muni.set_crs(4326)
    minx, miny, maxx, maxy = muni.to_crs(4326).total_bounds
    return (minx - pad, miny - pad, maxx + pad, maxy + pad)


def export_osm(cfg, con, force=False):
    """Export roads, buildings and OSM schools/bus stops from the .osm.pbf to Parquet."""
    out_roads = rpath(cfg, cfg["sources"]["roads"])
    out_b = rpath(cfg, cfg["sources"]["buildings"])
    out_poi = rpath(cfg, cfg["sources"]["osm_pois"])
    if out_roads.exists() and out_b.exists() and out_poi.exists() and not force:
        print("extract: roads, buildings and OSM POIs already exported (use --force to redo)")
        return
    pbf = rpath(cfg, cfg["sources"]["osm_pbf"])
    bbox = _bbox(cfg)

    lines = pyogrio.read_dataframe(pbf, layer="lines", bbox=bbox)
    roads = lines[lines["highway"].notna()].copy()
    roads["osm_id"] = roads["osm_id"].astype(str)
    roads[["osm_id", "name", "highway", "geometry"]].to_parquet(out_roads)
    log_step(con, "raw", "osm roads (lines with highway tag)", len(lines), len(roads),
             "lines without a highway tag (rivers, fences, power lines, ...)")

    polys = pyogrio.read_dataframe(pbf, layer="multipolygons", bbox=bbox)
    b = polys[polys["building"].notna()].copy()
    tags = b["other_tags"].map(parse_tags)
    b["levels"] = tags.map(lambda t: t.get("building:levels"))
    b["osm_id"] = b["osm_way_id"].fillna(b["osm_id"]).astype(str)
    b[["osm_id", "building", "levels", "geometry"]].to_parquet(out_b)
    log_step(con, "raw", "osm buildings (polygons with building tag)", len(polys), len(b),
             "polygons without a building tag (land use, parks, water, ...)")

    pois = []
    sch = polys[polys["amenity"].isin(["school", "kindergarten"])].copy()
    if len(sch):
        pois.append(gpd.GeoDataFrame({"kind": "school", "osm_id": sch["osm_id"].astype(str).values},
                                     geometry=sch.geometry.representative_point().values, crs=polys.crs))
    pts = pyogrio.read_dataframe(pbf, layer="points", bbox=bbox)
    ptags = pts["other_tags"].map(parse_tags)
    is_bus = (pts["highway"] == "bus_stop") | ptags.map(lambda t: t.get("public_transport") in ("platform", "stop_position"))
    is_school = ptags.map(lambda t: t.get("amenity") in ("school", "kindergarten"))
    for kind, mask in (("transit", is_bus), ("school", is_school)):
        sub = pts[mask]
        if len(sub):
            pois.append(gpd.GeoDataFrame({"kind": kind, "osm_id": sub["osm_id"].astype(str).values},
                                         geometry=sub.geometry.values, crs=pts.crs))
    if pois:
        poi = pd.concat(pois, ignore_index=True)
    else:
        poi = gpd.GeoDataFrame({"kind": [], "osm_id": []}, geometry=[], crs=4326)
    gpd.GeoDataFrame(poi, crs=4326).to_parquet(out_poi)
    log_step(con, "raw", "osm schools and bus stops", len(poi), len(poi), "kept all")


def run(cfg, con, force=False):
    missing = build_manifest(cfg, con)
    optional = {"census_csv", "roads", "buildings", "osm_pois", "census_pdf"}
    hard_missing = [m for m in missing if m not in optional]
    if hard_missing:
        raise FileNotFoundError(f"Missing source files (see config.yaml sources): {hard_missing}")
    export_osm(cfg, con, force=force)
    build_manifest(cfg, con)      # again, so the exported files are hashed too
    print(f"extract: manifest written ({len(cfg['sources'])} sources)")
