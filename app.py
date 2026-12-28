"""Streamlit dashboard. Reads the res tables only and computes nothing.

    uv run streamlit run app.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import streamlit as st  # noqa: E402

from pristina_active_travel import maps  # noqa: E402
from pristina_active_travel.config import load_config, rpath  # noqa: E402
from pristina_active_travel.db import connect  # noqa: E402

st.set_page_config(page_title="Pristina walking and cycling investment", layout="wide")
cfg = load_config()
if not rpath(cfg, cfg["paths"]["database"]).exists():
    st.error("No database yet. Run: uv run python run_pipeline.py all")
    st.stop()
con = connect(cfg, read_only=True)


@st.cache_data
def query(sql):
    return con.execute(sql).df()


def table_exists(name):
    schema, table = name.split(".")
    return con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
                       [schema, table]).fetchone()[0] > 0


st.title("Where should Pristina fix its streets first?")
st.caption("Terrain-priced walking and cycling access, scored per hexagon from open data. "
           "Era information is a proxy; see the data-quality tab.")

tabs = st.tabs(["Ranked list", "Walkability", "Investment types", "School access", "Terrain", "Model", "Data quality"])

with tabs[0]:
    top = query("SELECT * FROM res.ranking")
    st.subheader(f"Top {len(top)} blocks to fix first")
    st.dataframe(top, width="stretch", hide_index=True)
    st.download_button("Download CSV", top.to_csv(index=False), "top_blocks.csv", "text/csv")
    st.subheader("What the city needs, by investment type")
    summ = query("SELECT * FROM res.type_summary")
    summ["investment_type"] = summ["investment_type"].map(maps.TYPE_LABELS)
    st.dataframe(summ, width="stretch", hide_index=True)

hexes = query(f"SELECT {maps.MAP_COLUMNS} FROM res.hex_scores")
for tab, kind in zip(tabs[1:5], ["walkability", "typology", "school_access", "terrain"]):
    with tab:
        st.subheader(maps.MAPS[kind])
        st.pydeck_chart(maps.make_deck(hexes, kind))
        if kind == "typology":
            st.write("  \n".join(f"**{v}**: RGB {maps.TYPE_COLORS[k]}" for k, v in maps.TYPE_LABELS.items()))

with tabs[5]:
    if table_exists("res.model_scores"):
        st.subheader("Random versus spatial cross-validation (R squared)")
        ms = query("SELECT model, cv, round(r2_mean, 3) AS r2_mean, round(r2_std, 3) AS r2_std, n_splits FROM res.model_scores")
        st.dataframe(ms, width="stretch", hide_index=True)
        st.caption("A large gap between random and spatial scores means neighbouring blocks leak information in random splits.")
        res = query("SELECT r.hex_id, round(r.residual, 1) AS residual, s.walk_score, s.investment_type "
                    "FROM res.residuals r JOIN res.hex_scores s USING (hex_id) WHERE r.worse_than_expected ORDER BY r.residual LIMIT 50")
        st.subheader("Blocks worse than their street structure explains")
        st.dataframe(res, width="stretch", hide_index=True)
    else:
        st.info("Modeling has not been run.")

with tabs[6]:
    st.subheader("Raw to results: every dropped row explained")
    st.dataframe(query("SELECT * FROM ref.reconciliation"), width="stretch", hide_index=True)
    st.subheader("Sources")
    st.dataframe(query("SELECT name, path, bytes, modified_utc, sha256 FROM ref.manifest"), width="stretch", hide_index=True)
