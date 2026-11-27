import copy
import json
import sqlite3
from datetime import date, timedelta

import pytest

from simulator import (
    BaselinePolicy,
    create_schema,
    generate_world,
    load_config,
    run_simulation,
)


class ObservationProbe:
    name = "observation-probe"

    def __init__(self, mutate=False):
        self.observations = []
        self.mutate = mutate
        self.forbidden_keys = set()

    def decide(self, observation):
        self.observations.append(copy.deepcopy(observation))
        forbidden = {
            "true_lunch_covers",
            "true_dinner_covers",
            "true_covers",
            "guests",
            "guest_rows",
            "actual_weather",
            "vendor_outcomes",
            "is_short",
            "fill_fraction",
            "is_late",
            "hotshot_recovers",
        }

        def inspect(value):
            if isinstance(value, dict):
                self.forbidden_keys.update(forbidden.intersection(value))
                for child in value.values():
                    inspect(child)
            elif isinstance(value, (list, tuple)):
                for child in value:
                    inspect(child)

        inspect(observation)
        if self.mutate:
            observation["inventory"]["salmon"]["quantity"] = 1_000_000
            observation["sales_history"].clear()
            observation["calendar"]["horizon"].clear()
            observation["weather_forecasts"].clear()
        return []


def _config(day_count=42, base_covers=35):
    config = load_config()
    config["world"]["day_count"] = day_count
    config["world"]["policy_days"] = (
        day_count if day_count == 365 else min(365, day_count - 1)
    )
    config["world"]["demand"]["base_covers"] = base_covers
    return config


def _operational_result(connection, run_id):
    result = {}
    for table, columns, order in (
        (
            "inventory_daily",
            "day_number, ingredient_id, quantity, inventory_cost",
            "day_number, ingredient_id",
        ),
        (
            "sales_daily",
            "day_number, daypart, item_id, quantity, revenue, usage_cost",
            "day_number, daypart, item_id",
        ),
        (
            "purchase_orders",
            "ingredient_id, vendor_id, quantity, unit_cost, placed_day, "
            "planned_delivery_day, actual_delivery_day, status, reason",
            "placed_day, ingredient_id",
        ),
        (
            "item_stockouts",
            "item_id, day_number, daypart, guest_index",
            "day_number, daypart, item_id",
        ),
        (
            "substitutions",
            "day_number, daypart, guest_index, course, original_item, result_item, "
            "outcome, decision_u, pick_u",
            "day_number, daypart, guest_index, course",
        ),
        (
            "waste_log",
            "day_number, ingredient_id, quantity, unit_cost, cost, reason",
            "day_number, ingredient_id",
        ),
    ):
        result[table] = connection.execute(
            f"SELECT {columns} FROM {table} WHERE run_id = ? ORDER BY {order}",
            (run_id,),
        ).fetchall()
    return result


def _observation(day_number, start_date, history=None, inventory=None, orders=None):
    config = load_config()
    inventory = inventory or {}
    inventory_state = {
        ingredient_id: {
            "quantity": inventory.get(ingredient_id, {}).get("quantity", 0.0),
            "lots": inventory.get(ingredient_id, {}).get("lots", []),
            "storage_capacity": inventory.get(ingredient_id, {}).get(
                "storage_capacity", 1_000_000.0
            ),
        }
        for ingredient_id in config["inventory"]["ingredients"]
    }
    horizon = []
    calendar = config["world"]["calendar"]
    for offset in range(15):
        current_date = start_date + timedelta(days=offset)
        day_name = current_date.strftime("%A")
        events = []
        if day_name in calendar["weekly_closed_days"]:
            events.append({"event_id": "weekly_closure", "type": "closure"})
        for game in calendar["football"]["schedule"]:
            if game["date"] == current_date.isoformat():
                events.append(
                    {
                        "event_id": f"football_{game['date']}",
                        "type": "football",
                        "status": game["status"],
                        "kickoff": game["kickoff"],
                    }
                )
        horizon.append(
            {
                "date": current_date.isoformat(),
                "day_number": day_number + offset,
                "day_of_week": day_name,
                "is_open": not events or all(
                    event["type"] != "closure" for event in events
                ),
                "known_events": events,
            }
        )
    return {
        "day_number": day_number,
        "calendar": {"horizon": horizon},
        "sales_history": history or [],
        "inventory": inventory_state,
        "open_orders": orders or [],
    }


