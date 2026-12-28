"""Step 2: clean the raw data, give everything an H3 cell, attach elevation, build the street graph.

Python does the geometry (projection, centroids, DEM sampling, noding); the numbered
sql/10_stg_*.sql files do the set-based cleaning inside DuckDB.
"""
import h3
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from pyproj import Transformer
from rasterio.windows import Window
from scipy.ndimage import map_coordinates, uniform_filter

from .config import rpath
from .geo import read_geoparquet
from .db import count, log_step, run_sql, write_df


# ----------------------------------------------------------------------------- boundary
def load_boundary(cfg):
    """Return (municipality in metres, buffered municipality in metres, buffered municipality in lon/lat)."""
    metric = cfg["study_area"]["crs_metric"]
    g = read_geoparquet(rpath(cfg, cfg["sources"]["municipality"]))
    if g.crs is None:
        g = g.set_crs(4326)
    g = g.to_crs(metric)
    geom_m = g.geometry.union_all() if hasattr(g.geometry, "union_all") else g.geometry.unary_union
    buf_m = geom_m.buffer(cfg["study_area"]["graph_buffer_m"])
    buf_ll = gpd.GeoSeries([buf_m], crs=metric).to_crs(4326).iloc[0]
    return geom_m, buf_m, buf_ll


# ----------------------------------------------------------------------------- DEM
class Dem:
    """A smoothed window of the elevation raster, sampled with bilinear interpolation."""

    def __init__(self, arr, transform):
        self.arr, self.transform = arr, transform

    def sample(self, lon, lat):
        t = self.transform
        col = (np.asarray(lon) - t.c) / t.a - 0.5
        row = (np.asarray(lat) - t.f) / t.e - 0.5
        return map_coordinates(self.arr, [row, col], order=1, mode="nearest")


def load_dem(cfg, bounds_ll, pad=0.01):
    path = rpath(cfg, cfg["sources"]["dem"])
    size = int(cfg["terrain"]["dem_smooth_cells"])
    with rasterio.open(path) as ds:
        minx, miny, maxx, maxy = bounds_ll
        r0, c0 = ds.index(minx - pad, maxy + pad)
        r1, c1 = ds.index(maxx + pad, miny - pad)
        r0, r1 = sorted((max(0, r0), min(ds.height - 1, r1)))
        c0, c1 = sorted((max(0, c0), min(ds.width - 1, c1)))
        win = Window(c0, r0, c1 - c0 + 1, r1 - r0 + 1)
        arr = ds.read(1, window=win).astype("float64")
        transform = ds.window_transform(win)
        if ds.nodata is not None:
            arr[arr == ds.nodata] = np.nan
    valid = np.isfinite(arr)
    filled = np.where(valid, arr, 0.0)
    num = uniform_filter(filled, size=size, mode="nearest")
    den = uniform_filter(valid.astype("float64"), size=size, mode="nearest")
    smooth = np.where(den > 0, num / np.maximum(den, 1e-9), np.nan)
    # remaining gaps take the window mean so interpolation never returns NaN
    smooth = np.where(np.isfinite(smooth), smooth, np.nanmean(smooth) if valid.any() else 0.0)
    return Dem(smooth, transform)


def smooth_profile(d, z, half_window):
    """Mean of z over +/- half_window metres along a street (d = cumulative distance)."""
    cs = np.concatenate([[0.0], np.cumsum(z)])
    lo = np.searchsorted(d, d - half_window, side="left")
    hi = np.searchsorted(d, d + half_window, side="right")
    return (cs[hi] - cs[lo]) / (hi - lo)


# ----------------------------------------------------------------------------- buildings
def era_building_score(cfg, footprint, btype, levels):
    """PROXY in [0, 1]: how likely a building belongs to older housing stock (assumption, not data)."""
    e = cfg["era"]
    small, large = e["small_footprint_m2"], e["large_footprint_m2"]
    size = np.clip((large - footprint) / (large - small), 0, 1)
    typ = btype.map(e["type_scores"]).fillna(e["default_type_score"]).to_numpy(dtype=float)
    lv = np.where(np.isnan(levels), 0.35, np.where(levels >= 5, 1.0, np.where(levels >= 3, 0.5, 0.2)))
    w = e["weights"]
    return (w["size"] * size + w["type"] * typ + w["levels"] * lv) / (w["size"] + w["type"] + w["levels"])


