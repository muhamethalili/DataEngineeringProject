"""Shared pytest fixtures: one warehouse built on the synthetic city, reused by the API and intervention tests."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
sys.path.insert(0, str(HERE))

import make_synthetic_data as syn                                   # noqa: E402
from pristina_active_travel import extract, features, scoring, staging  # noqa: E402
from pristina_active_travel.config import load_config                # noqa: E402
from pristina_active_travel.db import connect, reset_log            # noqa: E402


@pytest.fixture(scope="session")
def synthetic_db(tmp_path_factory):
    """Path of a database built end to end (extract -> staging -> features -> scoring) on the synthetic city."""
    root = tmp_path_factory.mktemp("synthetic_db")
    syn.make(root)
    cfg = load_config(root=root, overrides=syn.synthetic_overrides())
    con = connect(cfg)
    reset_log(con)
    extract.run(cfg, con)
    staging.run(cfg, con)
    features.run(cfg, con)
    scoring.run(cfg, con)
    db = Path(cfg["_root"]) / cfg["paths"]["database"]
    con.close()
    return db