def test_observation_is_redacted_horizon_complete_and_passed_as_deep_copy():
    config = _config(day_count=5, base_covers=10)
    config["world"]["calendar"]["football"]["schedule"].append(
        {"date": "2027-01-15", "status": "home", "kickoff": "evening"}
    )
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    mutating = ObservationProbe(mutate=True)
    unchanged = ObservationProbe(mutate=False)
    mutating_metrics = run_simulation(
        connection, world, config, "mutating-observation", mutating
    )
    unchanged_metrics = run_simulation(
        connection, world, config, "clean-observation", unchanged
    )

    assert mutating.forbidden_keys == set()
    assert unchanged.forbidden_keys == set()
    observation = unchanged.observations[0]
    assert len(observation["calendar"]["horizon"]) == 15
    assert any(
        day["date"] == "2027-01-15"
        and any(event["type"] == "football" for event in day["known_events"])
        for day in observation["calendar"]["horizon"]
    )
    assert len(observation["weather_forecasts"]) == 7
    assert all(
        forecast["lead_days"] >= offset
        for offset, forecast in enumerate(observation["weather_forecasts"], start=1)
    )
    assert all(
        "actual_weather" not in forecast
        for forecast in observation["weather_forecasts"]
    )
    source_forecasts = {
        int(lead): value
        for lead, value in json.loads(world.daily[0]["weather_forecast"]).items()
    }
    for offset, forecast in enumerate(observation["weather_forecasts"], start=1):
        expected_lead = min(lead for lead in source_forecasts if lead >= offset)
        assert forecast["lead_days"] == expected_lead
        assert forecast["forecast"] == source_forecasts[expected_lead]
    assert {
        key: value for key, value in mutating_metrics.items() if key != "run_id"
    } == {
        key: value for key, value in unchanged_metrics.items() if key != "run_id"
    }
    assert _operational_result(connection, "mutating-observation") == (
        _operational_result(connection, "clean-observation")
    )
    connection.close()


def test_baseline_order_matches_order_up_to_formula_with_weekday_history():
    config = load_config()
    policy = BaselinePolicy(config)
    today_number = 29
    start_date = date.fromisoformat(config["world"]["start_date"])
    today_date = start_date + timedelta(days=today_number - 1)
    history = []
    for day_number in range(1, today_number):
        day_name = (start_date + timedelta(days=day_number - 1)).strftime("%A")
        if day_name in {"Friday", "Saturday"}:
            history.append(
                {
                    "day_number": day_number,
                    "daypart": "dinner",
                    "item_id": "pan_seared_salmon",
                    "quantity": 20,
                    "revenue": 640,
                }
            )
    inventory = {
        ingredient_id: {"quantity": 0.0, "lots": []}
        for ingredient_id in config["inventory"]["ingredients"]
    }
    inventory["salmon"] = {
        "quantity": 5.0,
        "lots": [{"quantity": 5.0, "last_usable_day": None}],
    }
    observation = _observation(
        today_number,
        today_date,
        history=history,
        inventory=inventory,
        orders=[
            {
                "ingredient_id": "salmon",
                "quantity": 3.0,
                "expected_delivery_day": 30,
            }
        ],
    )
    lines = {line.ingredient_id: line for line in policy.decide(observation)}
    # Day 29 is a Friday: the order arrives Saturday, so it carries the D43
    # Saturday seafood buffer (10% of Saturday's expected salmon usage).
    # Without it the order is 45.6115188375 lb (checked with the buffer at 0).
    assert lines["salmon"].quantity == pytest.approx(50.2554730125)
    assert "Saturday seafood buffer 10%=4.6 lb" in lines["salmon"].reason
    assert "usable lots 5.0 lb" in lines["salmon"].reason
    assert "usable open orders 3.0 lb" in lines["salmon"].reason
    assert "forecast floored at projection on" in lines["salmon"].reason


