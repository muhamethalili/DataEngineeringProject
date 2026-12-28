"""Step 2: clean the raw data, give everything an H3 cell, attach elevation, build the street graph.

Geopandas and shapely hold the geometry, pandas holds the elevation window, and the street graph is
built with ordinary Python (a dictionary of nodes and a list of edges), so every calculation stays
easy to read. The numbered sql/10_stg_*.sql files do the set-based cleaning inside DuckDB.
"""
import bisect
import itertools
import math

import h3
import geopandas as gpd
import pandas as pd
import rasterio
import shapely
from pyproj import Transformer
from rasterio.windows import Window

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
    """A smoothed window of the elevation raster, sampled by bilinear interpolation."""

    def __init__(self, grid, transform):
        self.grid, self.transform = grid, transform          # grid: DataFrame, rows x columns of cells

    def sample(self, lon, lat):
        """Elevation at each (lon, lat) point, interpolated between its four nearest cells."""
        t = self.transform
        h, w = self.grid.shape
        cells = self.grid.stack().to_dict()                  # (row, column) -> elevation
        out = []
        for x, y in zip(lon, lat):
            col = (x - t.c) / t.a - 0.5
            row = (y - t.f) / t.e - 0.5
            c, r = math.floor(col), math.floor(row)
            fc, fr = col - c, row - r
            c0, c1 = min(max(c, 0), w - 1), min(max(c + 1, 0), w - 1)
            r0, r1 = min(max(r, 0), h - 1), min(max(r + 1, 0), h - 1)
            north = (1 - fc) * cells[(r0, c0)] + fc * cells[(r0, c1)]
            south = (1 - fc) * cells[(r1, c0)] + fc * cells[(r1, c1)]
            out.append((1 - fr) * north + fr * south)
        return out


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
        arr = ds.read(1, window=win).astype("float64").tolist()
        transform = ds.window_transform(win)
        nodata = ds.nodata
    grid = pd.DataFrame(arr)
    if nodata is not None:
        grid = grid.mask(grid == nodata)
    valid = grid.notna().astype(float)
    filled = grid.fillna(0.0)
    # mean over a size x size window, ignoring gaps: window sum of values / window count of valid cells.
    # The two passes (rows, then columns) are separable, so this is O(n) in the cells instead of O(n*size^2).
    def window_sum(frame):
        return frame.rolling(size, center=True, min_periods=1).sum().T \
                    .rolling(size, center=True, min_periods=1).sum().T

    den = window_sum(valid)
    smooth = window_sum(filled) / den.where(den > 0)
    # remaining gaps take the window mean so interpolation never returns NaN
    mean = smooth.stack().mean()
    smooth = smooth.fillna(0.0 if pd.isna(mean) else float(mean))
    return Dem(smooth, transform)


def smooth_profile(d, z, half_window):
    """Mean of z over +/- half_window metres along a street (d = cumulative distance)."""
    cum = [0.0] + list(itertools.accumulate(z))
    out = []
    for di in d:
        lo = bisect.bisect_left(d, di - half_window)
        hi = bisect.bisect_right(d, di + half_window)
        out.append((cum[hi] - cum[lo]) / (hi - lo))
    return out


# ----------------------------------------------------------------------------- buildings
def era_building_score(cfg, footprint, btype, levels):
    """PROXY in [0, 1]: how likely a building belongs to older housing stock (assumption, not data)."""
    e = cfg["era"]
    small, large = e["small_footprint_m2"], e["large_footprint_m2"]
    size = ((large - footprint) / (large - small)).clip(0, 1)
    typ = btype.map(e["type_scores"]).fillna(e["default_type_score"]).astype(float)
    lv = pd.Series(0.2, index=levels.index)
    lv[levels >= 3] = 0.5
    lv[levels >= 5] = 1.0
    lv[levels.isna()] = 0.35
    w = e["weights"]
    return (w["size"] * size + w["type"] * typ + w["levels"] * lv) / (w["size"] + w["type"] + w["levels"])


