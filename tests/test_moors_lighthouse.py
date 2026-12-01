import sqlite3
from datetime import date, timedelta

import pytest

from simulator import load_config
from simulator.lighthouse import LighthousePolicy
from simulator.runner import BASELINE, PolicySpec, run_many
from tests.test_baseline import _observation


def _policy(**settings):
    return LighthousePolicy(load_config(menu_profile="moors_v2"), settings_overrides=settings)


def test_d76_priors_learning_and_delivery_day_precedence():
    policy = _policy()
    vendor = "VND-02"
    assert policy.d76_late_rate(vendor, "same_day_late") == pytest.approx(
        policy.settings["late_prior_same_day_rate"]
    )
    assert policy.d76_late_rate(vendor, "next_day_miss") == pytest.approx(
        policy.settings["late_prior_next_day_rate"]
    )
    policy._placed[(vendor, 1)] = {"planned_day": 3, "late": False}
    policy._placed[(vendor, 2)] = {"planned_day": 3, "late": False}
    policy._track_deliveries({"day_number": 3, "open_orders": [
        {"vendor_id": vendor, "placed_day": 1, "status": "late", "late_type": "same_day_late"},
        {"vendor_id": vendor, "placed_day": 2, "status": "late", "late_type": "next_day_miss"},
    ]})
    policy._track_deliveries({"day_number": 4, "open_orders": []})
    assert policy._d76_delivery_days == {(vendor, 3): "next_day_miss"}
    weight = policy.settings["late_prior_deliveries"]
    assert policy.d76_late_rate(vendor, "next_day_miss") == pytest.approx(
        (1 + policy.settings["late_prior_next_day_rate"] * weight) / (1 + weight)
    )
    assert policy.d76_late_rate(vendor, "same_day_late") == pytest.approx(
        policy.settings["late_prior_same_day_rate"] * weight / (1 + weight)
    )


@pytest.mark.parametrize(("vendor_id", "part"), [("VND-01", "dinner"), ("VND-02", "lunch")])
def test_same_day_hedge_uses_vendor_daypart(vendor_id, part):
    policy = _policy()
    ingredient_id = next(
        key for key, value in policy.ingredients.items()
        if value["vendor_id"] == vendor_id and not value.get("frozen")
        and not policy._is_long_life(value)
    )
    ingredient = policy.ingredients[ingredient_id]
    vendor = policy.vendor_config[vendor_id]
    start = date.fromisoformat(policy.config["world"]["start_date"])
    horizon = _observation(29, start + timedelta(days=28))["calendar"]["horizon"]
    planned = policy._planned_delivery_day(29, horizon, vendor)
    _, after_next = policy._coverage_days(29, horizon, vendor)
    amount, _ = policy._extra_cover(ingredient_id, ingredient, vendor, 29, horizon, [], planned, after_next)
    day = next((day for day in horizon if day["day_number"] == after_next), None)
    expected_part = (
        policy._expected_daypart_usage(ingredient_id, day, part, 29, [])
        if day and after_next <= planned + ingredient["shelf_life_days"] - 1 else 0
    )
    policy.settings["late_prior_next_day_rate"] = 0
    same_only, _ = policy._extra_cover(ingredient_id, ingredient, vendor, 29, horizon, [], planned, after_next)
    assert same_only == pytest.approx(policy.settings["late_prior_same_day_rate"] * expected_part)
    assert amount >= same_only
    policy.settings["late_hedge"] = False
    assert policy._extra_cover(ingredient_id, ingredient, vendor, 29, horizon, [], planned, after_next) == (0.0, "")


def test_frozen_and_long_life_items_receive_no_hedge():
    policy = _policy()
    start = date.fromisoformat(policy.config["world"]["start_date"])
    horizon = _observation(29, start + timedelta(days=28))["calendar"]["horizon"]
    for ingredient_id in ("ING-01", "ING-07", "ING-37"):
        ingredient = policy.ingredients[ingredient_id]
        vendor = policy.vendor_config[ingredient["vendor_id"]]
        planned = policy._planned_delivery_day(29, horizon, vendor)
        _, after_next = policy._coverage_days(29, horizon, vendor)
        assert policy._extra_cover(
            ingredient_id, ingredient, vendor, 29, horizon, [], planned, after_next
        ) == (0.0, "")


@pytest.mark.slow
def test_moors_full_year_food_cost_for_both_policies():
    config = load_config(menu_profile="moors_v2")
    connection = sqlite3.connect(":memory:")
    results = run_many(connection, [1001], config, "moors-food-cost", [
        BASELINE, PolicySpec("lighthouse_v2", factory="simulator.lighthouse:LighthousePolicy"),
    ])
    for run in results[0]["runs"]:
        assert 25 <= run["metrics"]["food_cost_pct"] <= 40
    connection.close()