def test_baseline_limits_order_to_projected_shelf_room_at_arrival(monkeypatch):
    config = load_config()
    policy = BaselinePolicy(config)
    today_number = 1
    today_date = date.fromisoformat(config["world"]["start_date"])
    observation = _observation(
        today_number,
        today_date,
        inventory={
            "arborio": {
                "quantity": 20.0,
                "lots": [
                    {
                        "lot_id": "arborio-opening",
                        "quantity": 20.0,
                        "received_day": today_number,
                        "last_usable_day": None,
                    }
                ],
                "storage_capacity": 28.0,
            }
        },
    )
    coverage_days = [
        {"day_number": day, "is_open": True, "day_of_week": "Monday"}
        for day in range(today_number, today_number + 7)
    ]
    monkeypatch.setattr(
        policy,
        "_coverage_days",
        lambda *args: (coverage_days, today_number + 7),
    )
    monkeypatch.setattr(
        policy,
        "_planned_delivery_day",
        lambda *args: today_number + 3,
    )
    monkeypatch.setattr(
        policy,
        "_expected_usage_with_source",
        lambda ingredient_id, *args: (
            (4.0, False) if ingredient_id == "arborio" else (0.0, False)
        ),
    )
    monkeypatch.setattr(
        policy,
        "_order_target",
        lambda expected_usage, **kwargs: (
            (50.0, 0.0, 0.0) if expected_usage else (0.0, 0.0, 0.0)
        ),
    )

    arborio_order = next(
        line for line in policy.decide(observation)
        if line.ingredient_id == "arborio"
    )

    assert arborio_order.quantity == 20.0
    assert "limited to room on shelf: 20.0" in arborio_order.reason


def _sell_through(
    policy,
    lots,
    orders=None,
    *,
    today_number=1,
    coverage_end=3,
    daily_forecast=20.0,
):
    coverage_days = [
        {"day_number": day_number}
        for day_number in range(today_number, coverage_end + 1)
    ]
    return policy._usable_supply(
        "salmon",
        policy.ingredients["salmon"],
        today_number=today_number,
        coverage_end=coverage_end,
        coverage_days=coverage_days,
        expected_by_day={
            day_number: daily_forecast
            for day_number in range(today_number, coverage_end + 1)
        },
        on_hand_lots=lots,
        open_orders=orders or [],
    )


def test_usable_supply_sells_through_expiring_lots_day_by_day():
    config = load_config()
    policy = BaselinePolicy(config)
    usable_on_hand, usable_open = _sell_through(
        policy,
        [
            {"quantity": 40.0, "last_usable_day": 1},
            {"quantity": 30.0, "last_usable_day": 2},
        ],
    )
    assert usable_on_hand == 40.0
    assert usable_open == 0.0


def test_usable_supply_includes_forecast_sell_through_of_arrival_day_order():
    config = load_config()
    policy = BaselinePolicy(config)
    usable_on_hand, usable_open = _sell_through(
        policy,
        [
            {"quantity": 40.0, "last_usable_day": 1},
            {"quantity": 30.0, "last_usable_day": 2},
        ],
        [
            {
                "ingredient_id": "salmon",
                "quantity": 25.0,
                "expected_delivery_day": 3,
            },
        ],
    )
    assert usable_on_hand == 40.0
    assert usable_open == 20.0


def test_usable_supply_is_capped_by_forecast_before_lot_expiry():
    config = load_config()
    policy = BaselinePolicy(config)
    usable_on_hand, usable_open = _sell_through(
        policy,
        [{"quantity": 100.0, "last_usable_day": 3}],
    )
    assert usable_on_hand == 60.0
    assert usable_open == 0.0


def test_arrived_today_order_already_in_lots_counts_only_once():
    config = load_config()
    policy = BaselinePolicy(config)
    usable_on_hand, usable_open = _sell_through(
        policy,
        [{"quantity": 30.0, "last_usable_day": 3}],
        [
            {
                "ingredient_id": "salmon",
                "quantity": 30.0,
                "expected_delivery_day": 1,
            },
        ],
    )
    assert usable_on_hand == 30.0
    assert usable_open == 0.0


def test_open_order_after_coverage_window_contributes_no_usable_supply():
    config = load_config()
    policy = BaselinePolicy(config)
    usable_on_hand, usable_open = _sell_through(
        policy,
        [],
        [
            {
                "ingredient_id": "salmon",
                "quantity": 25.0,
                "expected_delivery_day": 4,
            }
        ],
    )
    assert usable_on_hand == 0.0
    assert usable_open == 0.0


