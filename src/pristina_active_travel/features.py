"""Step 3: travel-time features. Python does the street-graph shortest paths; SQL builds one row per hexagon."""
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.sparse import csr_matrix, coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from .config import rpath
from .db import count, log_step, run_sql, write_df

MODES = ("walk", "bike")


# ----------------------------------------------------------------------------- speed models
def walk_minutes(length_m, grade, is_steps, cfg):
    """Tobler's hiking function: speed (km/h) = 6 * exp(-3.5 * |grade + 0.05|)."""
    v = 6.0 * np.exp(-3.5 * np.abs(grade + 0.05))
    v = np.where(is_steps, v * cfg["travel"]["walk"]["steps_factor"], v)
    v = np.maximum(v, 0.5)
    return length_m / (v * 1000.0 / 60.0)


def bike_minutes(length_m, grade, cfg):
    """Simple grade model (an assumption, see config.yaml): slower uphill, faster downhill, clipped."""
    c = cfg["travel"]["bike"]
    up = c["flat_kmh"] / (1.0 + c["uphill_k"] * np.clip(grade, 0, None))
    down = c["flat_kmh"] * (1.0 + c["downhill_gain"] * np.clip(-grade, 0, None))
    v = np.clip(np.where(grade >= 0, up, down), c["min_kmh"], c["max_kmh"])
    return length_m / (v * 1000.0 / 60.0)


# ----------------------------------------------------------------------------- graph
def mode_arcs(edges, mode, cfg):
    """Directed arcs (both directions of each street segment) with travel time in minutes."""
    hw = edges["highway"].to_numpy()
    e = edges[~np.isin(hw, cfg["travel"][mode]["exclude"])]
    length, grade = e["length_m"].to_numpy(), e["grade"].to_numpy()
    if mode == "walk":
        steps = e["highway"].to_numpy() == "steps"
        t_fwd, t_bwd = walk_minutes(length, grade, steps, cfg), walk_minutes(length, -grade, steps, cfg)
    else:
        t_fwd, t_bwd = bike_minutes(length, grade, cfg), bike_minutes(length, -grade, cfg)
    arcs = pd.DataFrame({
        "s": np.r_[e["u"].to_numpy(), e["v"].to_numpy()],
        "d": np.r_[e["v"].to_numpy(), e["u"].to_numpy()],
        "w": np.r_[t_fwd, t_bwd],
    })
    return arcs.groupby(["s", "d"], as_index=False)["w"].min()    # parallel segments: keep the fastest


def largest_component(arcs, n):
    g = coo_matrix((np.ones(len(arcs)), (arcs["s"], arcs["d"])), shape=(n, n)).tocsr()
    _, label = connected_components(g, directed=True, connection="weak")
    arc_nodes = np.zeros(n, dtype=bool)
    arc_nodes[arcs["s"].to_numpy()] = True
    arc_nodes[arcs["d"].to_numpy()] = True
    label = np.where(arc_nodes, label, -1)
    big = np.bincount(label[label >= 0]).argmax()
    return label == big


def snap(points_xy, node_xy, mask, max_m):
    """Nearest street node (inside `mask`) for each point; -1 when farther than max_m."""
    idxs = np.flatnonzero(mask)
    tree = cKDTree(node_xy[idxs])
    dist, j = tree.query(points_xy, distance_upper_bound=max_m)
    ok = np.isfinite(dist)
    node = np.full(len(points_xy), -1, dtype=np.int64)
    node[ok] = idxs[j[ok]]
    return node, dist


def time_to_nearest(arcs, n, dest_nodes, dest_leg_min):
    """Minutes from every node to its nearest destination: one Dijkstra on the reversed graph
    from a virtual super-source joined to every destination."""
    sup = n
    rows = np.r_[arcs["d"].to_numpy(), np.full(len(dest_nodes), sup)]
    cols = np.r_[arcs["s"].to_numpy(), dest_nodes]
    w = np.r_[arcs["w"].to_numpy(), dest_leg_min]
    rev = csr_matrix((w, (rows, cols)), shape=(n + 1, n + 1))
    return dijkstra(rev, directed=True, indices=sup)[:n]


