"""Step 3: travel-time features. Python runs the shortest-path search on the street graph with a small
heap-based Dijkstra; geopandas finds the nearest street node; SQL builds one row per hexagon."""
import heapq
import math

import geopandas as gpd
import pandas as pd
from pyproj import Transformer

from .config import rpath
from .db import count, log_step, run_sql, write_df

MODES = ("walk", "bike")


# ----------------------------------------------------------------------------- speed models
def walk_minutes(length_m, grade, is_steps, cfg):
    """Tobler's hiking function: speed (km/h) = 6 * exp(-3.5 * |grade + 0.05|)."""
    factor = cfg["travel"]["walk"]["steps_factor"]
    out = []
    for length, g, steps in zip(length_m, grade, is_steps):
        v = 6.0 * math.exp(-3.5 * abs(g + 0.05))
        if steps:
            v *= factor
        v = max(v, 0.5)
        out.append(length / (v * 1000.0 / 60.0))
    return out


def bike_minutes(length_m, grade, cfg):
    """Simple grade model (an assumption, see config.yaml): slower uphill, faster downhill, clipped."""
    c = cfg["travel"]["bike"]
    out = []
    for length, g in zip(length_m, grade):
        if g >= 0:
            v = c["flat_kmh"] / (1.0 + c["uphill_k"] * g)
        else:
            v = c["flat_kmh"] * (1.0 + c["downhill_gain"] * (-g))
        v = min(max(v, c["min_kmh"]), c["max_kmh"])
        out.append(length / (v * 1000.0 / 60.0))
    return out


# ----------------------------------------------------------------------------- graph
def mode_arcs(edges, mode, cfg):
    """Directed arcs (both directions of each street segment) with travel time in minutes."""
    exclude = set(cfg["travel"][mode]["exclude"])
    e = edges[~edges["highway"].isin(exclude)]
    length, grade = e["length_m"].tolist(), e["grade"].tolist()
    if mode == "walk":
        steps = (e["highway"] == "steps").tolist()
        t_fwd = walk_minutes(length, grade, steps, cfg)
        t_bwd = walk_minutes(length, [-g for g in grade], steps, cfg)
    else:
        t_fwd = bike_minutes(length, grade, cfg)
        t_bwd = bike_minutes(length, [-g for g in grade], cfg)
    u, v = e["u"].tolist(), e["v"].tolist()
    arcs = pd.DataFrame({"s": u + v, "d": v + u, "w": t_fwd + t_bwd})
    return arcs.groupby(["s", "d"], as_index=False)["w"].min()    # parallel segments: keep the fastest


def largest_component(arcs, n):
    """Nodes of the largest connected street component; the rest are ignored when snapping."""
    adj = [[] for _ in range(n)]
    for s, d in zip(arcs["s"], arcs["d"]):
        adj[s].append(d)
        adj[d].append(s)
    comp = [-1] * n
    sizes = []
    for start in range(n):
        if comp[start] != -1 or not adj[start]:
            continue
        cid = len(sizes)
        comp[start], stack, size = cid, [start], 0
        while stack:
            u = stack.pop()
            size += 1
            for v in adj[u]:
                if comp[v] == -1:
                    comp[v] = cid
                    stack.append(v)
        sizes.append(size)
    if not sizes:
        return [False] * n
    big = sizes.index(max(sizes))
    return [c == big for c in comp]


def snap(points_xy, node_xy, mask, max_m, crs):
    """Nearest street node (inside `mask`) for each point; node -1 and distance inf when none is within max_m."""
    idxs = [i for i, keep in enumerate(mask) if keep]
    if not idxs or not len(points_xy):
        return [-1] * len(points_xy), [math.inf] * len(points_xy)
    points = gpd.GeoDataFrame(geometry=gpd.points_from_xy([p[0] for p in points_xy], [p[1] for p in points_xy]),
                              crs=crs)
    street = gpd.GeoDataFrame({"node": idxs},
                              geometry=gpd.points_from_xy([node_xy[i][0] for i in idxs],
                                                          [node_xy[i][1] for i in idxs]),
                              crs=crs)
    hit = gpd.sjoin_nearest(points, street, how="left", max_distance=max_m, distance_col="dist")
    hit = hit[~hit.index.duplicated(keep="first")].sort_index()      # one nearest node per point, in input order
    return hit["node"].fillna(-1).astype(int).tolist(), hit["dist"].fillna(math.inf).tolist()


def time_to_nearest(arcs, n, dest_nodes, dest_leg_min):
    """Minutes from every node to its nearest destination: one Dijkstra on the reversed graph
    from a virtual super-source joined to every destination."""
    adj = [[] for _ in range(n)]
    for s, d, w in zip(arcs["s"], arcs["d"], arcs["w"]):
        adj[d].append((s, w))          # reversed arc: a path to the destination is walked backwards
    dist = [math.inf] * n
    heap = []
    for node, leg in zip(dest_nodes, dest_leg_min):
        if 0 <= node < n and leg < dist[node]:
            dist[node] = leg
            heapq.heappush(heap, (leg, node))
    while heap:
        d0, u = heapq.heappop(heap)
        if d0 > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d0 + w
            if nd < dist[v]:
                dist[v] = nd
                heapq.heappush(heap, (nd, v))
    return dist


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
    node_xy = list(zip(nodes["x"].tolist(), nodes["y"].tolist()))
    tf = Transformer.from_crs(4326, metric, always_xy=True)
    hx, hy = tf.transform(hexes["lon"].tolist(), hexes["lat"].tolist())
    hex_xy = list(zip(list(hx), list(hy)))
    if len(places):
        px, py = tf.transform(places["lon"].tolist(), places["lat"].tolist())
        places = places.assign(x=list(px), y=list(py))
    leg = tr["access_speed_kmh"] * 1000.0 / 60.0        # metres per minute for the straight-line leg
    nan = float("nan")
    out = pd.DataFrame({"hex_id": hexes["hex_id"]})
    for mode in MODES:
        arcs = mode_arcs(edges, mode, cfg)
        mask = largest_component(arcs, n)
        hnode, hdist = snap(hex_xy, node_xy, mask, tr["snap_max_m"], metric)
        out[f"snap_{mode}_m"] = [d if node >= 0 else nan for node, d in zip(hnode, hdist)]
        for grp in cfg["places"]["groups"]:
            col = f"{mode}_{grp}_min"
            sel = places[places["grp"] == grp] if len(places) else places
            if not len(sel):
                out[col] = [nan] * len(hexes)
                log_step(con, "feat", f"{mode} {grp} destinations snapped to streets", 0, 0, "no destinations of this kind")
                continue
            pnode, pdist = snap(list(zip(sel["x"].tolist(), sel["y"].tolist())), node_xy, mask, tr["snap_max_m"], metric)
            ok = [i for i, node in enumerate(pnode) if node >= 0]
            log_step(con, "feat", f"{mode} {grp} destinations snapped to streets", len(pnode), len(ok),
                     "farther than snap_max_m from a street usable in this mode")
            if not ok:
                out[col] = [nan] * len(hexes)
                continue
            d = pd.DataFrame({"node": [pnode[i] for i in ok], "m": [pdist[i] / leg + 1e-6 for i in ok]})
            d = d.groupby("node", as_index=False)["m"].min()
            t = time_to_nearest(arcs, n, d["node"].tolist(), d["m"].tolist())
            total = []
            for node, dist in zip(hnode, hdist):
                if node < 0:
                    total.append(nan)
                    continue
                minutes = t[node] + (dist if math.isfinite(dist) else 0.0) / leg
                total.append(minutes if math.isfinite(minutes) else nan)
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
