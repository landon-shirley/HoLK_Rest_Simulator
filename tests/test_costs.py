"""Ingredient cost sources (D69)."""

import csv
import sqlite3

import pytest

from simulator import config_hash, load_config
from simulator.costs import ROOT, apply_cost_source, per_entree_allowance, unit_costs, with_cost_source
from simulator.evaluator import _allowance_cost
from scripts.compare_cost_sources import load_cost_profile

SHEET = "config/costs/market_rate_2026-11.csv"


def test_default_config_keeps_phase1a_costs():
    config = load_config()
    assert "cost_source" not in config
    assert config["inventory"]["ingredients"]["chicken"]["unit_cost"] == 4.00
    assert apply_cost_source(config) is config


def test_sheet_price_list_covers_every_ingredient():
    config = load_config()
    with (ROOT / SHEET).open(newline="", encoding="utf-8") as handle:
        rows = {row["ingredient_id"]: row for row in csv.DictReader(handle)}
    assert set(rows) == set(config["inventory"]["ingredients"])


def test_sheet_costs_replace_unit_costs():
    base = load_config()
    sheet = with_cost_source(base, {"type": "price_list", "path": SHEET})
    ingredients = sheet["inventory"]["ingredients"]
    assert ingredients["chicken"]["unit_cost"] == pytest.approx(3.75)
    assert ingredients["salmon"]["unit_cost"] == pytest.approx(13.3333)
    assert ingredients["burrata"]["unit_cost"] == pytest.approx(39.99 / 6 * 0.5)
    # The original config is untouched and the hash records the change.
    assert base["inventory"]["ingredients"]["chicken"]["unit_cost"] == 4.00
    assert config_hash(sheet) != config_hash(base)


def test_v2_preview_profile_resolves_sheet_costs_without_changing_base():
    base = load_config()
    before = config_hash(base)
    sheet = load_cost_profile(base, ROOT / "config" / "benchmark_v2_preview.yaml")
    assert sheet["inventory"]["ingredients"]["chicken"]["unit_cost"] == pytest.approx(3.75)
    assert per_entree_allowance(sheet) == 1.0
    assert config_hash(base) == before
    assert "cost_source" not in base
    assert config_hash(sheet) != before


def test_preview_profile_rejects_non_cost_overrides(tmp_path):
    profile = tmp_path / "profile.yaml"
    profile.write_text("cost_source: {type: config}\nworld: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="only cost_source"):
        load_cost_profile(load_config(), profile)


def test_price_list_must_cover_every_ingredient(tmp_path):
    path = tmp_path / "partial.csv"
    path.write_text("ingredient_id,unit_cost\nchicken,2.0\n", encoding="utf-8")
    config = load_config()
    config["cost_source"] = {"type": "price_list", "path": str(path)}
    with pytest.raises(ValueError, match="no cost for"):
        unit_costs(config)


def test_price_list_rejects_unknown_ingredients(tmp_path):
    config = load_config()
    lines = ["ingredient_id,unit_cost"]
    lines += [f"{i},1.0" for i in config["inventory"]["ingredients"]]
    lines.append("truffles,90.0")
    path = tmp_path / "extra.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    config["cost_source"] = {"type": "price_list", "path": str(path)}
    with pytest.raises(ValueError, match="unknown ingredients"):
        unit_costs(config)


def test_unknown_cost_source_type():
    config = load_config()
    config["cost_source"] = {"type": "vendor_feed"}
    with pytest.raises(ValueError, match="Unknown cost_source"):
        unit_costs(config)


def test_load_config_resolves_cost_source(tmp_path):
    text = (ROOT / "config" / "config.yaml").read_text(encoding="utf-8")
    text += f"\ncost_source:\n  type: price_list\n  path: {SHEET}\n"
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    config = load_config(path)
    assert config["inventory"]["ingredients"]["chicken"]["unit_cost"] == pytest.approx(3.75)


def test_per_entree_allowance_defaults_to_zero():
    config = load_config()
    assert per_entree_allowance(config) == 0.0
    config["cost_source"] = {"type": "price_list", "path": SHEET, "per_entree_allowance": 1.0}
    assert per_entree_allowance(config) == 1.0


def test_per_entree_allowance_rejects_negative():
    config = load_config()
    config["cost_source"] = {"type": "price_list", "path": SHEET, "per_entree_allowance": -1}
    with pytest.raises(ValueError, match="per_entree_allowance"):
        per_entree_allowance(config)


def test_allowance_counts_entrees_only():
    config = load_config()
    config["cost_source"] = {"type": "price_list", "path": SHEET, "per_entree_allowance": 1.25}
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE sales_daily (run_id TEXT, day_number INTEGER, daypart TEXT, item_id TEXT, quantity INTEGER)"
    )
    connection.executemany(
        "INSERT INTO sales_daily VALUES ('r', ?, 'dinner', ?, ?)",
        [(1, "filet_mignon", 4), (1, "tuna_tartare", 7), (2, "pan_seared_salmon", 2), (2, "creme_brulee", 3)],
    )
    assert _allowance_cost(connection, "r", config) == pytest.approx(1.25 * 6)
    assert _allowance_cost(connection, "r", config, day_number=2) == pytest.approx(1.25 * 2)
    assert _allowance_cost(connection, "r", load_config()) == 0.0