def stage_buildings(cfg, con, geom_m):
    metric, res = cfg["study_area"]["crs_metric"], cfg["h3"]["resolution"]
    b = read_geoparquet(rpath(cfg, cfg["sources"]["buildings"]))
    n_raw = len(b)
    b = b[b.geometry.notna() & ~b.geometry.is_empty].reset_index(drop=True)
    n_geom = len(b)
    bm = b.to_crs(metric)
    cent = bm.geometry.centroid
    keep = cent.within(geom_m).tolist()
    bm, cent, b = bm[keep].reset_index(drop=True), cent[keep].reset_index(drop=True), b[keep].reset_index(drop=True)
    cll = gpd.GeoSeries(cent.values, crs=metric).to_crs(4326)
    lon, lat = cll.x.tolist(), cll.y.tolist()
    levels = pd.to_numeric(b["levels"], errors="coerce")
    levels = levels.where((levels >= 1) & (levels <= cfg["buildings"]["max_levels"])).round()
    btype = b["building"].astype(str).str.lower()
    footprint = pd.Series(bm.geometry.area, index=b.index)
    pre = pd.DataFrame({
        "building_id": b["osm_id"].astype(str),
        "hex_id": [h3.latlng_to_cell(la, lo, res) for la, lo in zip(lat, lon)],
        "lat": lat, "lon": lon,
        "footprint_m2": footprint,
        "levels_raw": levels,
        "btype": btype,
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
        "place_id": pl["id"].astype(str), "source": "overture", "grp": grp,
        "confidence": pl["confidence"].astype(float) if "confidence" in pl else float("nan"),
        "lon": pl.geometry.x, "lat": pl.geometry.y,
        "taxonomy_primary": primary,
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
            "place_id": "osm:" + poi["osm_id"].astype(str), "source": "osm",
            "grp": poi["kind"], "confidence": float("nan"),
            "lon": poi.geometry.x, "lat": poi.geometry.y,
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
    both = set(tr["walk"]["exclude"]) & set(tr["bike"]["exclude"])
    r = r[~r["highway"].isin(both)]
    r = r.explode(index_parts=False).reset_index(drop=True)
    r = r[r.geometry.geom_type == "LineString"].reset_index(drop=True)
    log_step(con, "stg", "road ways near municipality", n_raw, len(r),
             "outside the buffered boundary, or for neither walking nor cycling (motorways)")

    # every vertex of every street, projected to metres and looked up in the elevation raster
    coords, way_of_vertex = shapely.get_coordinates(r.geometry.values, return_index=True)
    way_of_vertex = way_of_vertex.tolist()
    lon, lat = coords[:, 0].tolist(), coords[:, 1].tolist()
    tf = Transformer.from_crs(4326, metric, always_xy=True)
    x, y = tf.transform(lon, lat)
    x, y = list(x), list(y)
    z = dem.sample(lon, lat)
    highway_of_way = r["highway"].tolist()

    # where each street's vertices start and end in those flat lists
    starts = [i for i in range(len(way_of_vertex)) if i == 0 or way_of_vertex[i] != way_of_vertex[i - 1]]
    ends = starts[1:] + [len(way_of_vertex)]

    node_index, node_rows, edges = {}, [], []

    def node_of(key, vx, vy, vz):
        if key not in node_index:
            node_index[key] = len(node_rows)
            node_rows.append((key[0], key[1], vx, vy, vz))
        return node_index[key]

    candidates = 0
    for a, b in zip(starts, ends):
        n = b - a
        if n < 2:
            continue
        # smoothing elevation along the street over +/- profile_half_window_m keeps tiny edges from
        # creating fake slopes
        d = [0.0]
        for i in range(a + 1, b):
            d.append(d[-1] + math.hypot(x[i] - x[i - 1], y[i] - y[i - 1]))
        zs = smooth_profile(d, z[a:b], t["profile_half_window_m"])
        keys = [(round(lon[i], 6), round(lat[i], 6)) for i in range(a, b)]
        way = way_of_vertex[a]
        for i in range(n - 1):
            candidates += 1
            u = node_of(keys[i], x[a + i], y[a + i], z[a + i])
            v = node_of(keys[i + 1], x[a + i + 1], y[a + i + 1], z[a + i + 1])
            length = d[i + 1] - d[i]
            if u == v or length <= 0:
                continue
            dz = zs[i + 1] - zs[i]
            if length >= t["min_edge_m"] and not math.isnan(dz):
                grade = max(-t["grade_cap"], min(t["grade_cap"], dz / length))
            else:
                grade = 0.0
            edges.append((u, v, length, grade, highway_of_way[way]))

    n_nodes = len(node_rows)
    degree, grade_sum, grade_count, grade_max = [0] * n_nodes, [0.0] * n_nodes, [0] * n_nodes, [0.0] * n_nodes
    for u, v in {(min(u, v), max(u, v)) for u, v, *_ in edges}:
        degree[u] += 1
        degree[v] += 1
    for u, v, _, grade, _ in edges:
        for node in (u, v):
            grade_sum[node] += abs(grade)
            grade_count[node] += 1
            grade_max[node] = max(grade_max[node], abs(grade))

    lon_n, lat_n, x_n, y_n, z_n = ([row[i] for row in node_rows] for i in range(5))
    nodes = pd.DataFrame({
        "node_id": range(n_nodes), "lon": lon_n, "lat": lat_n, "x": x_n, "y": y_n, "elev_m": z_n,
        "hex_id": [h3.latlng_to_cell(la, lo, res) for la, lo in zip(lat_n, lon_n)],
        "degree": degree,
        "mean_abs_grade": [grade_sum[i] / max(grade_count[i], 1) for i in range(n_nodes)],
        "max_abs_grade": grade_max,
    })
    edge_df = pd.DataFrame(edges, columns=["u", "v", "length_m", "grade", "highway"])
    write_df(con, "stg", "road_nodes", nodes)
    write_df(con, "stg", "road_edges", edge_df)
    log_step(con, "stg", "road segments built", candidates, len(edge_df), "zero-length or self-loop segments")


# ----------------------------------------------------------------------------- hexagons
def stage_hexes(cfg, con, dem):
    res = cfg["h3"]["resolution"]
    parent_res = max(res - int(cfg["h3"]["parent_drop"]), 0)
    ids = [r[0] for r in con.execute("SELECT DISTINCT hex_id FROM stg.buildings").fetchall()]
    centres = [h3.cell_to_latlng(h) for h in ids]
    df = pd.DataFrame({
        "hex_id": ids,
        "lat": [p[0] for p in centres], "lon": [p[1] for p in centres],
        "area_km2": [h3.cell_area(h, unit="km^2") for h in ids],
        "parent_hex": [h3.cell_to_parent(h, parent_res) for h in ids],
    })
    df["elev_m"] = dem.sample(df["lon"].tolist(), df["lat"].tolist()) if len(df) else []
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
