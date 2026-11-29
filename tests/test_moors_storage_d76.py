import hashlib
import json
import sqlite3

import pytest

from simulator.baseline import BaselinePolicy
from simulator.config import load_config
from simulator.database import create_schema, persist_world
from simulator.events import events_from_dicts
from simulator.inventory import (
    _add_lot,
    _apply_pulls,
    _expire_lots,
    _finish_thawing,
    _is_usable,
    _observe,
    _opening_split,
    _quantity_on_hand,
    _receive_deliveries,
    _storage_area,
    _storage_capacities,
    _validate_inventory_config,
    needs_thaw_pull,
)
from simulator.policy import PullLine
from simulator.world import generate_world


V1_VENDOR_ROWS_SHA256 = "af0f14d2946ed4da1c27312f2c3ead2e49fcdb2622a4271143424cb3e671b62b"


def _register_run(connection, run_id, world_id="test-world", seed=1001):
    connection.execute(
        "INSERT INTO simulation_worlds VALUES (?, ?, 'development', 'test-config')",
        (world_id, seed),
    )
    connection.execute(
        """
        INSERT INTO simulation_runs (
            run_id, world_id, seed, seed_set, policy, scenario, config_hash,
            code_version, benchmark_version
        ) VALUES (?, ?, ?, 'development', 'test', 'base', 'test-config', 'test', NULL)
        """,
        (run_id, world_id, seed),
    )


def _moors_config(day_count=20):
    config = load_config(menu_profile="moors_v2")
    config["world"]["day_count"] = day_count
    config["world"]["policy_days"] = day_count - 1
    return config


def _make_world(config, seed=1001):
    return generate_world(seed, config, events=(), allow_preview=True)


def _delivery_setup(config, world, ingredient_id, vendor_id, due_day, quantity=10.0):
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_id = "d76-test"
    _register_run(connection, run_id, world.world_id, world.seed)
    order_line_id = "d76-test-order"
    ingredient = config["inventory"]["ingredients"][ingredient_id]
    connection.execute(
        """
        INSERT INTO purchase_orders (
            order_line_id, order_id, run_id, ingredient_id, vendor_id, quantity,
            unit_cost, placed_day, planned_delivery_day, actual_delivery_day,
            status, reason, observation_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, NULL, 'pending', 'test', 'test')
        """,
        (
            order_line_id,
            "d76-test-order",
            run_id,
            ingredient_id,
            vendor_id,
            quantity,
            ingredient["unit_cost"],
            due_day,
        ),
    )
    vendor_rows = {
        (row["day_number"], row["vendor_id"]): dict(row)
        for row in world.vendor_daily
    }
    same_day_late_rows = {
        (row["day_number"], row["vendor_id"]): dict(row)
        for row in world.vendor_same_day_late
    }
    lots = {key: [] for key in config["inventory"]["ingredients"]}
    counters = [[0] for _ in range(4)]
    capacities = {key: 1e6 for key in config["inventory"]["ingredients"]}
    return {
        "connection": connection,
        "run_id": run_id,
        "vendor_rows": vendor_rows,
        "same_day_late_rows": same_day_late_rows,
        "world_daily": {row["day_number"]: row for row in world.daily},
        "lots": lots,
        "counters": counters,
        "capacities": capacities,
        "hotshots": [],
        "order_line_id": order_line_id,
    }


def _receive(config, world, setup, day, delivery_time):
    _receive_deliveries(
        setup["connection"],
        setup["run_id"],
        day,
        config,
        {vendor["vendor_id"]: vendor for vendor in config["vendors"]},
        setup["vendor_rows"],
        setup["world_daily"],
        setup["lots"],
        setup["counters"][0],
        setup["counters"][1],
        setup["counters"][2],
        setup["hotshots"],
        setup["capacities"],
        setup["same_day_late_rows"],
        delivery_time=delivery_time,
    )


