"""Optional step: how well do street STRUCTURE features explain the walk score, and where is a hexagon
worse than its structure predicts? Compares random CV with spatial CV (GroupKFold on a coarse parent cell).

The model predicts walk_score from terrain and layout only (no travel-time features), so it is not just
re-learning the score formula. Residuals flag blocks that are worse than their features explain."""
import pandas as pd

from .db import write_df


def run(cfg, con):
    m = cfg["modeling"]
    if not m.get("enabled", True):
        print("modeling: disabled in config")
        return
    try:
        from sklearn.dummy import DummyRegressor
        from sklearn.ensemble import HistGradientBoostingRegressor
        from sklearn.linear_model import Ridge
        from sklearn.model_selection import GroupKFold, KFold, cross_val_predict, cross_val_score
        from sklearn.pipeline import make_pipeline
        from sklearn.impute import SimpleImputer
        from sklearn.preprocessing import StandardScaler
    except ImportError:
        print("modeling: scikit-learn not installed, skipping (uv add scikit-learn)")
        return

    feats = list(m["features"]) + (["old_stock_proxy"] if m.get("include_era", True) else [])
    df = con.execute(f"SELECT hex_id, parent_hex, walk_score, {', '.join(feats)} FROM res.hex_scores").df()
    n_groups = df["parent_hex"].nunique()
    if len(df) < 30 or n_groups < 3:
        print(f"modeling: too little data ({len(df)} hexagons, {n_groups} parent cells), skipping")
        return
    X, y, groups = df[feats], df["walk_score"], df["parent_hex"]
    n_splits = max(2, min(int(m["n_splits"]), n_groups))
    models = {
        "baseline_mean": DummyRegressor(strategy="mean"),
        "ridge": make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=1.0)),
        "gradient_boosting": HistGradientBoostingRegressor(max_depth=4, learning_rate=0.08, max_iter=200, min_samples_leaf=10, random_state=42),
    }
    cvs = {
        "random": (KFold(n_splits=n_splits, shuffle=True, random_state=42), None),
        "spatial": (GroupKFold(n_splits=n_splits), groups),
    }
    rows = []
    for mname, model in models.items():
        for cname, (cv, g) in cvs.items():
            s = cross_val_score(model, X, y, cv=cv, groups=g, scoring="r2")
            rows.append({"model": mname, "cv": cname, "r2_mean": float(s.mean()), "r2_std": float(s.std()),
                         "n_splits": n_splits, "n_hexagons": len(df), "n_parent_cells": int(n_groups),
                         "features": ",".join(feats)})
    scores = pd.DataFrame(rows)
    write_df(con, "res", "model_scores", scores)

    pred = cross_val_predict(models["gradient_boosting"], X, y, cv=cvs["spatial"][0], groups=groups)
    resid = y.reset_index(drop=True) - pd.Series(pred)
    sd = float(resid.std(ddof=0)) or 1.0
    out = pd.DataFrame({"hex_id": df["hex_id"], "predicted_walk_score": pred, "residual": resid,
                        "worse_than_expected": resid < -float(m["residual_sigma"]) * sd})
    write_df(con, "res", "residuals", out)
    print("modeling: R2 by model and cross-validation type (random vs spatial)")
    print(scores.pivot(index="model", columns="cv", values="r2_mean").round(3).to_string())
    print(f"modeling: {int(out['worse_than_expected'].sum())} hexagons are worse than their structure predicts")