@pytest.mark.parametrize(
    ("inventory_fraction", "expected_order_fraction"),
    [(3.0, 0.0), (0.5, 0.6)],
)
def test_shelf_stable_supply_gets_full_credit(
    monkeypatch, inventory_fraction, expected_order_fraction
):
    config = load_config()
    # This test is about full credit, not window length: keep the vendor's
    # own window (D54's 7-day long-life cover is tested in test_plates.py).
    policy = BaselinePolicy(
        config, settings_overrides={"long_life_cover_days": 0, "safety_buffer": 0.10}
    )
    monkeypatch.setattr(
        policy,
        "_expected_usage_with_source",
        lambda ingredient_id, calendar_day, today_number, history: (10.0, False),
    )
    today_number = 29
    start_date = date.fromisoformat(config["world"]["start_date"])
    today_date = start_date + timedelta(days=today_number - 1)
    observation = _observation(today_number, today_date)
    vendor = policy.vendor_config["meat_dry_goods"]
    coverage_days, _ = policy._coverage_days(
        today_number, observation["calendar"]["horizon"], vendor
    )
    window_demand = 10.0 * len(coverage_days)
    observation["inventory"]["arborio"] = {
        "quantity": inventory_fraction * window_demand,
        "storage_capacity": 1_000_000.0,
        "lots": [
            {
                "quantity": inventory_fraction * window_demand,
                "last_usable_day": None,
            }
        ],
    }

    lines = {
        line.ingredient_id: line
        for line in policy.decide(observation)
    }

    if expected_order_fraction == 0:
        assert "arborio" not in lines
    else:
        assert lines["arborio"].quantity == pytest.approx(
            expected_order_fraction * window_demand
        )
        assert (
            f"on hand {inventory_fraction * window_demand:.1f} + open 0.0 "
            "(shelf-stable, full credit)"
        ) in lines["arborio"].reason


def test_shelf_stable_open_orders_inside_window_receive_full_credit():
    policy = BaselinePolicy(load_config())

    usable_on_hand, usable_open = policy._usable_supply(
        "arborio",
        policy.ingredients["arborio"],
        today_number=1,
        coverage_end=3,
        coverage_days=[{"day_number": day} for day in (1, 2, 3)],
        expected_by_day={day: 10.0 for day in (1, 2, 3)},
        on_hand_lots=[{"quantity": 100.0, "last_usable_day": None}],
        open_orders=[
            {
                "ingredient_id": "arborio",
                "quantity": 75.0,
                "expected_delivery_day": 2,
            },
            {
                "ingredient_id": "arborio",
                "quantity": 50.0,
                "expected_delivery_day": 1,
            },
            {
                "ingredient_id": "arborio",
                "quantity": 80.0,
                "expected_delivery_day": 4,
            },
        ],
    )

    assert usable_on_hand == 100.0
    # Arborio comes on the afternoon meat and dry goods truck (D46), so the
    # order due today (day 1) is still to come and counts, with day 2's.
    assert usable_open == 125.0


def test_saturday_seafood_buffer_is_share_of_saturday_usage_only():
    # D43: 10% of Saturday's expected seafood usage, not of the whole window.
    config = load_config()
    # Arithmetic check at a fixed 10% general buffer (config is 30%, D56).
    policy = BaselinePolicy(config, settings_overrides={"safety_buffer": 0.10})
    target, safety, saturday = policy._order_target(
        60.0, saturday_usage=40.0, is_seafood=True
    )
    assert safety == 6.0
    assert saturday == pytest.approx(4.0)
    assert target == pytest.approx(70.0)


def test_seafood_order_serving_no_saturday_has_only_safety_buffer():
    config = load_config()
    # Arithmetic check at a fixed 10% general buffer (config is 30%, D56).
    policy = BaselinePolicy(config, settings_overrides={"safety_buffer": 0.10})
    target, safety, saturday = policy._order_target(60.0, is_seafood=True)
    assert safety == 6.0
    assert saturday == 0.0
    assert target == 66.0


