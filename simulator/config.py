"""Configuration loading and stable configuration hashing."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.yaml"
MOORS_MENU_PROFILE_PATH = DEFAULT_CONFIG_PATH.parent / "moors_menu_v2.yaml"


def resolve_benchmark(
    config: dict[str, Any], selected_benchmark: str | None = None
) -> tuple[str, dict[str, Any]]:
    benchmark = selected_benchmark
    if benchmark is None:
        benchmark = "v2" if config.get("menu_profile") == "moors_v2" else "v1"
    if benchmark not in ("v1", "v2", "sm1"):
        raise ValueError(f"Unknown benchmark: {benchmark!r}")
    benchmark_key = f"benchmark_{benchmark}"
    frozen = config.get(benchmark_key)
    if not isinstance(frozen, dict):
        raise ValueError(f"Configuration is missing {benchmark_key}")
    return benchmark, frozen


def validate_benchmark_seed(
    seed: int, config: dict[str, Any], selected_benchmark: str | None = None
) -> tuple[str, dict[str, Any]]:
    benchmark, frozen = resolve_benchmark(config, selected_benchmark)
    if seed not in frozen["seeds"]:
        raise ValueError(
            f"Benchmark seed {seed} is not in the frozen Benchmark30_{benchmark} set"
        )
    return benchmark, frozen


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
            "lighthouse", "benchmark_v2", "benchmark_sm1"
        }:
            raise ValueError("Moors menu profile has invalid sections")
        for key in ("vendors", "menu_items", "sales_mix", "substitution"):
            config[key] = profile[key]
        config["inventory"].update(profile["inventory"])
        config["lighthouse"].update(profile["lighthouse"])
        config["benchmark_v2"] = profile["benchmark_v2"]
        config["benchmark_sm1"] = profile["benchmark_sm1"]
        config["cost_source"] = {"type": "config", "per_entree_allowance": 0.0}
        config["menu_profile"] = menu_profile
    from simulator.costs import apply_cost_source

    return apply_cost_source(config)


def config_hash(config: dict[str, Any]) -> str:
    canonical_config = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_config.encode("utf-8")).hexdigest()
