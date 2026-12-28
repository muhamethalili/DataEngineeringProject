"""Four maps (walkability, typology, school access, terrain) as pydeck H3 layers.
Used by the pipeline (HTML files in build/maps) and by the Streamlit app. Reads results only."""
import numpy as np
import pandas as pd
import pydeck as pdk

from .config import rpath

TYPE_COLORS = {
    "no_action": [150, 150, 150],
    "retrofit_active_travel": [230, 120, 30],
    "school_route_upgrade": [60, 110, 220],
    "infill_connect": [150, 60, 180],
}
TYPE_LABELS = {
    "no_action": "No action",
    "retrofit_active_travel": "Retrofit for active travel",
    "school_route_upgrade": "School-route upgrade",
    "infill_connect": "Infill and connect",
}
GRAY = [200, 200, 200]
STOPS = np.array([[215, 48, 39], [254, 224, 139], [26, 152, 80]], dtype=float)   # red, yellow, green

MAPS = {
    "walkability": "Walkability score (0 = poor, 100 = good)",
    "typology": "Investment type",
    "school_access": "Travel time to nearest school (minutes)",
    "terrain": "Street steepness (90th percentile grade)",
}


def ramp(t):
    """t in [0, 1] -> RGB, 0 = red, 1 = green. NaN -> gray."""
    t = np.asarray(t, dtype=float)
    out = []
    for v in t:
        if not np.isfinite(v):
            out.append(GRAY)
            continue
        v = min(max(v, 0.0), 1.0) * 2
        i = min(int(v), 1)
        c = STOPS[i] + (v - i) * (STOPS[i + 1] - STOPS[i])
        out.append([int(c[0]), int(c[1]), int(c[2])])
    return out


def colored(df, kind):
    df = df.copy()
    if kind == "walkability":
        df["value"] = df["walk_score"]
        df["color"] = ramp(df["walk_score"] / 100.0)
    elif kind == "typology":
        df["value"] = df["investment_type"].map(TYPE_LABELS)
        df["color"] = df["investment_type"].map(lambda t: TYPE_COLORS.get(t, GRAY))
    elif kind == "school_access":
        df["value"] = df["primary_school_min"].round(1)
        df["color"] = ramp(1 - df["primary_school_min"] / 30.0)        # 0 min green, 30+ min red
    elif kind == "terrain":
        df["value"] = (df["p90_grade"] * 100).round(1)
        df["color"] = ramp(1 - df["p90_grade"] / 0.12)                 # flat green, 12%+ red
    else:
        raise ValueError(kind)
    return df


def make_deck(df, kind):
    d = colored(df, kind)
    layer = pdk.Layer(
        "H3HexagonLayer", d[["hex_id", "color", "value", "building_count", "walk_score", "bike_score"]],
        get_hexagon="hex_id", get_fill_color="color", pickable=True, opacity=0.75,
        extruded=False, stroked=False,
    )
    view = pdk.ViewState(latitude=float(d["lat"].mean()), longitude=float(d["lon"].mean()), zoom=11.5)
    tip = {"text": f"{MAPS[kind]}: {{value}}\nBuildings: {{building_count}}\nWalk score: {{walk_score}}\nBike score: {{bike_score}}"}
    return pdk.Deck(layers=[layer], initial_view_state=view, tooltip=tip, map_style="light")


MAP_COLUMNS = "hex_id, lat, lon, walk_score, bike_score, investment_type, primary_school_min, p90_grade, building_count"


def build_maps(cfg, con):
    df = con.execute(f"SELECT {MAP_COLUMNS} FROM res.hex_scores").df()
    out = rpath(cfg, cfg["paths"]["build"]) / "maps"
    out.mkdir(parents=True, exist_ok=True)
    for kind in MAPS:
        make_deck(df, kind).to_html(str(out / f"{kind}.html"), open_browser=False, notebook_display=False)
    print(f"maps: wrote {len(MAPS)} maps to {out}")