def test_non_seafood_gets_no_saturday_seafood_buffer():
    config = load_config()
    # Arithmetic check at a fixed 10% general buffer (config is 30%, D56).
    policy = BaselinePolicy(config, settings_overrides={"safety_buffer": 0.10})
    target, safety, saturday = policy._order_target(
        60.0, saturday_usage=40.0, is_seafood=False
    )
    assert safety == 6.0
    assert saturday == 0.0
    assert target == 66.0


def _week(start_day: int, weekdays: list[str]) -> list[dict]:
    return [
        {"day_number": start_day + i, "day_of_week": name}
        for i, name in enumerate(weekdays)
    ]


def test_friday_order_serves_saturday_but_saturday_order_does_not():
    # Friday's order arrives Saturday and covers Saturday service; Saturday's
    # order lands Monday (no Sunday delivery, D27), so it serves no Saturday.
    friday_window = _week(10, ["Friday", "Saturday"])
    usage = {10: 30.0, 11: 50.0}
    assert BaselinePolicy._saturday_usage_served(friday_window, usage, 11) == 50.0
    saturday_window = [
        {"day_number": 11, "day_of_week": "Saturday"},
        {"day_number": 13, "day_of_week": "Monday"},
    ]
    assert BaselinePolicy._saturday_usage_served(
        saturday_window, {11: 50.0, 13: 20.0}, 13
    ) == 0.0


@pytest.mark.slow
def test_saturday_buffer_raises_friday_seafood_orders_in_a_run():
    # Regression for the sweep finding: the buffer used to have no effect.
    config = load_config()
    config["world"]["day_count"] = 40
    config["world"]["policy_days"] = 30
    world = generate_world(1001, config, events=())

    def friday_seafood(buffer):
        connection = sqlite3.connect(":memory:")
        create_schema(connection)
        run_simulation(
            connection,
            world,
            config,
            f"sat-{buffer}",
            BaselinePolicy(
                config, settings_overrides={"saturday_seafood_buffer": buffer}
            ),
        )
        rows = connection.execute(
            """
            SELECT SUM(o.quantity) FROM purchase_orders o
            JOIN world_daily d ON d.world_id = ? AND d.day_number = o.placed_day
            WHERE o.run_id = ? AND o.vendor_id = 'seafood'
              AND d.day_of_week = 'Friday'
            """,
            (world.world_id, f"sat-{buffer}"),
        ).fetchone()[0]
        connection.close()
        return rows

    assert friday_seafood(0.20) > friday_seafood(0.0)


def test_protein_and_non_protein_safety_buffers_and_overrides():
    config = load_config()
    # Arithmetic check at a fixed 10% general buffer (config is 30%, D56).
    policy = BaselinePolicy(config, settings_overrides={"safety_buffer": 0.10})

    protein_target, protein_safety, _ = policy._order_target(
        100.0,
        is_seafood=True,
        is_protein=True,
    )
    non_protein_target, non_protein_safety, _ = policy._order_target(
        100.0,
        is_seafood=False,
        is_protein=False,
    )

    assert protein_safety == 5.0
    assert protein_target == 105.0
    assert non_protein_safety == 10.0
    assert non_protein_target == 110.0

    protein_cap = policy._order_quantity(
        200.0,
        0.0,
        100.0,
        {"protein": True, "shelf_stable": False},
    )[2]
    non_protein_cap = policy._order_quantity(
        200.0,
        0.0,
        100.0,
        {"protein": False, "shelf_stable": False},
    )[2]
    assert protein_cap == 105.0
    assert non_protein_cap == pytest.approx(110.0)

    no_protein_policy = BaselinePolicy(
        config,
        settings_overrides={"protein_safety_buffer": 0.0},
    )
    _, overridden_safety, _ = no_protein_policy._order_target(
        100.0,
        is_seafood=True,
        is_protein=True,
    )
    assert overridden_safety == 0.0


def test_missing_protein_flag_counts_as_non_protein():
    config = load_config()
    # Arithmetic check at a fixed 10% general buffer (config is 30%, D56).
    policy = BaselinePolicy(config, settings_overrides={"safety_buffer": 0.10})
    target, safety, _ = policy._order_target(
        100.0,
        is_seafood=False,
    )
    assert safety == 10.0
    assert target == 110.0


