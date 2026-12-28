"""Load config.yaml. Paths in the config are relative to the project root."""
import copy
from pathlib import Path

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[2]   # folder holding config.yaml and sql/
SQL_DIR = PACKAGE_ROOT / "sql"


def deep_update(base, new):
    out = copy.deepcopy(base)
    for k, v in (new or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_update(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path=None, overrides=None, root=None):
    root = Path(root) if root else PACKAGE_ROOT
    cfg_path = Path(path) if path else PACKAGE_ROOT / "config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg = deep_update(cfg, overrides)
    cfg["_root"] = str(root)
    return cfg


def rpath(cfg, rel):
    """Absolute path of a config-relative path."""
    return Path(cfg["_root"]) / rel
