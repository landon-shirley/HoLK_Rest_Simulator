"""Brunik's Lighthouse: v0 = stockout-aware demand on top of the baseline (D62);
v1 = v0 without the D19 projection floor (D63)."""

import copy
import sqlite3

import pytest

from simulator import BaselinePolicy, create_schema, generate_world, load_config, run_simulation
from simulator.lighthouse import LighthousePolicy
from simulator.runner import BASELINE, PolicySpec, run_many
from tests.test_baseline import ObservationProbe, _config


def _sales(day, daypart, item, quantity):
    return {"day_number": day, "daypart": daypart, "item_id": item,
            "quantity": quantity, "revenue": 0.0}


def _history():
    # Day 8 (a Friday) dinner: 100 entrees sold; salmon sold 30 before it ran out at guest 49.
    return [
        _sales(8, "dinner", "pan_seared_salmon", 30),
        _sales(8, "dinner", "filet_mignon", 70),
        _sales(8, "dinner", "tuna_tartare", 12),
        _sales(8, "lunch", "pan_seared_salmon", 20),
        _sales(8, "lunch", "filet_mignon", 20),
    ]


def test_sold_out_item_is_scaled_to_estimated_demand():
    policy = LighthousePolicy(load_config(), settings_overrides={"version": 0})
    stockouts = [{"item_id": "pan_seared_salmon", "day_number": 8, "daypart": "dinner", "guest_index": 49}]
    adjusted, adjustments = policy.uncensored_history(_history(), stockouts)
    quantities = {(r["daypart"], r["item_id"]): r["quantity"] for r in adjusted}
    # 50 of 100 guests served when it ran out: 30 / 0.5 = 60.
    assert quantities[("dinner", "pan_seared_salmon")] == pytest.approx(60.0)
    # Everything else is untouched, including the same item at lunch.
    assert quantities[("dinner", "filet_mignon")] == 70
    assert quantities[("lunch", "pan_seared_salmon")] == 20
    assert adjustments == [{
        "day_number": 8, "daypart": "dinner", "item_id": "pan_seared_salmon",
        "sold": 30, "estimated_demand": pytest.approx(60.0), "share_served": 0.5,
    }]


def test_stockout_too_early_in_the_daypart_keeps_recorded_sales():
    policy = LighthousePolicy(load_config(), settings_overrides={"version": 0})
    # Guest 4 of 100: 5% seen, below the 10% minimum.
    stockouts = [{"item_id": "pan_seared_salmon", "day_number": 8, "daypart": "dinner", "guest_index": 4}]
    adjusted, adjustments = policy.uncensored_history(_history(), stockouts)
    assert adjusted == _history() and adjustments == []
    # The minimum is a setting, overridable per instance.
    loose = LighthousePolicy(load_config(), settings_overrides={"version": 0, "min_observed_share": 0.01})
    assert loose.uncensored_history(_history(), stockouts)[1][0]["estimated_demand"] == pytest.approx(600.0)


def test_stockout_at_the_last_guest_or_with_no_sales_changes_nothing():
    policy = LighthousePolicy(load_config(), settings_overrides={"version": 0})
    late = [{"item_id": "pan_seared_salmon", "day_number": 8, "daypart": "dinner", "guest_index": 120}]
    assert policy.uncensored_history(_history(), late)[1] == []
    history = _history() + [_sales(8, "dinner", "wild_mushroom_risotto", 0)]
    never = [{"item_id": "wild_mushroom_risotto", "day_number": 8, "daypart": "dinner", "guest_index": 0}]
    assert policy.uncensored_history(history, never)[1] == []


def test_input_history_is_not_mutated():
    policy = LighthousePolicy(load_config(), settings_overrides={"version": 0})
    history = _history()
    before = copy.deepcopy(history)
    policy.uncensored_history(
        history,
        [{"item_id": "pan_seared_salmon", "day_number": 8, "daypart": "dinner", "guest_index": 49}],
    )
    assert history == before


def test_settings_layer_baseline_then_lighthouse_then_overrides():
    config = load_config()
    policy = LighthousePolicy(config, settings_overrides={"safety_buffer": 0.4})
    assert policy.settings["safety_buffer"] == 0.4
    assert policy.settings["protein_safety_buffer"] == config["baseline"]["protein_safety_buffer"]
    assert policy.settings["min_observed_share"] == config["lighthouse"]["min_observed_share"]
    assert policy.name == f"lighthouse_v{config['lighthouse']['version']}"
    assert LighthousePolicy(config, settings_overrides={"version": 0}).name == "lighthouse_v0"
    with pytest.raises(ValueError, match="Unknown Brunik's Lighthouse version"):
        LighthousePolicy(config, settings_overrides={"version": 9})


def _run(config, policy):
    world = generate_world(1001, config, events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "r", policy)
    return connection.execute(
        "SELECT placed_day, ingredient_id, quantity, reason FROM purchase_orders "
        "WHERE run_id = 'r' ORDER BY placed_day, ingredient_id"
    ).fetchall()