# ----------------------------------------------------------------------------- era / census
def census_old_share(cfg):
    e = cfg["era"]
    if e.get("census_old_share") is not None:
        return float(e["census_old_share"])
    p = rpath(cfg, cfg["sources"]["census_csv"])
    if p.exists() and e.get("census_old_periods"):
        df = pd.read_csv(p)
        total = df["dwellings"].sum()
        old = df.loc[df["period"].isin(e["census_old_periods"]), "dwellings"].sum()
        return float(old / total) if total else None
    return None


# ----------------------------------------------------------------------------- main
def compute_access(cfg, con):
    metric = cfg["study_area"]["crs_metric"]
    tr = cfg["travel"]
    nodes = con.execute("SELECT node_id, x, y FROM stg.road_nodes ORDER BY node_id").df()
    edges = con.execute("SELECT u, v, length_m, grade, highway FROM stg.road_edges").df()
    hexes = con.execute("SELECT hex_id, lat, lon FROM stg.hexes ORDER BY hex_id").df()
    places = con.execute("SELECT grp, lon, lat FROM stg.places").df()
    n = len(nodes)
    node_xy = nodes[["x", "y"]].to_numpy()
    tf = Transformer.from_crs(4326, metric, always_xy=True)
    hx, hy = tf.transform(hexes["lon"].to_numpy(), hexes["lat"].to_numpy())
    hex_xy = np.c_[hx, hy]
    if len(places):
        px, py = tf.transform(places["lon"].to_numpy(), places["lat"].to_numpy())
        place_xy = np.c_[px, py]
    leg = tr["access_speed_kmh"] * 1000.0 / 60.0        # metres per minute for the straight-line leg
    out = pd.DataFrame({"hex_id": hexes["hex_id"]})
    for mode in MODES:
        arcs = mode_arcs(edges, mode, cfg)
        mask = largest_component(arcs, n)
        hnode, hdist = snap(hex_xy, node_xy, mask, tr["snap_max_m"])
        out[f"snap_{mode}_m"] = np.where(hnode >= 0, hdist, np.nan)
        for grp in cfg["places"]["groups"]:
            col = f"{mode}_{grp}_min"
            sel = (places["grp"] == grp).to_numpy() if len(places) else np.zeros(0, dtype=bool)
            if sel.sum() == 0:
                out[col] = np.nan
                log_step(con, "feat", f"{mode} {grp} destinations snapped to streets", 0, 0, "no destinations of this kind")
                continue
            pnode, pdist = snap(place_xy[sel], node_xy, mask, tr["snap_max_m"])
            ok = pnode >= 0
            log_step(con, "feat", f"{mode} {grp} destinations snapped to streets", int(sel.sum()), int(ok.sum()),
                     "farther than snap_max_m from a street usable in this mode")
            if not ok.any():
                out[col] = np.nan
                continue
            d = pd.DataFrame({"node": pnode[ok], "m": pdist[ok] / leg + 1e-6}).groupby("node", as_index=False)["m"].min()
            t = time_to_nearest(arcs, n, d["node"].to_numpy(), d["m"].to_numpy())
            total = np.where(hnode >= 0, t[np.clip(hnode, 0, None)] + np.where(np.isfinite(hdist), hdist, 0) / leg, np.nan)
            total[~np.isfinite(total)] = np.nan
            out[col] = total
    write_df(con, "feat", "hex_access", out)


def run(cfg, con):
    compute_access(cfg, con)
    share = census_old_share(cfg)
    cw = float(cfg["era"]["census_weight"])
    if share is None or cw <= 0:
        expr = "b.era_building_part"
        if share is None:
            print("features: census old-stock share not set; era proxy uses building attributes only")
    else:
        expr = f"((1.0 - {cw}) * b.era_building_part + {cw} * {share})"
    run_sql(con, "2?_feat_*.sql", {"min_buildings": cfg["h3"]["min_buildings"], "old_stock_expr": expr})
    log_step(con, "feat", "hexagons scored", count(con, "stg.hexes"), count(con, "feat.hex_features"),
             "fewer than min_buildings buildings")
    print(f"features: {count(con, 'feat.hex_features')} hexagons with features")
