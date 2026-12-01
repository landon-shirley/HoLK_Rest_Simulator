"""Configuration loading and stable configuration hashing."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.yaml"
MOORS_MENU_PROFILE_PATH = DEFAULT_CONFIG_PATH.parent / "moors_menu_v2.yaml"


def load_config(
    path: str | Path = DEFAULT_CONFIG_PATH, *, menu_profile: str | None = None
) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file)
    if not isinstance(config, dict):
        raise ValueError("Configuration root must be a mapping")
    if menu_profile is not None:
        if menu_profile != "moors_v2":
            raise ValueError(f"Unknown menu profile: {menu_profile!r}")
        with MOORS_MENU_PROFILE_PATH.open(encoding="utf-8") as profile_file:
            profile = yaml.safe_load(profile_file)
        if not isinstance(profile, dict) or set(profile) != {
            "vendors", "menu_items", "sales_mix", "substitution", "inventory",
            "lighthouse", "benchmark_v2"
        }:
            raise ValueError("Moors menu profile has invalid sections")
        for key in ("vendors", "menu_items", "sales_mix", "substitution"):
            config[key] = profile[key]
        config["inventory"].update(profile["inventory"])
        config["lighthouse"].update(profile["lighthouse"])
        config["benchmark_v2"] = profile["benchmark_v2"]
        config["cost_source"] = {"type": "config", "per_entree_allowance": 0.0}
        config["menu_profile"] = menu_profile
    from simulator.costs import apply_cost_source

    return apply_cost_source(config)


def config_hash(config: dict[str, Any]) -> str:
    canonical_config = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_config.encode("utf-8")).hexdigest()