def test_with_no_stockouts_lighthouse_orders_exactly_as_the_baseline():
    # With stockout scaling switched off (a share no daypart can reach),
    # Lighthouse must reduce to the baseline, line for line.
    config = _config(day_count=30)
    off = LighthousePolicy(config, settings_overrides={"version": 0, "min_observed_share": 2.0})
    assert _run(config, off) == _run(config, BaselinePolicy(config))


def test_lighthouse_reads_only_the_observation_and_never_mutates_it():
    config = _config(day_count=25)
    probe = ObservationProbe()

    class Probed(LighthousePolicy):
        def decide(self, observation):
            before = copy.deepcopy(observation)
            probe.decide(observation)
            lines = super().decide(observation)
            assert observation == before
            return lines

    _run(config, Probed(config))
    assert probe.forbidden_keys == set()
    assert probe.observations


@pytest.mark.slow
def test_lighthouse_runs_in_the_paired_runner_and_is_deterministic():
    config = _config(day_count=45)
    v0 = PolicySpec("lighthouse_v0", factory="simulator.lighthouse:LighthousePolicy", settings={"version": 0})
    results = [
        run_many(sqlite3.connect(":memory:"), [1001], config, "t", [BASELINE, v0])
        for _ in range(2)
    ]
    assert results[0][0]["comparisons"] == results[1][0]["comparisons"]
    assert results[0][0]["comparisons"][0]["policy"] == "lighthouse_v0"


# --- v1: no D19 projection floor for chicken only (D63, D64) --------------


def _v1():
    return LighthousePolicy(load_config(), settings_overrides={"version": 1})


def test_v1_drops_the_floor_for_chicken_only():
    v0 = LighthousePolicy(load_config(), settings_overrides={"version": 0})
    assert v0._floor_usage(3.0, 5.0, "chicken") == (5.0, True)
    assert _v1()._floor_usage(3.0, 5.0, "chicken") == (3.0, False)
    assert _v1()._floor_usage(7.0, 5.0, "chicken") == (7.0, False)
    # Every other ingredient keeps the D19 floor.
    assert _v1()._floor_usage(3.0, 5.0, "salmon") == (5.0, True)
    assert _v1().no_floor_items == {"roasted_half_chicken"}


def test_v1_uses_the_item_projection_where_a_chicken_stockout_leaves_no_data():
    policy = _v1()
    history = _history() + [_sales(8, "dinner", "roasted_half_chicken", 2)]
    # Guest 4 of 100 (below the 10% minimum): v0 keeps 2; v1 uses the projection.
    stockouts = [{"item_id": "roasted_half_chicken", "day_number": 8, "daypart": "dinner", "guest_index": 4}]
    adjusted, adjustments = policy.uncensored_history(history, stockouts)
    projection = policy._item_projection(8, "dinner", "roasted_half_chicken")
    assert projection > 2
    chicken = [r for r in adjusted if r["item_id"] == "roasted_half_chicken"]
    assert chicken[0]["quantity"] == pytest.approx(projection)
    assert adjustments[0]["share_served"] == pytest.approx(5 / 102)  # 102 entrees sold


def test_v1_leaves_floored_items_alone_when_a_stockout_leaves_no_data():
    policy = _v1()
    stockouts = [{"item_id": "pan_seared_salmon", "day_number": 8, "daypart": "dinner", "guest_index": 4}]
    assert policy.uncensored_history(_history(), stockouts) == (_history(), [])


def test_v1_adds_a_projection_row_for_chicken_86d_before_any_sale():
    policy = _v1()
    stockouts = [
        {"item_id": "roasted_half_chicken", "day_number": 8, "daypart": "dinner", "guest_index": 0},
        {"item_id": "wild_mushroom_risotto", "day_number": 8, "daypart": "dinner", "guest_index": 0},
    ]
    adjusted, _ = policy.uncensored_history(_history(), stockouts)
    assert [r["item_id"] for r in adjusted if r["item_id"] in ("roasted_half_chicken", "wild_mushroom_risotto")] == ["roasted_half_chicken"]
    chicken = [r for r in adjusted if r["item_id"] == "roasted_half_chicken"]
    assert chicken[0]["quantity"] == pytest.approx(
        policy._item_projection(8, "dinner", "roasted_half_chicken")
    )


def test_v1_scales_informative_stockouts_as_v0_does():
    stockouts = [{"item_id": "pan_seared_salmon", "day_number": 8, "daypart": "dinner", "guest_index": 49}]
    v0 = LighthousePolicy(load_config(), settings_overrides={"version": 0})
    assert _v1().uncensored_history(_history(), stockouts) == v0.uncensored_history(_history(), stockouts)


def test_item_projection_matches_the_ingredient_projection():
    # Summing item projections x recipes gives the baseline's cover projection
    # for an ordinary day (no announced events, no football adjustment).
    policy = _v1()
    from datetime import date, timedelta
    day = 10
    start = date.fromisoformat(policy.config["world"]["start_date"])
    the_date = start + timedelta(days=day - 1)
    calendar_day = {"day_number": day, "date": the_date.isoformat(),
                    "day_of_week": the_date.strftime("%A"), "is_open": True, "known_events": []}
    expected = policy._config_expected_usage("potatoes", calendar_day)
    from_items = sum(
        policy._item_projection(day, daypart, item_id) * recipe.get("potatoes", 0.0)
        for daypart in policy.config["world"]["dayparts"]
        for item_id, recipe in policy.recipes.items()
    )
    assert from_items == pytest.approx(expected)