def _set_delivery_outcome(setup, day, vendor_id, *, next_day_miss=0, same_day_late=0):
    setup["vendor_rows"][(day, vendor_id)].update(
        is_late=next_day_miss,
        is_short=0,
        fill_fraction=1.0,
        hotshot_recovers=0,
    )
    setup["same_day_late_rows"][(day, vendor_id)]["is_same_day_late"] = same_day_late


def _observation(config, world, setup, day):
    return _observe(
        setup["run_id"],
        day,
        world.daily[day - 1],
        config,
        setup["lots"],
        [],
        setup["connection"],
        setup["capacities"],
    )


def test_storage_areas_and_lighthouse_no_floor_are_profile_aware():
    config = _moors_config()
    _validate_inventory_config(config)
    ingredients = config["inventory"]["ingredients"]
    capacities = _storage_capacities(
        config, {ingredient_id: 1.0 for ingredient_id in ingredients}
    )

    assert _storage_area(ingredients["ING-54"]) == "dry"
    assert capacities["ING-54"] == 14
    assert _storage_area(ingredients["ING-01"]) == "freezer"
    assert capacities["ING-01"] == 7
    assert _storage_area(ingredients["ING-11"]) == "cooler"
    assert capacities["ING-11"] == 7

    v1 = load_config()
    for ingredient in v1["inventory"]["ingredients"].values():
        expected = (
            "freezer"
            if ingredient.get("frozen", False)
            else "dry"
            if ingredient.get("shelf_stable", False)
            else "cooler"
        )
        assert _storage_area(ingredient) == expected

    recipe_ingredients = {
        ingredient_id
        for recipe in config["inventory"]["recipes"].values()
        for ingredient_id in recipe
    }
    assert set(config["lighthouse"]["no_floor_ingredients"]).isdisjoint(
        recipe_ingredients
    )


@pytest.mark.parametrize(
    ("ingredient_id", "thaw_days", "shelf_life_days"),
    [("ING-01", 2, 5), ("ING-02", 1, 4)],
)
def test_pull_to_thaw_usable_window(ingredient_id, thaw_days, shelf_life_days):
    config = _moors_config()
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    _register_run(connection, "thaw-test")
    lots = {ingredient_id: []}
    ingredient = config["inventory"]["ingredients"][ingredient_id]
    _add_lot(
        connection,
        "thaw-test",
        ingredient_id,
        10,
        ingredient["unit_cost"],
        1,
        config,
        [0],
        lots,
        state="frozen",
    )
    assert needs_thaw_pull(ingredient)
    _apply_pulls(
        connection,
        "thaw-test",
        10,
        [PullLine(ingredient_id, 10, "test pull")],
        config,
        lots,
        [1],
    )
    pulled = lots[ingredient_id][0]
    assert pulled["usable_from_day"] == 10 + thaw_days
    assert pulled["last_usable_day"] == 10 + shelf_life_days - 1

    _finish_thawing(connection, 10 + thaw_days - 1, lots)
    assert not _is_usable(pulled)
    _finish_thawing(connection, 10 + thaw_days, lots)
    assert _is_usable(pulled)
    assert _quantity_on_hand(lots, ingredient_id) == 10
    assert pulled["last_usable_day"] == 10 + shelf_life_days - 1

    _expire_lots(connection, "thaw-test", 10 + shelf_life_days, lots, [0])
    assert pulled["quantity"] == 0
    connection.close()


@pytest.mark.parametrize("ingredient_id", ["ING-07", "ING-09", "ING-10"])
def test_usable_from_frozen_items_serve_and_expire_without_thaw(ingredient_id):
    config = _moors_config()
    ingredient = config["inventory"]["ingredients"][ingredient_id]
    assert not needs_thaw_pull(ingredient)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    _register_run(connection, "freezer-ready")
    lots = {ingredient_id: []}
    lot = _add_lot(
        connection,
        "freezer-ready",
        ingredient_id,
        4,
        ingredient["unit_cost"],
        5,
        config,
        [0],
        lots,
    )

    assert lot["state"] == "frozen"
    assert lot["last_usable_day"] == 5 + ingredient["frozen_shelf_life_days"] - 1
    assert _is_usable(lot)
    assert _quantity_on_hand(lots, ingredient_id) == 4
    with pytest.raises(ValueError, match="does not require a thaw pull"):
        from simulator.inventory import _validate_pulls

        _validate_pulls(
            [PullLine(ingredient_id, 1, "invalid pull")], config, lots
        )

    _expire_lots(
        connection,
        "freezer-ready",
        lot["last_usable_day"] + 1,
        lots,
        [0],
    )
    assert lot["quantity"] == 0
    connection.close()