def _candidate_sell_through(
    policy,
    ingredient_id,
    expected_by_day,
    *,
    candidate_arrival=1,
    on_hand_lots=None,
    closed_days=(),
):
    coverage_end = max(expected_by_day)
    coverage_days = [
        {"day_number": day}
        for day in expected_by_day
        if day not in closed_days
    ]
    usable_by_source, usable_by_supply, usable_by_supply_by_day = (
        policy._usable_supply_details(
            ingredient_id,
            policy.ingredients[ingredient_id],
            min(expected_by_day),
            coverage_end,
            coverage_days,
            expected_by_day,
            on_hand_lots or [],
            [],
            candidate_order={
                "order_line_id": "candidate",
                "quantity": sum(expected_by_day.values()),
                "expected_delivery_day": candidate_arrival,
            },
        )
    )
    sold = usable_by_supply.get(("candidate", "candidate"), 0.0)
    return usable_by_source, sold, usable_by_supply_by_day


def _fresh_chicken_config():
    """Config with chicken as a 3-day fresh item (before D47), for tests of
    the fresh-perishable sell-through logic."""
    config = load_config()
    chicken = config["inventory"]["ingredients"]["chicken"]
    chicken.pop("frozen")
    chicken.pop("thaw_days")
    chicken["shelf_life_days"] = 3
    return config