def stage_buildings(cfg, con, geom_m):
    metric, res = cfg["study_area"]["crs_metric"], cfg["h3"]["resolution"]
    b = read_geoparquet(rpath(cfg, cfg["sources"]["buildings"]))
    n_raw = len(b)
    b = b[b.geometry.notna() & ~b.geometry.is_empty]
    n_geom = len(b)
    bm = b.to_crs(metric)
    cent = bm.geometry.centroid
    inside = cent.within(geom_m).to_numpy()
    bm, cent, b = bm[inside], cent[inside], b[inside]
    cll = gpd.GeoSeries(cent.values, crs=metric).to_crs(4326)
    lon, lat = cll.x.to_numpy(), cll.y.to_numpy()
    levels = pd.to_numeric(b["levels"], errors="coerce").to_numpy(dtype=float)
    levels = np.where((levels < 1) | (levels > cfg["buildings"]["max_levels"]), np.nan, np.round(levels))
    btype = b["building"].astype(str).str.lower().reset_index(drop=True)
    footprint = bm.geometry.area.to_numpy()
    pre = pd.DataFrame({
        "building_id": b["osm_id"].astype(str).to_numpy(),
        "hex_id": [h3.latlng_to_cell(la, lo, res) for la, lo in zip(lat, lon)],
        "lat": lat, "lon": lon,
        "footprint_m2": footprint,
        "levels_raw": levels,
        "btype": btype.to_numpy(),
        "era_building_score": era_building_score(cfg, footprint, btype, levels),
    })
    write_df(con, "stg", "buildings_pre", pre)
    log_step(con, "stg", "buildings: empty geometry", n_raw, n_geom, "geometry missing or empty")
    log_step(con, "stg", "buildings: inside municipality", n_geom, len(pre),
             "centroid outside the municipality boundary")


# ----------------------------------------------------------------------------- places
def classify(text, groups):
    for name, g in groups.items():
        if any(k in text for k in g["keywords"]) and not any(x in text for x in g.get("exclude", [])):
            return name
    return None


def _tax_fields(tax):
    if not isinstance(tax, dict):
        return "", ""
    h = tax.get("hierarchy")
    h = [] if h is None else list(h)
    return str(tax.get("primary") or ""), " > ".join(h)


def stage_places(cfg, con, buf_ll):
    groups = cfg["places"]["groups"]
    pl = read_geoparquet(rpath(cfg, cfg["sources"]["places"]))
    n_raw = len(pl)
    pl = pl[pl.geometry.notna() & ~pl.geometry.is_empty].copy()
    if pl.crs is not None and pl.crs.to_epsg() != 4326:
        pl = pl.to_crs(4326)
    pl["geometry"] = pl.geometry.representative_point()
    pl = pl[pl.geometry.within(buf_ll)]
    fields = pl["taxonomy"].map(_tax_fields) if "taxonomy" in pl else pd.Series([("", "")] * len(pl), index=pl.index)
    primary = fields.map(lambda t: t[0])
    hier = fields.map(lambda t: t[1])
    basic = pl["basic_category"].fillna("") if "basic_category" in pl else ""
    text = (primary + " " + hier + " " + basic).str.lower()
    grp = text.map(lambda t: classify(t, groups))
    over = pd.DataFrame({
        "place_id": pl["id"].astype(str).to_numpy(), "source": "overture", "grp": grp.to_numpy(),
        "confidence": pl["confidence"].to_numpy(dtype=float) if "confidence" in pl else np.nan,
        "lon": pl.geometry.x.to_numpy(), "lat": pl.geometry.y.to_numpy(),
        "taxonomy_primary": primary.to_numpy(),
    })
    parts = [over]
    poi_path = rpath(cfg, cfg["sources"]["osm_pois"])
    n_osm = 0
    if poi_path.exists():
        poi = read_geoparquet(poi_path)
        poi = poi[poi.geometry.notna()]
        poi = poi[poi.geometry.within(buf_ll)]
        n_osm = len(poi)
        parts.append(pd.DataFrame({
            "place_id": ("osm:" + poi["osm_id"].astype(str)).to_numpy(), "source": "osm",
            "grp": poi["kind"].to_numpy(), "confidence": np.nan,
            "lon": poi.geometry.x.to_numpy(), "lat": poi.geometry.y.to_numpy(),
            "taxonomy_primary": "osm",
        }))
    pre = pd.concat(parts, ignore_index=True)
    write_df(con, "stg", "places_pre", pre)
    log_step(con, "stg", "places: inside buffered boundary", n_raw + n_osm, len(pre),
             "outside the municipality plus graph buffer, or empty geometry")
    # diagnostics so the keyword lists in config.yaml can be tuned
    print("staging: Overture places by group:", over["grp"].value_counts(dropna=False).to_dict())
    print("staging: top taxonomy values:", primary.value_counts().head(15).to_dict())


