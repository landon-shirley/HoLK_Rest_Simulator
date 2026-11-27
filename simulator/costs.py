"""Ingredient cost sources (D69).

Every ingredient's unit_cost comes from one cost source, chosen by the
optional top-level config key cost_source:

    cost_source:
      type: config            # default: the unit_cost values in inventory.ingredients
    cost_source:
      type: price_list        # a CSV price list keyed by ingredient_id
      path: config/costs/market_rate_2026-11.csv

With no cost_source key the config is used exactly as written, so Benchmark
v1 (D66) is unchanged. A price list is any CSV with at least ingredient_id
and unit_cost columns, in each ingredient's configured unit. Today it is the
market-rate price list (config/costs/README.md); a vendor feed can replace
it by writing the same columns, or by adding a loader to COST_SOURCES.

A cost source may also set per_entree_allowance (D70): a flat dollar cost
added to every entree sold for what the recipes leave out (oil, salt, stock,
wine, sauce, bread service), the restaurant "Q factor". It is counted as
food used and bought on the day of the sale, so it raises food cost and
lowers adjusted profit but never touches inventory or ordering. Default 0.

Costs are resolved when the config is loaded, so config_hash (and every run
recorded with it) reflects the costs actually used.
"""

import copy
import csv
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent

PRICE_LIST_COLUMNS = (
    "ingredient_id",
    "unit_cost",
    "product",
    "price_per_unit",
    "price_unit",
    "price_units_per_sim_unit",
    "yield",
    "estimate",
    "source",
    "as_of",
)


def _config_costs(config: dict[str, Any], source: dict[str, Any]) -> dict[str, float]:
    return {
        ingredient_id: float(ingredient["unit_cost"])
        for ingredient_id, ingredient in config["inventory"]["ingredients"].items()
    }


def _price_list_costs(config: dict[str, Any], source: dict[str, Any]) -> dict[str, float]:
    if "path" not in source:
        raise ValueError("cost_source type price_list needs a path")
    path = Path(source["path"])
    if not path.is_absolute():
        path = ROOT / path
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = {"ingredient_id", "unit_cost"} - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"Price list {path} lacks columns {sorted(missing)}")
        costs: dict[str, float] = {}
        for row in reader:
            ingredient_id = row["ingredient_id"].strip()
            if ingredient_id in costs:
                raise ValueError(f"Price list {path} lists {ingredient_id} twice")
            costs[ingredient_id] = float(row["unit_cost"])
    return costs


COST_SOURCES: dict[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, float]]] = {
    "config": _config_costs,
    "price_list": _price_list_costs,
}


def unit_costs(config: dict[str, Any]) -> dict[str, float]:
    """Unit cost per ingredient from the config's cost source."""
    source = config.get("cost_source") or {"type": "config"}
    kind = source.get("type", "config")
    if kind not in COST_SOURCES:
        raise ValueError(f"Unknown cost_source type {kind!r}; known: {sorted(COST_SOURCES)}")
    costs = COST_SOURCES[kind](config, source)
    ingredients = config["inventory"]["ingredients"]
    missing = sorted(set(ingredients) - set(costs))
    if missing:
        raise ValueError(f"Cost source {kind} has no cost for {missing}")
    unknown = sorted(set(costs) - set(ingredients))
    if unknown:
        raise ValueError(f"Cost source {kind} prices unknown ingredients {unknown}")
    for ingredient_id, cost in costs.items():
        if not cost >= 0:
            raise ValueError(f"Cost source {kind} gives {ingredient_id} cost {cost}")
    return costs


def per_entree_allowance(config: dict[str, Any]) -> float:
    """Dollars added per entree sold for unmodeled pantry items (D70)."""
    source = config.get("cost_source") or {}
    allowance = float(source.get("per_entree_allowance", 0) or 0)
    if not allowance >= 0:
        raise ValueError(f"per_entree_allowance must be >= 0, got {allowance}")
    return allowance


def entree_items(config: dict[str, Any]) -> list[str]:
    return [item for item, spec in config["menu_items"].items() if spec.get("course") == "entree"]


def apply_cost_source(config: dict[str, Any]) -> dict[str, Any]:
    """Return the config with each ingredient's unit_cost set from its cost
    source. A config without cost_source (or with type config) is returned
    unchanged, as the same object."""
    source = config.get("cost_source")
    if not source or source.get("type", "config") == "config":
        return config
    costs = unit_costs(config)
    resolved = copy.deepcopy(config)
    for ingredient_id, ingredient in resolved["inventory"]["ingredients"].items():
        ingredient["unit_cost"] = costs[ingredient_id]
    return resolved


def with_cost_source(config: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    """A copy of config using the given cost source, resolved."""
    updated = copy.deepcopy(config)
    updated["cost_source"] = dict(source)
    return apply_cost_source(updated)
