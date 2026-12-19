"""Load config/settings.toml, overlaid with the optional git-ignored config/local.toml."""
from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path | None = None) -> dict:
    """Return settings as a nested dict. Relative paths resolve against the repo root."""
    main = path or CONFIG_DIR / "settings.toml"
    with open(main, "rb") as f:
        cfg = tomllib.load(f)
    local = main.parent / "local.toml"
    if path is None and local.exists():
        with open(local, "rb") as f:
            cfg = _merge(cfg, tomllib.load(f))
    data_dir = Path(cfg["paths"]["data_dir"]).expanduser()
    cfg["paths"]["data_dir"] = str(data_dir if data_dir.is_absolute() else ROOT / data_dir)
    return cfg