# ----------------------------------------------------------------------------- streets
def stage_roads(cfg, con, buf_ll, dem):
    metric, res = cfg["study_area"]["crs_metric"], cfg["h3"]["resolution"]
    t, tr = cfg["terrain"], cfg["travel"]
    r = read_geoparquet(rpath(cfg, cfg["sources"]["roads"]))
    n_raw = len(r)
    r = r[r.geometry.notna() & r.geometry.intersects(buf_ll)]
    n_near = len(r)
    both = set(tr["walk"]["exclude"]) & set(tr["bike"]["exclude"])
    r = r[~r["highway"].isin(both)]
    r = r.explode(index_parts=False).reset_index(drop=True)
    r = r[r.geometry.geom_type == "LineString"].reset_index(drop=True)
    log_step(con, "stg", "road ways near municipality", n_raw, len(r),
             "outside the buffered boundary, or for neither walking nor cycling (motorways)")

    coords, idx = shapely.get_coordinates(np.asarray(r.geometry.values, dtype=object), return_index=True)
    lon, lat = coords[:, 0], coords[:, 1]
    key = np.round(lon * 1e6).astype("int64") * 100_000_000 + np.round(lat * 1e6).astype("int64")
    node_of_vertex, uniq = pd.factorize(key)
    n_nodes = len(uniq)
    tf = Transformer.from_crs(4326, metric, always_xy=True)
    x, y = tf.transform(lon, lat)
    x, y = np.asarray(x), np.asarray(y)
    z = dem.sample(lon, lat)

    # smooth elevation along each street so tiny edges do not create fake slopes
    starts = np.r_[0, np.flatnonzero(idx[1:] != idx[:-1]) + 1]
    ends = np.r_[starts[1:], len(idx)]
    zs = np.empty_like(z)
    for a, b in zip(starts, ends):
        d = np.r_[0.0, np.cumsum(np.hypot(np.diff(x[a:b]), np.diff(y[a:b])))]
        zs[a:b] = smooth_profile(d, z[a:b], t["profile_half_window_m"])

    same = idx[1:] == idx[:-1]
    u, v = node_of_vertex[:-1][same], node_of_vertex[1:][same]
    way = idx[:-1][same]
    length = np.hypot(np.diff(x), np.diff(y))[same]
    dz = np.diff(zs)[same]
    keep = (u != v) & (length > 0)
    u, v, way, length, dz = u[keep], v[keep], way[keep], length[keep], dz[keep]
    grade = np.where(length >= t["min_edge_m"], np.clip(dz / length, -t["grade_cap"], t["grade_cap"]), 0.0)
    grade = np.nan_to_num(grade)
    highway = r["highway"].to_numpy()[way]

    lon_n, lat_n, x_n, y_n, z_n = (np.empty(n_nodes) for _ in range(5))
    lon_n[node_of_vertex], lat_n[node_of_vertex] = lon, lat
    x_n[node_of_vertex], y_n[node_of_vertex], z_n[node_of_vertex] = x, y, z
    pairs = np.unique(np.sort(np.c_[u, v], axis=1), axis=0)
    degree = np.bincount(pairs.ravel(), minlength=n_nodes)
    ag = np.abs(grade)
    cnt = np.bincount(u, minlength=n_nodes) + np.bincount(v, minlength=n_nodes)
    mean_abs = (np.bincount(u, weights=ag, minlength=n_nodes) + np.bincount(v, weights=ag, minlength=n_nodes)) / np.maximum(cnt, 1)
    max_abs = np.zeros(n_nodes)
    np.maximum.at(max_abs, u, ag)       # steepest street touching each node
    np.maximum.at(max_abs, v, ag)

    nodes = pd.DataFrame({
        "node_id": np.arange(n_nodes), "lon": lon_n, "lat": lat_n, "x": x_n, "y": y_n, "elev_m": z_n,
        "hex_id": [h3.latlng_to_cell(la, lo, res) for la, lo in zip(lat_n, lon_n)],
        "degree": degree, "mean_abs_grade": mean_abs, "max_abs_grade": max_abs,
    })
    edges = pd.DataFrame({"u": u, "v": v, "length_m": length, "grade": grade, "highway": highway, "way_idx": way})
    write_df(con, "stg", "road_nodes", nodes)
    write_df(con, "stg", "road_edges", edges)
    log_step(con, "stg", "road segments built", len(u) + int((~keep).sum()), len(u),
             "zero-length or self-loop segments")


