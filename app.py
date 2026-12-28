"""Streamlit dashboard for the Pristina walking and cycling investment pipeline.

    uv run streamlit run app.py

The dashboard only reads the results schema (`res`) and the `app` tables through short read-only
connections; it computes nothing and never holds a write lock on the database.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import altair as alt  # noqa: E402
import duckdb  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from pristina_active_travel import maps  # noqa: E402
from pristina_active_travel.config import load_config, rpath  # noqa: E402

st.set_page_config(page_title="Pristina walking and cycling investment", layout="wide")

cfg = load_config()
DB_PATH = Path(os.getenv("PRISTINA_DB") or rpath(cfg, cfg["paths"]["database"]))
TYPE_LABELS = maps.TYPE_LABELS


def hex_color(rgb):
    return "#" + "".join(f"{c:02x}" for c in rgb)


TYPE_HEX = {k: hex_color(v) for k, v in maps.TYPE_COLORS.items()}

CSS = """
<style>
.block-container { padding-top: 1.3rem; padding-bottom: 3rem; max-width: 1320px; }
[data-testid="stSidebar"] { background: #f8fafc; border-right: 1px solid #e2e8f0; }
[data-testid="stSidebar"] .block-container { padding-top: 1rem; }
.hero { padding: 22px 26px; border-radius: 18px; margin-bottom: 16px;
        background: linear-gradient(120deg, #0f766e 0%, #0b3b39 100%); color: #f0fdfa; }
.hero h1 { color: #ffffff; font-size: 1.65rem; font-weight: 700; margin: 0 0 6px 0; }
.hero p { margin: 0; color: #99f6e4; font-size: 0.95rem; }
div[data-testid="stMetric"] { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 14px;
                              padding: 14px 18px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
div[data-testid="stMetricLabel"] p { font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.04em;
                                     color: #64748b; }
div[data-testid="stMetricValue"] { font-size: 1.6rem; color: #0f172a; }
h2 { font-size: 1.2rem; color: #0f172a; }
.stTabs [data-baseweb="tab-list"] { gap: 4px; border-bottom: 1px solid #e2e8f0; }
.stTabs [data-baseweb="tab"] { height: 38px; padding: 0 14px; font-size: 0.9rem; }
.legend { display: flex; gap: 18px; flex-wrap: wrap; margin: 2px 0 10px 0; font-size: 0.82rem; color: #475569; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; }
.note { font-size: 0.82rem; color: #64748b; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

HERO = """
<div class="hero">
  <h1>Where should Pristina fix its streets first?</h1>
  <p>Terrain-priced walking and cycling access, scored per hexagon from open data
     (OSM, Overture Maps, Copernicus DEM, Census 2024).</p>
</div>
"""


# ----------------------------------------------------------------------------- data access
@st.cache_data(ttl=120, show_spinner=False)
def q(sql, params=()):
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return con.execute(sql, list(params)).df()
    finally:
        con.close()


@st.cache_data(ttl=120, show_spinner=False)
def has_table(name):
    schema, table = name.split(".")
    try:
        con = duckdb.connect(str(DB_PATH), read_only=True)
    except duckdb.Error:
        return False
    try:
        n = con.execute("SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema = ? AND table_name = ?", [schema, table]).fetchone()[0]
    finally:
        con.close()
    return n > 0


st.markdown(HERO, unsafe_allow_html=True)

if not DB_PATH.exists():
    st.error("No results database yet. Build it once with `uv run python run_pipeline.py all`, then reload.")
    st.stop()
try:
    totals = q("""
        SELECT count(*) AS hexagons,
               round(avg(walk_score), 1) AS mean_walk,
               count(*) FILTER (WHERE investment_type <> 'no_action') AS need_action,
               sum(building_count) AS buildings
        FROM res.hex_scores
    """).iloc[0]
except duckdb.Error as e:
    st.error(f"Results tables are missing ({str(e).splitlines()[0]}). Run `uv run python run_pipeline.py all`.")
    st.stop()

# ----------------------------------------------------------------------------- sidebar filters
with st.sidebar:
    st.markdown("#### Filters")
    types = q("SELECT DISTINCT investment_type FROM res.hex_scores ORDER BY 1")["investment_type"].tolist()
    picked_types = st.multiselect("Investment type", types, format_func=lambda t: TYPE_LABELS.get(t, t))
    min_walk = st.slider("Minimum walk score", 0, 100, 0, 5)
    max_school = st.slider("Maximum minutes to a school", 0, 60, 60, 1)

    where, params = ["1 = 1"], []
    if picked_types:
        where.append("investment_type IN (" + ", ".join("?" * len(picked_types)) + ")")
        params += picked_types
    where.append("walk_score >= ?")
    params.append(min_walk)
    where.append("COALESCE(primary_school_min, 999) <= ?")
    params.append(max_school)

    st.divider()
    st.markdown("#### Snapshot")
    st.markdown(f"<p class='note'>{int(totals['hexagons']):,} hexagons scored · "
                f"{int(totals['buildings']):,} buildings<br>"
                f"H3 resolution {cfg['h3']['resolution']} · walking + cycling<br>"
                f"Rebuild with <code>run_pipeline.py all</code></p>", unsafe_allow_html=True)

hexes = q(f"SELECT {maps.MAP_COLUMNS}, priority_rank FROM res.hex_scores "
          f"WHERE {' AND '.join(where)} ORDER BY priority_rank NULLS LAST, walk_score", tuple(params))

# ----------------------------------------------------------------------------- headline numbers
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Hexagons scored", f"{int(totals['hexagons']):,}")
k2.metric("Mean walk score", f"{totals['mean_walk']:.1f} / 100")
k3.metric("Need action", f"{100.0 * totals['need_action'] / max(totals['hexagons'], 1):.0f}%")
k4.metric("Buildings analysed", f"{int(totals['buildings']):,}")
k5.metric("Matching filters", f"{len(hexes):,}")

tabs = st.tabs(["Overview", "Priorities", "Maps", "Analytics", "Model", "Data quality", "Method"])

# ----------------------------------------------------------------------------- overview
with tabs[0]:
    left, right = st.columns([3, 2])
    with left:
        st.subheader("What the city needs, by investment type")
        summ = q("SELECT investment_type, hexagons FROM res.type_summary")
        summ["label"] = summ["investment_type"].map(lambda t: TYPE_LABELS.get(t, t))
        chart = (
            alt.Chart(summ)
            .mark_bar(cornerRadiusEnd=4)
            .encode(
                x=alt.X("hexagons:Q", title="Hexagons"),
                y=alt.Y("label:N", title=None, sort="-x"),
                color=alt.Color("investment_type:N", legend=None,
                                scale=alt.Scale(domain=list(TYPE_LABELS), range=[TYPE_HEX[k] for k in TYPE_LABELS])),
                tooltip=[alt.Tooltip("label:N", title="Type"), alt.Tooltip("hexagons:Q", title="Hexagons")],
            )
            .properties(height=230)
        )
        st.altair_chart(chart, use_container_width=True)
    with right:
        st.subheader("Top 5 priorities")
        top5 = q("SELECT priority_rank, investment_type, round(walk_score, 1) AS walk_score, "
                 "building_count FROM res.ranking ORDER BY priority_rank LIMIT 5")
        top5["investment_type"] = top5["investment_type"].map(lambda t: TYPE_LABELS.get(t, t))
        st.dataframe(top5, hide_index=True, width="stretch", height=235)
    st.markdown("<p class='note'>A score of 100 means a school, a shop and a bus stop are each within "
                "5 minutes of walking from the hexagon centre; 0 means 20 minutes or more. Scores price "
                "terrain (uphill costs more), so a flat block and a hillside block with the same street "
                "layout do not score the same.</p>", unsafe_allow_html=True)

# ----------------------------------------------------------------------------- priorities
with tabs[1]:
    st.subheader(f"Ranked blocks · top {cfg['scoring']['top_n']}")
    ranked = q("SELECT * FROM res.ranking ORDER BY priority_rank")
    st.dataframe(
        ranked,
        hide_index=True,
        width="stretch",
        height=430,
        column_config={
            "priority_rank": st.column_config.NumberColumn("#"),
            "lat": st.column_config.NumberColumn("lat", format="%.5f"),
            "lon": st.column_config.NumberColumn("lon", format="%.5f"),
            "investment_type": st.column_config.TextColumn("type"),
            "walk_score": st.column_config.ProgressColumn("walk score", min_value=0, max_value=100, format="%.1f"),
            "bike_score": st.column_config.ProgressColumn("bike score", min_value=0, max_value=100, format="%.1f"),
            "school_min": st.column_config.NumberColumn("school (min)", format="%.1f"),
            "p90_grade_pct": st.column_config.NumberColumn("grade p90 %", format="%.1f"),
            "priority_score": st.column_config.NumberColumn("priority", format="%.4f"),
        },
    )
    st.download_button("Download the ranking (CSV)", ranked.to_csv(index=False), "top_blocks.csv", "text/csv")
    st.download_button("Download the filtered hexagons (CSV)", hexes.to_csv(index=False),
                       "pristina_hexagons.csv", "text/csv")

    st.divider()
    st.subheader("Inspect one hexagon")
    if len(hexes):
        labels = {row.hex_id: f"{row.hex_id} · score {row.walk_score:.0f} · "
                              f"{TYPE_LABELS.get(row.investment_type, row.investment_type)}"
                  for row in hexes.itertuples()}
        choice = st.selectbox("Hexagon", hexes["hex_id"].tolist(), format_func=lambda h: labels[h])
        row = hexes[hexes["hex_id"] == choice].iloc[0]
        c = st.columns(5)
        c[0].metric("Walk score", f"{row['walk_score']:.0f} / 100")
        c[1].metric("Bike score", f"{row['bike_score']:.0f} / 100")
        c[2].metric("Minutes to school",
                    "—" if pd.isna(row["primary_school_min"]) else f"{row['primary_school_min']:.1f}")
        c[3].metric("Steepness p90", f"{100 * row['p90_grade']:.1f} %")
        c[4].metric("Buildings", f"{int(row['building_count'])}")
    else:
        st.info("No hexagons match the current filters.")

    st.divider()
    st.subheader("Planned interventions")
    if has_table("app.interventions"):
        iv = q("SELECT intervention_id, hex_id, title, intervention_type, status, estimated_cost_eur, "
               "created_at FROM app.interventions ORDER BY intervention_id DESC")
        if len(iv):
            st.dataframe(iv, hide_index=True, width="stretch")
        else:
            st.info("No interventions recorded yet.")
        st.markdown("<p class='note'>Interventions are created, updated and deleted through the REST API "
                    "(<code>POST /api/v1/interventions</code>, header <code>X-API-Key</code>). "
                    "Start it with <code>uv run uvicorn api:app --port 8000</code> and open <code>/docs</code>.</p>",
                    unsafe_allow_html=True)
    else:
        st.info("The interventions table appears after the scoring step has created the app schema.")

# ----------------------------------------------------------------------------- maps
with tabs[2]:
    kind = st.radio("Map", list(maps.MAPS), format_func=lambda k: maps.MAPS[k], horizontal=True)
    if kind == "typology":
        legend = " ".join(f"<span><span class='dot' style='background:{TYPE_HEX[k]}'></span>{v}</span>"
                          for k, v in TYPE_LABELS.items())
    elif kind in ("walkability", "school_access", "terrain"):
        legend = ("<span><span class='dot' style='background:#1a9850'></span>best</span>"
                  "<span><span class='dot' style='background:#fee08b'></span>middle</span>"
                  "<span><span class='dot' style='background:#d73027'></span>worst</span>")
    else:
        legend = ""
    if legend:
        st.markdown(f"<div class='legend'>{legend}</div>", unsafe_allow_html=True)
    if len(hexes):
        st.pydeck_chart(maps.make_deck(hexes, kind), use_container_width=True)
    else:
        st.info("No hexagons match the current filters.")
    st.markdown("<p class='note'>The elevation model is a surface model: tree cover and roofs raise the "
                "value, so steepness is smoothed along streets and reported as a range, not as exact truth.</p>",
                unsafe_allow_html=True)

# ----------------------------------------------------------------------------- analytics
with tabs[3]:
    st.subheader("Distribution of walk scores")
    dist = q("SELECT floor(walk_score / 5) * 5 AS bucket, count(*) AS hexagons FROM res.hex_scores "
             "GROUP BY 1 ORDER BY 1")
    st.altair_chart(
        alt.Chart(dist).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
        .encode(x=alt.X("bucket:Q", title="Walk score (5-point bins)"), y=alt.Y("hexagons:Q", title="Hexagons"))
        .properties(height=220),
        use_container_width=True,
    )

    left, right = st.columns(2)
    with left:
        st.subheader("School access against walk score")
        curve = q("SELECT floor(COALESCE(primary_school_min, 60) / 3) * 3 AS minutes, "
                  "round(avg(walk_score), 1) AS walk_score, count(*) AS hexagons FROM res.hex_scores "
                  "GROUP BY 1 ORDER BY 1")
        st.altair_chart(
            alt.Chart(curve).mark_line(point=True, color="#0f766e")
            .encode(x=alt.X("minutes:Q", title="Minutes to nearest school"),
                    y=alt.Y("walk_score:Q", title="Mean walk score"),
                    tooltip=["minutes", "walk_score", "hexagons"])
            .properties(height=240),
            use_container_width=True,
        )
    with right:
        st.subheader("Where steepness bites")
        steep = q("SELECT floor(p90_grade * 100 / 2) * 2 AS grade_pct, count(*) AS hexagons, "
                  "round(avg(walk_score), 1) AS walk_score FROM res.hex_scores GROUP BY 1 "
                  "HAVING floor(p90_grade * 100 / 2) * 2 <= 30 ORDER BY 1")
        st.altair_chart(
            alt.Chart(steep).mark_bar(color="#b45309")
            .encode(x=alt.X("grade_pct:Q", title="Steepness p90 (% grade)"),
                    y=alt.Y("hexagons:Q", title="Hexagons"),
                    tooltip=["grade_pct", "hexagons", "walk_score"])
            .properties(height=240),
            use_container_width=True,
        )
    st.markdown("<p class='note'>A low score means hard to reach on foot or by bike given terrain and "
                "layout. It does not mean dangerous or unpopular: traffic, safety, pavement quality and "
                "what residents want are not measured here.</p>", unsafe_allow_html=True)

# ----------------------------------------------------------------------------- model
with tabs[4]:
    if has_table("res.model_scores"):
        st.subheader("Random versus spatial cross-validation (R²)")
        ms = q("SELECT model, cv, round(r2_mean, 3) AS r2_mean, round(r2_std, 3) AS r2_std, n_splits "
               "FROM res.model_scores ORDER BY model, cv")
        left, right = st.columns([2, 3])
        with left:
            st.dataframe(ms, hide_index=True, width="stretch")
        with right:
            st.altair_chart(
                alt.Chart(ms).mark_bar().encode(
                    x=alt.X("model:N", title=None),
                    xOffset="cv:N",
                    y=alt.Y("r2_mean:Q", title="R² (mean over folds)", scale=alt.Scale(domain=[0, 1])),
                    color=alt.Color("cv:N", scale=alt.Scale(domain=["random", "spatial"],
                                                            range=["#94a3b8", "#0f766e"])),
                ).properties(height=230),
                use_container_width=True,
            )
        st.caption("A large gap between random and spatial scores means neighbouring blocks leak "
                   "information in random splits: the model looks better than it is.")
        if has_table("res.residuals"):
            st.subheader("Blocks worse than their street structure explains")
            res = q("SELECT r.hex_id, round(r.residual, 1) AS residual, round(s.walk_score, 1) AS walk_score, "
                    "s.investment_type FROM res.residuals r JOIN res.hex_scores s USING (hex_id) "
                    "WHERE r.worse_than_expected ORDER BY r.residual LIMIT 25")
            st.dataframe(res, hide_index=True, width="stretch")
    else:
        st.info("The model step has not been run. Run `uv run python run_pipeline.py modeling`.")

# ----------------------------------------------------------------------------- data quality
with tabs[5]:
    st.subheader("Step run times")
    if has_table("ref.step_timings"):
        times = q("SELECT step, seconds FROM ref.step_timings ORDER BY seconds DESC")
        st.altair_chart(
            alt.Chart(times).mark_bar(color="#334155")
            .encode(x=alt.X("seconds:Q", title="Seconds"), y=alt.Y("step:N", title=None, sort="-x"))
            .properties(height=210),
            use_container_width=True,
        )
    else:
        st.info("No timings recorded yet (they are written when the pipeline runs).")

    st.subheader("Raw to results: every dropped row explained")
    st.dataframe(q("SELECT * FROM ref.reconciliation"), hide_index=True, width="stretch")

    st.subheader("Sources")
    st.dataframe(q("SELECT name, path, bytes, modified_utc, sha256 FROM ref.manifest"),
                 hide_index=True, width="stretch")

    report = rpath(cfg, cfg["paths"]["build"]) / "reports" / "data_quality.md"
    if report.exists():
        with st.expander("Data quality report (build/reports/data_quality.md)"):
            st.markdown(report.read_text(encoding="utf-8"))

# ----------------------------------------------------------------------------- method
with tabs[6]:
    st.subheader("How the number is made")
    st.markdown("""
1. **Extract** — raw downloads stay untouched; OSM roads and buildings become Parquet tables.
2. **Staging** — clip to the Municipality of Prishtina, project to UTM 34N (metres), assign every
   building, street node and destination an H3 cell, sample the elevation raster along streets and
   give every street segment a grade.
3. **Features** — turn grade into effort (Tobler's hiking function for walking, a documented grade
   model for cycling), run a shortest-path search from every hexagon centre to the nearest school,
   shop and bus stop, and keep one row per hexagon.
4. **Results** — access scores, a four-way investment typology, and a priority ranking weighted by
   building floor area so an empty hillside cannot outrank a dense neighbourhood.
""")
    st.subheader("Warehouse layers")
    layers = q("""
        SELECT table_schema AS layer, table_name AS table
        FROM information_schema.tables WHERE table_schema IN ('stg', 'feat', 'res', 'ref', 'app')
        ORDER BY table_schema, table_name
    """)
    st.dataframe(layers, hide_index=True, width="stretch")

    st.subheader("Assumptions you can change in config.yaml")
    st.markdown("""
- H3 resolution 9 (~175 m edges), minimum 5 buildings per scored hexagon.
- Destination weights: school 0.4, shop 0.3, transit 0.3; full score at 5 minutes, zero at 20.
- The cycling speed model, the typology thresholds, the DEM smoothing and the era proxy are
  modelling choices, not measurements: Kosovo OSM carries no building age, so the era proxy mixes
  census shares with building type, levels and footprint size.
- Machine learning is a secondary analysis: there is no independent target column for the four
  investment types, so the typology stays rule-based.
""")