# --- v2: vendor late-delivery hedging (D65) ------------------------------

from datetime import date, timedelta

from simulator.policy import OrderLine
from tests.test_baseline import _observation


def _v2(**settings):
    return LighthousePolicy(load_config(), settings_overrides={"version": 2, **settings})


def _day29_observation():
    config = load_config()
    start = date.fromisoformat(config["world"]["start_date"])
    return _observation(29, start + timedelta(days=28))


def test_late_rate_starts_at_the_prior_and_learns_from_scored_days():
    policy = _v2()
    assert policy.late_rate("seafood") == pytest.approx(0.10)
    for day in range(1, 21):
        policy._delivery_days[("seafood", day)] = day <= 5  # 5 late of 20
    # (5 + 0.10 x 10) / (20 + 10)
    assert policy.late_rate("seafood") == pytest.approx(6 / 30)
    assert policy.late_rate("produce") == pytest.approx(0.10)


def test_own_orders_are_scored_late_or_on_time_once_their_day_passes():
    policy = _v2()
    observation = _day29_observation()
    policy._record_placed(observation, [OrderLine("salmon", 5.0), OrderLine("potatoes", 3.0)])
    planned = policy._placed[("seafood", 29)]["planned_day"]
    assert planned == 30 and ("produce", 29) in policy._placed
    # Day 30: the seafood order shows late; the produce one has arrived.
    policy._track_deliveries({"day_number": 30, "open_orders": [
        {"vendor_id": "seafood", "placed_day": 29, "status": "late",
         "order_line_id": "x", "expected_delivery_day": 31},
    ]})
    assert policy._delivery_days == {}  # day 30 is not yet past
    policy._track_deliveries({"day_number": 31, "open_orders": []})
    assert policy._delivery_days == {("seafood", 30): True, ("produce", 30): False}
    assert policy._placed == {}


def test_hedge_is_late_rate_times_next_order_use_for_fresh_items_only():
    observation = _day29_observation()
    horizon = observation["calendar"]["horizon"]
    policy = _v2()
    salmon = policy.ingredients["salmon"]
    vendor = policy.vendor_config["seafood"]
    coverage_days, after_next = policy._coverage_days(29, horizon, vendor)
    planned = policy._planned_delivery_day(29, horizon, vendor)
    amount, note = policy._extra_cover("salmon", salmon, vendor, 29, horizon, [], planned, after_next)
    # Day 29 is a Friday: next delivery Saturday (30), the one after Monday
    # (32), then Tuesday (33). The hedge covers Monday at the 10% prior rate.
    assert (planned, after_next) == (30, 32)
    monday = next(day for day in horizon if day["day_number"] == 32)
    expected = 0.10 * policy._expected_usage_with_source("salmon", monday, 29, [])[0]
    assert amount == pytest.approx(expected)
    assert "lateness hedge: seafood late rate 10.0%" in note
    # No hedge in v1, for frozen chicken, or for long-life potatoes.
    v1 = LighthousePolicy(load_config(), settings_overrides={"version": 1})
    assert v1._extra_cover("salmon", salmon, vendor, 29, horizon, [], planned, after_next) == (0.0, "")
    for ingredient_id in ("chicken", "potatoes"):
        ingredient = policy.ingredients[ingredient_id]
        v = policy.vendor_config[ingredient["vendor_id"]]
        assert policy._extra_cover(ingredient_id, ingredient, v, 29, horizon, [], planned, after_next) == (0.0, "")


def test_hedge_counts_only_days_the_new_stock_is_still_usable():
    observation = _day29_observation()
    horizon = observation["calendar"]["horizon"]
    policy = _v2()
    salmon = dict(policy.ingredients["salmon"], shelf_life_days=2)  # usable 30-31 only
    vendor = policy.vendor_config["seafood"]
    assert policy._extra_cover("salmon", salmon, vendor, 29, horizon, [], 30, 32) == (0.0, "")


def test_baseline_hook_adds_nothing():
    policy = BaselinePolicy(load_config())
    observation = _day29_observation()
    horizon = observation["calendar"]["horizon"]
    vendor = policy.vendor_config["seafood"]
    assert policy._extra_cover("salmon", policy.ingredients["salmon"], vendor, 29, horizon, [], 30, 32) == (0.0, "")


@pytest.mark.slow
def test_v2_learns_close_to_the_worlds_late_rate():
    config = _config(day_count=120)
    world = generate_world(1001, config, events=())
    policy = LighthousePolicy(config, settings_overrides={"version": 2})
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "r", policy)
    for vendor in config["vendors"]:
        scored = [day for (v, day) in policy._delivery_days if v == vendor["vendor_id"]]
        assert len(scored) > 30
        # Within 6 points of the configured rate after ~100 days.
        assert policy.late_rate(vendor["vendor_id"]) == pytest.approx(
            vendor["late_delivery_rate"], abs=0.06
        )