# ----------------------------------------------------------------------------- hexagons
def stage_hexes(cfg, con, dem):
    res = cfg["h3"]["resolution"]
    parent_res = max(res - int(cfg["h3"]["parent_drop"]), 0)
    ids = [r[0] for r in con.execute("SELECT DISTINCT hex_id FROM stg.buildings").fetchall()]
    ll = np.array([h3.cell_to_latlng(h) for h in ids]) if ids else np.empty((0, 2))
    df = pd.DataFrame({
        "hex_id": ids,
        "lat": ll[:, 0] if len(ids) else [], "lon": ll[:, 1] if len(ids) else [],
        "area_km2": [h3.cell_area(h, unit="km^2") for h in ids],
        "parent_hex": [h3.cell_to_parent(h, parent_res) for h in ids],
    })
    df["elev_m"] = dem.sample(df["lon"].to_numpy(), df["lat"].to_numpy()) if len(df) else []
    write_df(con, "stg", "hexes", df)


def run(cfg, con):
    geom_m, buf_m, buf_ll = load_boundary(cfg)
    stage_buildings(cfg, con, geom_m)
    stage_places(cfg, con, buf_ll)
    non_res = ",".join("'" + s.replace("'", "''") + "'" for s in cfg["buildings"]["non_residential"]) or "''"
    params = {
        "default_levels": cfg["buildings"]["default_levels"],
        "min_footprint_m2": cfg["buildings"]["min_footprint_m2"],
        "max_footprint_m2": cfg["buildings"]["max_footprint_m2"],
        "non_residential": non_res,
        "min_confidence": cfg["places"]["min_confidence"],
    }
    run_sql(con, "10_stg_*.sql", params)
    log_step(con, "stg", "buildings: footprint size filter", count(con, "stg.buildings_pre"), count(con, "stg.buildings"),
             "footprint outside min/max area in config")
    log_step(con, "stg", "places: confidence and group filter", count(con, "stg.places_pre"), count(con, "stg.places"),
             "not a school, shop or transit place, or Overture confidence below threshold")
    bounds_ll = gpd.GeoSeries([buf_ll], crs=4326).total_bounds
    dem = load_dem(cfg, bounds_ll)
    stage_roads(cfg, con, buf_ll, dem)
    stage_hexes(cfg, con, dem)
    print(f"staging: {count(con, 'stg.buildings')} buildings, {count(con, 'stg.places')} destinations, "
          f"{count(con, 'stg.road_nodes')} street nodes, {count(con, 'stg.hexes')} hexagons")