def test_opening_stock_and_baseline_do_not_pull_zero_thaw_freezer_items():
    config = _moors_config()
    world = _make_world(config)
    ingredient_id = "ING-07"
    ready, frozen = _opening_split(config, world)[ingredient_id]
    assert ready == 0
    assert frozen > 0

    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    _register_run(connection, "baseline")
    lots = {key: [] for key in config["inventory"]["ingredients"]}
    ingredient = config["inventory"]["ingredients"][ingredient_id]
    _add_lot(
        connection,
        "baseline",
        ingredient_id,
        1000,
        ingredient["unit_cost"],
        1,
        config,
        [0],
        lots,
    )
    observation = _observation(config, world, {
        "run_id": "baseline",
        "connection": connection,
        "lots": lots,
        "capacities": {key: 1e6 for key in lots},
    }, 1)
    decisions = BaselinePolicy(config).decide(observation)
    assert BaselinePolicy(config)._is_long_life(ingredient)
    assert all(
        not isinstance(line, PullLine) or line.ingredient_id != ingredient_id
        for line in decisions
    )
    connection.close()


def test_d76_world_rates_new_schema_and_v1_vendor_rows():
    config = _moors_config(day_count=395)
    world = _make_world(config)
    vendor_rows = {
        (row["day_number"], row["vendor_id"]): row for row in world.vendor_daily
    }
    same_day_rows = {
        (row["day_number"], row["vendor_id"]): row
        for row in world.vendor_same_day_late
    }
    delivery_keys = [
        key for key, row in vendor_rows.items() if row["is_delivery_day"]
    ]
    misses = sum(vendor_rows[key]["is_late"] for key in delivery_keys)
    same_day_lates = sum(
        same_day_rows[key]["is_same_day_late"] for key in delivery_keys
    )
    assert same_day_lates / len(delivery_keys) == pytest.approx(0.05, abs=0.02)
    assert misses / len(delivery_keys) == pytest.approx(0.01, abs=0.01)
    assert all(
        not (
            vendor_rows[key]["is_late"]
            and same_day_rows[key]["is_same_day_late"]
        )
        for key in delivery_keys
    )
    assert len(world.vendor_same_day_late) == len(world.vendor_daily)

    v1_world = generate_world(1001, load_config(), events=())
    serialized_vendor_rows = json.dumps(
        v1_world.vendor_daily,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    assert hashlib.sha256(serialized_vendor_rows).hexdigest() == V1_VENDOR_ROWS_SHA256

    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    purchase_order_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(purchase_orders)")
    }
    assert "late_type" not in purchase_order_columns
    persist_world(connection, v1_world, "v1-d76-schema")
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM world_vendor_same_day_late"
        ).fetchone()[0]
        == 0
    )
    connection.close()


def test_d76_event_rate_targets_and_next_day_miss_precedence():
    config = _moors_config(day_count=8)
    event = {
        "event_id": "force-v2-failures",
        "start_day": 1,
        "end_day": 1,
        "impacts": [
            {
                "target": "vendor.VND-02.next_day_miss_rate",
                "operation": "set",
                "value": 1.0,
            },
            {
                "target": "vendor.VND-02.same_day_late_rate",
                "operation": "set",
                "value": 1.0,
            },
        ],
    }
    events = events_from_dicts([event], config)
    world = generate_world(1001, config, events=events, allow_preview=True)
    vendor_row = next(
        row
        for row in world.vendor_daily
        if row["day_number"] == 1 and row["vendor_id"] == "VND-02"
    )
    same_day_row = next(
        row
        for row in world.vendor_same_day_late
        if row["day_number"] == 1 and row["vendor_id"] == "VND-02"
    )
    assert vendor_row["is_late"] == 1
    assert same_day_row["is_same_day_late"] == 0
    impact_metrics = {
        row["metric"]: row for row in world.realized_impacts
    }
    assert impact_metrics["VND-02_next_day_miss_days"]["with_events"] == 1
    assert impact_metrics["VND-02_same_day_late_days"]["with_events"] == 0


