"""Configuration loading and stable configuration hashing."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.yaml"


def load_config(path: str | Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file)
    if not isinstance(config, dict):
        raise ValueError("Configuration root must be a mapping")
    from simulator.costs import apply_cost_source

    return apply_cost_source(config)


def config_hash(config: dict[str, Any]) -> str:
    canonical_config = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_config.encode("utf-8")).hexdigest()