def test_t8_chicken_order_is_capped_by_three_day_sell_through():
    config = _fresh_chicken_config()
    policy = BaselinePolicy(config)
    forecasts = {day: 100.0 for day in range(1, 9)}
    usable, sellable, sold_by_day = _candidate_sell_through(
        policy, "chicken", forecasts
    )
    target = 880.0
    quantity, capped, cap = policy._order_quantity(
        target,
        usable["on_hand"] + usable["open"],
        sellable,
        policy.ingredients["chicken"],
    )
    assert sellable == 300.0
    assert [
        sold_by_day.get(("candidate", "candidate", day), 0.0)
        for day in range(1, 9)
    ] == [100.0, 100.0, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    assert cap == 315.0
    assert quantity == 315.0
    assert capped is True


def test_t9_existing_expiring_lot_precedes_candidate_in_fifo_cap():
    config = _fresh_chicken_config()
    policy = BaselinePolicy(config)
    forecasts = {day: 100.0 for day in range(1, 9)}
    usable, sellable, sold_by_day = _candidate_sell_through(
        policy,
        "chicken",
        forecasts,
        on_hand_lots=[
            {
                "lot_id": "existing-lot",
                "received_day": 0,
                "quantity": 150.0,
                "last_usable_day": 2,
            }
        ],
    )
    quantity, capped, cap = policy._order_quantity(
        880.0,
        usable["on_hand"] + usable["open"],
        sellable,
        policy.ingredients["chicken"],
    )
    assert usable["on_hand"] == 150.0
    assert sellable == 150.0
    assert [
        sold_by_day.get(("on_hand", "existing-lot", day), 0.0)
        for day in range(1, 4)
    ] == [100.0, 50.0, 0.0]
    assert [
        sold_by_day.get(("candidate", "candidate", day), 0.0)
        for day in range(1, 4)
    ] == [0.0, 50.0, 100.0]
    assert cap == 157.5
    assert quantity == 157.5
    assert capped is True


def test_t10_three_day_salmon_window_cap_does_not_bind():
    config = load_config()
    policy = BaselinePolicy(config)
    forecasts = {day: 100.0 for day in range(1, 4)}
    usable, sellable, _ = _candidate_sell_through(policy, "salmon", forecasts)
    target = 330.0
    quantity, capped, _ = policy._order_quantity(
        target,
        usable["on_hand"] + usable["open"],
        sellable,
        policy.ingredients["salmon"],
    )
    assert sellable == 300.0
    assert quantity == 315.0
    assert capped is True


def test_t11_shelf_stable_arborio_order_is_not_capped():
    config = load_config()
    policy = BaselinePolicy(config)
    quantity, capped, _ = policy._order_quantity(
        880.0, 0.0, 300.0, policy.ingredients["arborio"]
    )
    assert quantity == 880.0
    assert capped is False


def test_t12_closed_sunday_does_not_consume_candidate_lot_before_expiry():
    config = _fresh_chicken_config()
    policy = BaselinePolicy(config)
    forecasts = {1: 100.0, 2: 100.0, 3: 100.0}
    usable, sellable, sold_by_day = _candidate_sell_through(
        policy,
        "chicken",
        forecasts,
        closed_days=(2,),
    )
    assert usable["candidate"] == 200.0
    assert sellable == 200.0
    assert [
        sold_by_day.get(("candidate", "candidate", day), 0.0)
        for day in range(1, 4)
    ] == [100.0, 0.0, 100.0]
    assert 1 + policy.ingredients["chicken"]["shelf_life_days"] - 1 == 3


def test_baseline_cold_start_uses_config_expected_usage():
    config = load_config()
    policy = BaselinePolicy(config)
    start_date = date.fromisoformat(config["world"]["start_date"])
    observation = _observation(1, start_date)
    lines = {line.ingredient_id: line for line in policy.decide(observation)}
    salmon = config["inventory"]["ingredients"]["salmon"]
    expected_usage = 0.0
    for day in observation["calendar"]["horizon"][:2]:
        if not day["is_open"]:
            continue
        for daypart in config["world"]["dayparts"]:
            covers = (
                config["world"]["demand"]["base_covers"]
                * config["world"]["demand"]["daypart_share"][daypart]
                * config["world"]["demand"]["day_of_week_factors"][
                    day["day_of_week"]
                ]
                * config["world"]["demand"]["seasonality"][
                    date.fromisoformat(day["date"]).strftime("%B")
                ]
                * sum(
                    weather["probability"] * weather["demand_factor"]
                    for weather in config["world"]["weather"]["states"].values()
                )
            )
            for item_id, share in config["sales_mix"]["entree"][daypart].items():
                expected_usage += (
                    covers
                    * share
                    * config["inventory"]["recipes"][item_id].get("salmon", 0)
                )
            for course in ("starter", "dessert"):
                for item_id, share in config["sales_mix"][course].items():
                    expected_usage += (
                        covers
                        * config["sales_mix"]["add_on_rates"][daypart][course]
                        * share
                        * config["inventory"]["recipes"][item_id].get("salmon", 0)
                    )
    target = expected_usage * (
        1 + config["baseline"]["protein_safety_buffer"]
    )
    assert salmon["unit"] == "lb"
    assert 0 < lines["salmon"].quantity < target
    assert "capped at" in lines["salmon"].reason


def test_t13_zero_trailing_average_is_floored_at_cover_projection():
    config = load_config()
    policy = BaselinePolicy(config)
    policy._config_expected_usage = lambda ingredient_id, day: 50.0
    observation = _observation(29, date(2027, 1, 29))
    expected, was_floored = policy._expected_usage_with_source(
        "chicken",
        observation["calendar"]["horizon"][0],
        29,
        [],
    )
    assert expected == 50.0
    assert was_floored is True


def test_t14_trailing_average_above_projection_is_preserved():
    config = load_config()
    policy = BaselinePolicy(config)
    policy._config_expected_usage = lambda ingredient_id, day: 50.0
    observation = _observation(29, date(2027, 1, 29))
    sales_history = [
        {
            "day_number": day_number,
            "item_id": "filet_mignon",
            "quantity": 160.0,
        }
        for day_number in (1, 8, 15, 22)
    ]
    expected, was_floored = policy._expected_usage_with_source(
        "tenderloin",
        observation["calendar"]["horizon"][0],
        29,
        sales_history,
    )
    assert expected == 80.0
    assert was_floored is False


def test_t15_closed_day_usage_is_zero_despite_history_and_projection():
    config = load_config()
    policy = BaselinePolicy(config)
    policy._config_expected_usage = lambda ingredient_id, day: 50.0
    observation = _observation(31, date(2027, 1, 31))
    calendar_day = observation["calendar"]["horizon"][0]
    assert calendar_day["is_open"] is False
    expected, was_floored = policy._expected_usage_with_source(
        "chicken",
        calendar_day,
        31,
        [{"day_number": 3, "item_id": "roasted_half_chicken", "quantity": 1000}],
    )
    assert expected == 0.0
    assert was_floored is False


def test_t16_cold_start_remains_config_projection_even_with_sales_history():
    config = load_config()
    policy = BaselinePolicy(config)
    policy._config_expected_usage = lambda ingredient_id, day: 50.0
    observation = _observation(8, date(2027, 1, 8))
    expected, was_floored = policy._expected_usage_with_source(
        "chicken",
        observation["calendar"]["horizon"][0],
        8,
        [{"day_number": 1, "item_id": "roasted_half_chicken", "quantity": 1000}],
    )
    assert expected == 50.0
    assert was_floored is False


def test_t17_reason_reports_projection_floor_only_when_it_applies():
    config = _fresh_chicken_config()
    policy = BaselinePolicy(config)
    observation = _observation(29, date(2027, 1, 29))
    policy._config_expected_usage = lambda ingredient_id, day: (
        50.0 if ingredient_id == "chicken" else 0.0
    )
    lines = {line.ingredient_id: line for line in policy.decide(observation)}
    # Friday order with Monday/Wednesday/Friday meat deliveries (D45): the
    # window runs to the day before Wednesday's delivery, so Friday, Saturday,
    # Monday and Tuesday (Sunday closed).
    assert "forecast floored at projection on 4 of 4 days" in lines["chicken"].reason

    daily_chicken_usage = 100.0
    chicken_per_plate = config["inventory"]["recipes"][
        "roasted_half_chicken"
    ]["chicken"]
    start_date = date.fromisoformat(config["world"]["start_date"])
    sales_history = [
        {
            "day_number": day_number,
            "item_id": "roasted_half_chicken",
            "quantity": daily_chicken_usage / chicken_per_plate,
        }
        for day_number in range(1, 29)
        if (start_date + timedelta(days=day_number - 1)).strftime("%A") != "Sunday"
    ]
    observation = _observation(
        29,
        date(2027, 1, 29),
        history=sales_history,
    )
    policy._config_expected_usage = lambda ingredient_id, day: 0.0
    lines = {line.ingredient_id: line for line in policy.decide(observation)}
    assert "forecast floored at projection" not in lines["chicken"].reason


def test_baseline_deliveries_are_never_scheduled_for_closed_days():
    config = _config(day_count=42, base_covers=70)
    world = generate_world(1002, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection, world, config, "closed-delivery-days", BaselinePolicy(config)
    )
    planned_days = connection.execute(
        "SELECT vendor_id, planned_delivery_day FROM purchase_orders "
        "WHERE run_id = 'closed-delivery-days' AND planned_delivery_day <= ?",
        (len(world.daily),),
    ).fetchall()
    assert planned_days
    world_vendor = {
        (row["day_number"], row["vendor_id"]): row["is_delivery_day"]
        for row in world.vendor_daily
    }
    assert all(world_vendor[(day, vendor)] == 1 for vendor, day in planned_days)
    reasons = connection.execute(
        "SELECT reason FROM decisions WHERE run_id = 'closed-delivery-days'"
    ).fetchall()
    assert reasons
    assert all(reason and reason.strip() for (reason,) in reasons)
    order_reasons = connection.execute(
        "SELECT reason FROM purchase_orders WHERE run_id = 'closed-delivery-days'"
    ).fetchall()
    assert all(
        reason.startswith(("par: expected ", "par (frozen): expected "))
        for (reason,) in order_reasons
    )
    connection.close()


def test_baseline_is_deterministic_for_same_seed():
    config = _config(day_count=35, base_covers=35)
    world = generate_world(1003, config)
    outcomes = []
    for run_id in ("baseline-repeat-a", "baseline-repeat-b"):
        connection = sqlite3.connect(":memory:")
        create_schema(connection)
        metrics = run_simulation(
            connection, world, config, run_id, BaselinePolicy(config)
        )
        outcomes.append(
            (
                {key: value for key, value in metrics.items() if key != "run_id"},
                _operational_result(connection, run_id),
            )
        )
        connection.close()
    assert outcomes[0] == outcomes[1]


def test_sell_through_cap_keeps_the_saturday_seafood_amount():
    # D43: the cap is sellable x (1 + safety buffer) + Saturday amount.
    policy = BaselinePolicy(load_config())
    ingredient = {"protein": True, "shelf_stable": False}
    quantity, capped, cap = policy._order_quantity(200.0, 0.0, 100.0, ingredient, 8.0)
    assert cap == pytest.approx(113.0)
    assert quantity == pytest.approx(113.0) and capped
    assert policy._order_quantity(200.0, 0.0, 100.0, ingredient)[2] == 105.0