def test_same_day_late_timing_and_observation_fields():
    config = _moors_config(day_count=10)
    world = _make_world(config)

    morning_setup = _delivery_setup(config, world, "ING-34", "VND-02", 1)
    _set_delivery_outcome(
        morning_setup, 1, "VND-02", same_day_late=1
    )
    _receive(config, world, morning_setup, 1, "morning")
    assert _quantity_on_hand(morning_setup["lots"], "ING-34") == 0
    lunch_observation = _observation(config, world, morning_setup, 1)
    late_order = lunch_observation["open_orders"][0]
    assert late_order["status"] == "late"
    assert late_order["late_type"] == "same_day_late"
    _receive(config, world, morning_setup, 1, "late_morning")
    assert _quantity_on_hand(morning_setup["lots"], "ING-34") == 0
    _receive(config, world, morning_setup, 1, "afternoon")
    assert _quantity_on_hand(morning_setup["lots"], "ING-34") == 10

    afternoon_setup = _delivery_setup(config, world, "ING-14", "VND-01", 4)
    _set_delivery_outcome(
        afternoon_setup, 4, "VND-01", same_day_late=1
    )
    _receive(config, world, afternoon_setup, 4, "morning")
    _receive(config, world, afternoon_setup, 4, "afternoon")
    assert _quantity_on_hand(afternoon_setup["lots"], "ING-14") == 0
    assert afternoon_setup["connection"].execute(
        "SELECT status, actual_delivery_day FROM purchase_orders"
    ).fetchone() == ("late_same_day", 5)

    _receive(config, world, afternoon_setup, 5, "morning")
    next_day_observation = _observation(config, world, afternoon_setup, 5)
    late_order = next_day_observation["open_orders"][0]
    assert late_order["status"] == "late"
    assert late_order["late_type"] == "same_day_late"
    assert late_order["expected_delivery_day"] == 5
    _receive(config, world, afternoon_setup, 5, "late_morning")
    assert _quantity_on_hand(afternoon_setup["lots"], "ING-14") == 10

    morning_setup["connection"].close()
    afternoon_setup["connection"].close()


def test_next_day_miss_arrives_on_the_vendor_next_delivery_day():
    config = _moors_config(day_count=10)
    world = _make_world(config)
    setup = _delivery_setup(config, world, "ING-14", "VND-01", 4)
    _set_delivery_outcome(setup, 4, "VND-01", next_day_miss=1)

    _receive(config, world, setup, 4, "afternoon")
    assert setup["connection"].execute(
        "SELECT status, actual_delivery_day FROM purchase_orders"
    ).fetchone() == ("late", 6)
    _receive(config, world, setup, 5, "afternoon")
    assert _quantity_on_hand(setup["lots"], "ING-14") == 0
    _receive(config, world, setup, 6, "afternoon")
    assert _quantity_on_hand(setup["lots"], "ING-14") == 10
    assert setup["connection"].execute(
        "SELECT status, actual_delivery_day FROM purchase_orders"
    ).fetchone() == ("delivered", 6)
    setup["connection"].close()


def test_default_preview_guard_remains_and_allow_preview_is_test_only():
    config = _moors_config(day_count=8)
    with pytest.raises(NotImplementedError, match="data preview"):
        generate_world(1001, config, events=())
    world = generate_world(1001, config, events=(), allow_preview=True)
    assert len(world.daily) == 8
