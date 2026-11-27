import copy
import sqlite3
from dataclasses import replace
from decimal import Decimal, ROUND_HALF_EVEN

import pytest

from simulator import (
    OrderLine,
    World,
    create_schema,
    generate_world,
    load_config,
    persist_world,
    run_simulation,
    evaluate_run,
)
from simulator.inventory import (
    _add_lot,
    _average_daily_use,
    _expire_lots,
    _receive_quantity_at_door,
    _opening_split,
    _starting_quantities,
    _storage_capacities,
    _unavailable_result,
    _validate_inventory_config,
)


class FixedPolicy:
    def __init__(self, quantities=None, name="fixed"):
        self.quantities = quantities or {}
        self.name = name
        self.observations = []

    def decide(self, observation):
        self.observations.append(copy.deepcopy(observation))
        return [
            OrderLine(ingredient_id, quantity, "test fixed order")
            for ingredient_id, quantity in self.quantities.items()
            if quantity > 0
        ]


class DayFourPolicy(FixedPolicy):
    def decide(self, observation):
        self.observations.append(copy.deepcopy(observation))
        if observation["day_number"] < 4:
            return []
        return [
            OrderLine(ingredient_id, quantity, "test order after day three")
            for ingredient_id, quantity in self.quantities.items()
        ]


class FirstDayOrderPolicy(FixedPolicy):
    def decide(self, observation):
        self.observations.append(copy.deepcopy(observation))
        if observation["day_number"] != 1:
            return []
        return [
            OrderLine(ingredient_id, quantity, "test first-day order")
            for ingredient_id, quantity in self.quantities.items()
        ]


def _small_config(day_count=5, base_covers=40):
    config = load_config()
    config["world"]["day_count"] = day_count
    config["world"]["policy_days"] = (
        day_count if day_count == 365 else min(365, day_count - 1)
    )
    config["world"]["start_date"] = "2027-01-02"
    config["world"]["demand"]["base_covers"] = base_covers
    return config


def _world(config, seed=1001):
    return generate_world(seed, config)


def test_storage_capacity_uses_derived_area_and_shared_daily_use():
    config = load_config()
    capacities = _storage_capacities(
        config, {"arborio": 2.0, "salmon": 2.0, **{
            ingredient_id: 0.0
            for ingredient_id in config["inventory"]["ingredients"]
            if ingredient_id not in {"arborio", "salmon"}
        }}
    )

    assert capacities["arborio"] == 28.0
    assert capacities["salmon"] == 14.0


def test_config_marks_exact_protein_set_and_validates_boolean_flag():
    config = load_config()
    ingredients = config["inventory"]["ingredients"]
    proteins = {
        ingredient_id
        for ingredient_id, ingredient in ingredients.items()
        if ingredient.get("protein", False)
    }
    assert proteins == {
        "tuna",
        "calamari",
        "salmon",
        "tenderloin",
        "short_rib",
        "chicken",
    }
    _validate_inventory_config(config)

    invalid = copy.deepcopy(config)
    invalid["inventory"]["ingredients"]["salmon"]["protein"] = "yes"
    with pytest.raises(ValueError, match="protein flag must be boolean"):
        _validate_inventory_config(invalid)


def test_seed_1001_opening_inventory_matches_pre_capacity_values():
    config = load_config()
    config["world"]["day_count"] = 395
    config["world"]["policy_days"] = 365
    quantities = _starting_quantities(config, _world(config))
    expected = {
        "arborio": 19.551538157556,
        "arugula": 12.723218006334,
        "burrata": 31.561952172830,
        "butter": 35.707301237894,
        "calamari": 33.666082317685,
        "chicken": 229.136334759646,
        "chocolate": 10.025996842404,
        "cream": 20.564897783875,
        "eggs": 293.799685226286,
        "herbs": 56.907797062621,
        "lemons": 179.022858338826,
        "mushrooms": 34.394296715595,
        "parmesan": 5.865461447267,
        "potatoes": 182.579059119936,
        "salmon": 76.733056586817,
        "short_rib": 101.339789585209,
        "sugar": 6.623234277709,
        "tenderloin": 54.536612450161,
        "tomatoes": 18.937171303698,
        "tuna": 15.780976086415,
    }

    # The values above are two days of average use (the pre-D48 rule).
    # D48: orders come in before opening day. Day 1 is a Friday; a day-1
    # meat order lands Monday afternoon (D45, D46), so meat-vendor items
    # cover Friday, Saturday and Monday lunch: 3 days. Chicken (D47) opens
    # with 2 days thawed plus a full 7-day freezer. Seafood and produce
    # deliver the next morning, so they keep 2 days.
    meat_items = {"tenderloin", "short_rib", "arborio", "chocolate", "sugar"}
    expected = {
        key: value * (1.5 if key in meat_items else 4.5 if key == "chicken" else 1.0)
        for key, value in expected.items()
    }
    assert quantities == pytest.approx(expected)
    split = _opening_split(config, _world(config))
    assert split["chicken"] == pytest.approx((229.136334759646, 229.136334759646 * 3.5))
    assert all(frozen == 0 for key, (_, frozen) in split.items() if key != "chicken")


def _door_test_setup(run_id, ingredient_id, initial_lots):
    config = load_config()
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    world = _world(config)
    persist_world(connection, world, run_id)
    connection.execute(
        """
        INSERT INTO purchase_orders (
            order_line_id, order_id, run_id, ingredient_id, vendor_id,
            quantity, unit_cost, placed_day, planned_delivery_day,
            actual_delivery_day, status, reason, observation_hash
        ) VALUES (?, ?, ?, ?, ?, 10, ?, 1, 2, NULL, 'pending', 'test', 'hash')
        """,
        (
            f"{run_id}-order-line",
            f"{run_id}-order",
            run_id,
            ingredient_id,
            config["inventory"]["ingredients"][ingredient_id]["vendor_id"],
            config["inventory"]["ingredients"][ingredient_id]["unit_cost"],
        ),
    )
    lots = {ingredient_id: []}
    lot_counter = [0]
    for quantity, received_day in initial_lots:
        _add_lot(
            connection,
            run_id,
            ingredient_id,
            quantity,
            config["inventory"]["ingredients"][ingredient_id]["unit_cost"],
            received_day,
            config,
            lot_counter,
            lots,
        )
    return config, connection, lots, lot_counter


@pytest.mark.parametrize("stage", ["regular", "hotshot"])
def test_delivery_door_accepts_only_remaining_capacity(stage):
    config, connection, lots, lot_counter = _door_test_setup(
        "capacity-door", "arborio", [(20.0, 1)]
    )
    capacity = {"arborio": 28.0}

    accepted, refused = _receive_quantity_at_door(
        connection,
        "capacity-door",
        "capacity-door-order-line",
        "arborio",
        10.0,
        3.0,
        2,
        stage,
        config,
        capacity,
        lots,
        lot_counter,
        [0],
        [0],
    )

    assert accepted == 8.0
    assert refused == 2.0
    assert connection.execute(
        "SELECT SUM(quantity * unit_cost) FROM deliveries WHERE run_id = ?",
        ("capacity-door",),
    ).fetchone()[0] == pytest.approx(24.0)
    assert connection.execute(
        """
        SELECT quantity, reason FROM refused_deliveries WHERE run_id = ?
        """,
        ("capacity-door",),
    ).fetchone() == (
        2.0,
        "refused: shelf full (capacity 28)",
    )
    connection.close()


def test_expired_lots_are_removed_before_delivery_capacity_check():
    config, connection, lots, lot_counter = _door_test_setup(
        "capacity-expiry", "salmon", [(6.0, 1), (14.0, 2)]
    )
    waste_counter = [0]
    _expire_lots(connection, "capacity-expiry", 4, lots, waste_counter)

    accepted, refused = _receive_quantity_at_door(
        connection,
        "capacity-expiry",
        "capacity-expiry-order-line",
        "salmon",
        10.0,
        16.0,
        4,
        "regular",
        config,
        {"salmon": 28.0},
        lots,
        lot_counter,
        [0],
        [0],
    )

    assert waste_counter == [1]
    assert accepted == 10.0
    assert refused == 0.0
    assert sum(lot["quantity"] for lot in lots["salmon"]) == 24.0
    assert connection.execute(
        "SELECT SUM(quantity * unit_cost) FROM deliveries WHERE run_id = ?",
        ("capacity-expiry",),
    ).fetchone()[0] == pytest.approx(160.0)
    connection.close()


def test_fixed_policy_cannot_hold_more_than_storage_capacity():
    config = _small_config(day_count=10, base_covers=40)
    config["world"]["policy_days"] = 10
    world = _world(config)
    world = replace(
        world,
        vendor_daily=tuple(
            {
                **row,
                "is_short": 0,
                "is_late": 0,
                "fill_fraction": 1.0,
                "hotshot_recovers": 0,
            }
            if row["vendor_id"] == "meat_dry_goods"
            else row
            for row in world.vendor_daily
        ),
    )
    average_daily_use = _average_daily_use(config, world)
    arborio_capacity = _storage_capacities(config, average_daily_use)["arborio"]
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    policy = FixedPolicy({"arborio": 1000.0}, name="fixed-arborio")

    run_simulation(connection, world, config, "fixed-arborio-capacity", policy)

    maximum_on_hand = connection.execute(
        """
        SELECT MAX(quantity) FROM inventory_daily
        WHERE run_id = ? AND ingredient_id = 'arborio'
        """,
        ("fixed-arborio-capacity",),
    ).fetchone()[0]
    order_quantities = connection.execute(
        """
        SELECT quantity FROM purchase_orders
        WHERE run_id = ? AND ingredient_id = 'arborio'
        """,
        ("fixed-arborio-capacity",),
    ).fetchall()
    accepted_and_refused = connection.execute(
        """
        SELECT p.quantity,
            COALESCE((
                SELECT SUM(d.quantity) FROM deliveries d
                WHERE d.order_line_id = p.order_line_id
            ), 0) +
            COALESCE((
                SELECT SUM(r.quantity) FROM refused_deliveries r
                WHERE r.order_line_id = p.order_line_id
            ), 0)
        FROM purchase_orders p
        WHERE p.run_id = ? AND p.ingredient_id = 'arborio'
            AND p.status = 'delivered'
        """,
        ("fixed-arborio-capacity",),
    ).fetchall()
    refused_quantity = connection.execute(
        """
        SELECT COALESCE(SUM(quantity), 0) FROM refused_deliveries
        WHERE run_id = ? AND ingredient_id = 'arborio'
        """,
        ("fixed-arborio-capacity",),
    ).fetchone()[0]
    accepted_cost = connection.execute(
        """
        SELECT COALESCE(SUM(quantity * unit_cost), 0) FROM deliveries
        WHERE run_id = ? AND ingredient_id = 'arborio'
        """,
        ("fixed-arborio-capacity",),
    ).fetchone()[0]
    metrics = evaluate_run(
        connection, "fixed-arborio-capacity", config
    )
    assert maximum_on_hand <= arborio_capacity + 1e-9
    assert len(order_quantities) == 10
    assert all(quantity == 1000.0 for (quantity,) in order_quantities)
    assert accepted_and_refused
    assert all(
        delivered_total == pytest.approx(order_quantity)
        for order_quantity, delivered_total in accepted_and_refused
    )
    assert refused_quantity > 0
    # D59: this policy orders only arborio, so other staples run out and are
    # topped up during service; those top-ups are purchases too.
    top_up_cost = connection.execute(
        "SELECT COALESCE(SUM(quantity * unit_cost), 0) FROM staple_top_ups WHERE run_id = ?",
        ("fixed-arborio-capacity",),
    ).fetchone()[0]
    assert top_up_cost > 0
    assert metrics["purchases"] == pytest.approx(round(accepted_cost + top_up_cost, 2))
    assert policy.observations[0]["inventory"]["arborio"][
        "storage_capacity"
    ] == arborio_capacity
    connection.close()


def _change_vendor_day(world, day_number, vendor_id, **changes):
    vendor_rows = tuple(
        {**row, **changes}
        if row["day_number"] == day_number and row["vendor_id"] == vendor_id
        else row
        for row in world.vendor_daily
    )
    return replace(world, vendor_daily=vendor_rows)


def _operational_snapshot(connection, run_id):
    snapshot = {}
    for table, columns, order_by in (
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
            "item_stockouts",
            "item_id, day_number, daypart, guest_index",
            "day_number, daypart, item_id",
        ),
        (
            "substitutions",
            "day_number, daypart, guest_index, course, original_item, "
            "result_item, outcome, decision_u, pick_u",
            "day_number, daypart, guest_index, course",
        ),
        (
            "purchase_orders",
            "ingredient_id, vendor_id, quantity, unit_cost, placed_day, "
            "planned_delivery_day, actual_delivery_day, status, reason",
            "placed_day, ingredient_id, order_line_id",
        ),
        (
            "deliveries",
            "ingredient_id, delivery_day, stage, quantity, unit_cost",
            "delivery_day, ingredient_id, stage",
        ),
        (
            "refused_deliveries",
            "ingredient_id, delivery_day, stage, quantity, unit_cost, reason",
            "delivery_day, ingredient_id, stage",
        ),
        (
            "waste_log",
            "day_number, ingredient_id, quantity, unit_cost, cost, reason",
            "day_number, ingredient_id, waste_id",
        ),
    ):
        snapshot[table] = connection.execute(
            f"SELECT {columns} FROM {table} WHERE run_id = ? ORDER BY {order_by}",
            (run_id,),
        ).fetchall()
    return snapshot


def test_determinism_world_independence_and_policy_observation_isolation():
    config = _small_config(day_count=4, base_covers=20)
    world = _world(config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)

    first_policy = FixedPolicy({"tuna": 1.0}, name="one")
    second_policy = FixedPolicy({"tuna": 1.0}, name="one")
    first_result = run_simulation(
        connection, world, config, "determinism-1", first_policy
    )
    second_result = run_simulation(
        connection, world, config, "determinism-2", second_policy
    )

    assert {
        key: value for key, value in first_result.items() if key != "run_id"
    } == {
        key: value for key, value in second_result.items() if key != "run_id"
    }
    assert _operational_snapshot(connection, "determinism-1") == _operational_snapshot(
        connection, "determinism-2"
    )
    assert first_policy.observations
    assert not {
        "world",
        "world_id",
        "actual_weather",
        "true_lunch_covers",
        "true_dinner_covers",
    }.intersection(first_policy.observations[0])

    before = {}
    for table in ("world_daily", "world_vendor_daily", "world_guests"):
        before[table] = connection.execute(
            f"SELECT * FROM {table} WHERE world_id = ? ORDER BY 1, 2, 3, 4",
            (world.world_id,),
        ).fetchall()
    run_simulation(
        connection, world, config, "different-policy", FixedPolicy({}, name="none")
    )
    after = {}
    for table in ("world_daily", "world_vendor_daily", "world_guests"):
        after[table] = connection.execute(
            f"SELECT * FROM {table} WHERE world_id = ? ORDER BY 1, 2, 3, 4",
            (world.world_id,),
        ).fetchall()
    assert before == after


def test_under_ordering_stockouts_and_lost_sales_while_over_ordering_wastes_more():
    config = _small_config(day_count=7, base_covers=40)
    world = _world(config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)

    under = run_simulation(
        connection, world, config, "under-order", FixedPolicy({}, name="under")
    )
    over = run_simulation(
        connection,
        world,
        config,
        "over-order",
        FixedPolicy(
            {ingredient: 100.0 for ingredient in config["inventory"]["ingredients"]},
            name="over",
        ),
    )
    under_stockouts = connection.execute(
        "SELECT COUNT(*) FROM item_stockouts WHERE run_id = 'under-order'"
    ).fetchone()[0]
    under_sales = connection.execute(
        "SELECT SUM(quantity) FROM sales_daily WHERE run_id = 'under-order'"
    ).fetchone()[0]
    over_sales = connection.execute(
        "SELECT SUM(quantity) FROM sales_daily WHERE run_id = 'over-order'"
    ).fetchone()[0]
    assert under_stockouts > 0
    assert over_sales > under_sales
    assert over["waste_cost"] > under["waste_cost"]
    assert under["revenue"] < over["revenue"]


@pytest.mark.parametrize(
    ("outcomes", "expected_regular", "expected_hotshot", "expected_day"),
    [
        ({"is_late": 1}, 1.0, 0.0, 4),
        ({"is_short": 1, "fill_fraction": 0.5}, 0.5, 0.0, 3),
        (
            {"is_short": 1, "fill_fraction": 0.5, "hotshot_recovers": 1},
            0.5,
            0.5,
            3,
        ),
    ],
)
def test_late_short_and_hotshot_deliveries(
    outcomes, expected_regular, expected_hotshot, expected_day
):
    config = _small_config(day_count=5, base_covers=40)
    config["inventory"]["starting_inventory_days"] = 0
    world = _world(config)
    world = _change_vendor_day(
        world,
        3,
        "seafood",
        is_short=0,
        fill_fraction=1.0,
        is_late=0,
        hotshot_recovers=0,
    )
    world = _change_vendor_day(world, 3, "seafood", **outcomes)
    if outcomes.get("is_late"):
        world = _change_vendor_day(
            world,
            4,
            "seafood",
            is_short=0,
            fill_fraction=1.0,
            hotshot_recovers=0,
        )
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection,
        world,
        config,
        "delivery-case",
        FirstDayOrderPolicy({"tuna": 1.0}, name="delivery test"),
    )
    order = connection.execute(
        """
        SELECT planned_delivery_day, actual_delivery_day, status
        FROM purchase_orders WHERE run_id = 'delivery-case'
        """,
    ).fetchone()
    assert order[0] == 3
    assert order[1] == expected_day
    assert order[2] == "delivered"
    deliveries = connection.execute(
        """
        SELECT delivery_day, stage, quantity FROM deliveries
        WHERE run_id = 'delivery-case' ORDER BY delivery_day, stage
        """
    ).fetchall()
    assert sum(row[2] for row in deliveries) == pytest.approx(
        expected_regular + expected_hotshot
    )
    if expected_hotshot:
        assert [(row[1], row[2]) for row in deliveries] == [
            ("hotshot", pytest.approx(expected_hotshot)),
            ("regular", pytest.approx(expected_regular)),
        ]
    else:
        assert len(deliveries) == 1
        assert deliveries[0][0] == expected_day
        assert deliveries[0][2] == pytest.approx(expected_regular)


def test_fresh_seafood_lot_is_usable_on_received_plus_two_and_expires_next_day():
    config = _small_config(day_count=4, base_covers=0)
    world = _world(config)
    assert world.daily[0]["day_of_week"] == "Saturday"
    assert world.daily[1]["day_of_week"] == "Sunday"
    assert world.daily[1]["is_open"] == 0
    assert world.daily[2]["day_of_week"] == "Monday"
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "expiry-case")
    lots = {"tuna": []}
    _add_lot(
        connection,
        "expiry-case",
        "tuna",
        2.0,
        config["inventory"]["ingredients"]["tuna"]["unit_cost"],
        1,
        config,
        [0],
        lots,
    )
    waste_counter = [0]
    _expire_lots(connection, "expiry-case", 2, lots, waste_counter)
    assert connection.execute(
        "SELECT COUNT(*) FROM waste_log WHERE run_id = 'expiry-case'"
    ).fetchone()[0] == 0
    _expire_lots(connection, "expiry-case", 3, lots, waste_counter)
    assert connection.execute(
        "SELECT COUNT(*) FROM waste_log WHERE run_id = 'expiry-case'"
    ).fetchone()[0] == 0
    _expire_lots(connection, "expiry-case", 4, lots, waste_counter)
    waste = connection.execute(
        "SELECT day_number, ingredient_id, quantity, reason FROM waste_log "
        "WHERE run_id = 'expiry-case'"
    ).fetchone()
    assert waste == (4, "tuna", 2.0, "expired")


def test_salmon_lot_is_usable_through_received_plus_two_days():
    config = _small_config(day_count=4, base_covers=0)
    world = _world(config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "salmon-shelf-life")
    lots = {"salmon": []}
    _add_lot(
        connection,
        "salmon-shelf-life",
        "salmon",
        10.0,
        config["inventory"]["ingredients"]["salmon"]["unit_cost"],
        1,
        config,
        [0],
        lots,
    )
    lot = lots["salmon"][0]
    assert lot["last_usable_day"] == 3

    waste_counter = [0]
    _expire_lots(connection, "salmon-shelf-life", 3, lots, waste_counter)
    assert lots["salmon"]
    _expire_lots(connection, "salmon-shelf-life", 4, lots, waste_counter)
    assert lots["salmon"] == []


def test_hotshot_shortfall_is_unavailable_at_lunch_and_available_at_dinner(monkeypatch):
    config = _small_config(day_count=3, base_covers=40)
    config["inventory"]["starting_inventory_days"] = 0
    # No opening stock at all, so only the day-3 delivery and hotshot count
    # (the D48 rule would otherwise cover day 1 until the first delivery).
    import simulator.inventory as inventory_module

    monkeypatch.setattr(
        inventory_module,
        "_opening_split",
        lambda config, world, average_daily_use=None: {
            key: (0.0, 0.0) for key in config["inventory"]["ingredients"]
        },
    )
    generated = _world(config)
    daily = [dict(row) for row in generated.daily]
    daily[2]["true_lunch_covers"] = 1
    daily[2]["true_dinner_covers"] = 1
    guest_rows = []
    for daypart in ("lunch", "dinner"):
        guest_rows.append(
            {
                "world_id": generated.world_id,
                "day_number": 3,
                "daypart": daypart,
                "guest_index": 0,
                "entree_choice": "pan_seared_salmon",
                "orders_starter": 0,
                "starter_choice": None,
                "orders_dessert": 0,
                "dessert_choice": None,
                "entree_sub_decision_u": 0.5,
                "entree_sub_pick_u": 0.5,
                "starter_sub_decision_u": 0.5,
                "starter_sub_pick_u": 0.5,
                "dessert_sub_decision_u": 0.5,
                "dessert_sub_pick_u": 0.5,
                "side_pick_u": 0.5,
            }
        )
    world = replace(generated, daily=tuple(daily), guests=tuple(guest_rows))
    world = _change_vendor_day(
        world,
        3,
        "seafood",
        is_short=1,
        fill_fraction=0.5,
        is_late=0,
        hotshot_recovers=1,
    )
    world = _change_vendor_day(
        world,
        3,
        "produce",
        is_short=0,
        fill_fraction=1.0,
        is_late=0,
        hotshot_recovers=0,
    )
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection,
        world,
        config,
        "hotshot-timing",
        FirstDayOrderPolicy(
            {
                "salmon": 0.5,
                "potatoes": 0.3,
                "butter": 0.05,
                "lemons": 0.5,
                "arugula": 0.05,
                "herbs": 0.1,
            },
            name="hotshot timing",
        ),
    )
    sales = connection.execute(
        """
        SELECT daypart, quantity FROM sales_daily
        WHERE run_id = 'hotshot-timing' AND item_id = 'pan_seared_salmon'
            AND day_number = 3
        ORDER BY daypart
        """
    ).fetchall()
    assert sales == [("dinner", 1), ("lunch", 0)]


def test_same_guest_substitution_is_stable_across_policies_at_stockout():
    config = _small_config(day_count=4, base_covers=60)
    world = _world(config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection,
        world,
        config,
        "stockout-policy-a",
        DayFourPolicy({}, name="no orders"),
    )
    run_simulation(
        connection,
        world,
        config,
        "stockout-policy-b",
        DayFourPolicy({"tuna": 100.0}, name="later orders"),
    )
    substitutions_a = connection.execute(
        """
        SELECT day_number, daypart, guest_index, course, original_item,
            result_item, outcome, decision_u, pick_u
        FROM substitutions WHERE run_id = 'stockout-policy-a'
            AND day_number <= 3
        ORDER BY day_number, daypart, guest_index, course
        """
    ).fetchall()
    substitutions_b = connection.execute(
        """
        SELECT day_number, daypart, guest_index, course, original_item,
            result_item, outcome, decision_u, pick_u
        FROM substitutions WHERE run_id = 'stockout-policy-b'
            AND day_number <= 3
        ORDER BY day_number, daypart, guest_index, course
        """
    ).fetchall()
    assert substitutions_a
    assert substitutions_a == substitutions_b


def test_salmon_86_outcome_shares_across_a_year():
    config = _small_config(day_count=365, base_covers=80)
    world = _world(config, seed=1500)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "salmon-year")
    lots = {
        ingredient_id: [
            {
                "quantity": 1_000_000.0,
                "unit_cost": ingredient["unit_cost"],
                "received_day": 1,
                "last_usable_day": None,
            }
        ]
        for ingredient_id, ingredient in config["inventory"]["ingredients"].items()
    }
    lots["salmon"][0]["quantity"] = 0.0
    counter = [0]
    salmon_guests = [
        guest for guest in world.guests if guest["entree_choice"] == "pan_seared_salmon"
    ]
    for guest in salmon_guests:
        _unavailable_result(
            connection,
            "salmon-year",
            guest["day_number"],
            guest["daypart"],
            guest,
            "entree",
            "pan_seared_salmon",
            config,
            lots,
            counter,
        )
    outcomes = connection.execute(
        "SELECT result_item, outcome FROM substitutions "
        "WHERE run_id = 'salmon-year' AND course = 'entree'"
    ).fetchall()
    shares = {
        "left": 0,
        "roasted_half_chicken": 0,
        "tuna_tartare": 0,
        "wild_mushroom_risotto": 0,
        "no_entree": 0,
    }
    for result_item, outcome in outcomes:
        if outcome == "left":
            shares["left"] += 1
        elif outcome == "no_entree":
            shares["no_entree"] += 1
        elif outcome == "substituted":
            shares[result_item] += 1
        else:
            pytest.fail(f"Unexpected forced-stockout outcome: {outcome}")
    expected = {
        "left": 0.40,
        "roasted_half_chicken": 0.31,
        "tuna_tartare": 0.12,
        "wild_mushroom_risotto": 0.12,
        "no_entree": 0.05,
    }
    assert len(outcomes) > 1_000
    for outcome, share in expected.items():
        assert shares[outcome] / len(outcomes) == pytest.approx(share, abs=0.02)


def test_hand_checked_cost_reconciliation():
    config = _small_config(day_count=3, base_covers=1)
    generated = _world(config)
    daily = [dict(row) for row in generated.daily]
    daily[0].update(
        expected_lunch_covers=10.0,
        expected_dinner_covers=0.0,
        true_lunch_covers=1,
        true_dinner_covers=0,
    )
    daily[2].update(
        expected_lunch_covers=0.0,
        expected_dinner_covers=0.0,
        true_lunch_covers=0,
        true_dinner_covers=0,
    )
    guest = {
        "world_id": generated.world_id,
        "day_number": 1,
        "daypart": "lunch",
        "guest_index": 0,
        "entree_choice": "pan_seared_salmon",
        "orders_starter": 0,
        "starter_choice": None,
        "orders_dessert": 0,
        "dessert_choice": None,
        "entree_sub_decision_u": 0.5,
        "entree_sub_pick_u": 0.5,
        "starter_sub_decision_u": 0.5,
        "starter_sub_pick_u": 0.5,
        "dessert_sub_decision_u": 0.5,
        "dessert_sub_pick_u": 0.5,
        "side_pick_u": 0.5,
    }
    world = replace(generated, daily=tuple(daily), guests=(guest,))
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    # No decisions on any day, settlement included, so every lot is hand-
    # checkable (a settlement baseline would pull chicken on day 3, D47).
    result = run_simulation(
        connection,
        world,
        config,
        "reconciliation",
        FixedPolicy({}, name="none"),
        settlement_policy=FixedPolicy({}, name="none"),
    )
    assert result["purchases_cost"] == 0
    assert result["starting_inventory_cost"] == pytest.approx(
        result["ending_inventory_cost"]
        + result["usage_cost"]
        + result["waste_cost"]
    )

    evaluated = evaluate_run(connection, "reconciliation", config)
    # BY HAND, opening inventory lots (ingredient: qty @ unit cost = line total):
    # tuna: .375 @ 26 = 9.7500; calamari: .800 @ 9 = 7.2000;
    # salmon: 2.800 @ 16 = 44.8000; tenderloin: 1.000 @ 32 = 32.0000;
    # short_rib: 3.000 @ 11 = 33.0000; chicken ready: 9.450 @ 4 = 37.8000;
    # chicken frozen (D47/D48: full freezer, 7 days of the 4.725 lb daily
    # use): 33.075 @ 4 = 132.3000;
    # arborio: .800 @ 3 = 2.4000; chocolate: .165 @ 10 = 1.6500;
    # sugar: .109 @ 1 = .1090; tomatoes: .450 @ 5 = 2.2500;
    # arugula: .400 @ 8 = 3.2000; mushrooms: 1.350 @ 12 = 16.2000;
    # herbs: 1.665 @ 1 = 1.6650; lemons: 6.375 @ .5 = 3.1875;
    # potatoes: 5.840 @ 1 = 5.8400; burrata: .750 @ 6 = 4.5000;
    # cream: .458 @ 5 = 2.2900; eggs: 5.450 @ .3 = 1.6350;
    # parmesan: .240 @ 16 = 3.8400; butter: 1.126 @ 5 = 5.6300.
    # These line totals sum to $351.2465, or $351.25 rounded. (The meat
    # vendor's first delivery from a day-1 order lands day 3, Monday
    # afternoon: Saturday plus Monday lunch is 2 days, so the D48 opening
    # rule keeps 2 days for the other meat-vendor items.)
    #
    # BY HAND, ending lots (ingredient: qty @ cost, remaining/shelf life = value):
    # tuna: .375 @ 26, 0/3 = 0; tomatoes: .450 @ 5, 1/4 = .5625;
    # arugula: .350 @ 8, 0/3 = 0; mushrooms: 1.350 @ 12, 2/5 = 6.4800;
    # herbs: 1.665 @ 1, 0/3 = 0; lemons: 5.875 @ .5, 11/14 = 2.3080;
    # potatoes: 5.540 @ 1, 18/21 = 4.7486; burrata: .750 @ 6, 2/5 = 1.8000;
    # cream: .458 @ 5, 7/10 = 1.6030; eggs: 5.450 @ .3, 18/21 = 1.4014;
    # parmesan: .240 @ 16, 27/30 = 3.4560; calamari: .800 @ 9, 0/3 = 0;
    # butter: 1.076 @ 5, 27/30 = 4.8420; salmon: 2.300 @ 16, 0/3 = 0;
    # tenderloin: 1.000 @ 32, 4/7 = 18.2857 (7-day vacuum-sealed, D49);
    # short_rib: 3.000 @ 11, 4/7 = 18.8571;
    # chicken ready: 9.450 @ 4, last usable day 3 (pulled day -1, 5-day
    # life, D51), 0/5 = 0;
    # chicken frozen: 33.075 @ 4, does not expire = 132.3000;
    # arborio: .800 @ 3, shelf-stable = 2.4000;
    # chocolate: .165 @ 10, shelf-stable = 1.6500;
    # sugar: .109 @ 1, shelf-stable = .1090.
    # Ending line values sum to $200.8033, or $200.80 rounded.
    # One salmon plate sells for $32, with no deliveries: profit =
    # $32 - $0 + ($200.8033 - $351.2465) = -$118.44.
    assert evaluated["revenue"] == pytest.approx(32.00, abs=0.01)
    assert evaluated["purchases"] == pytest.approx(0.00, abs=0.01)
    assert evaluated["starting_inventory_value"] == pytest.approx(351.25, abs=0.01)
    assert evaluated["ending_inventory_value"] == pytest.approx(200.80, abs=0.01)
    assert evaluated["adjusted_profit"] == pytest.approx(-118.44, abs=0.01)


def test_approved_plate_costs_and_blended_food_cost():
    config = load_config()
    inventory = config["inventory"]
    expected_units_and_costs = {
        "tuna": ("lb", Decimal("26.00")),
        "calamari": ("lb", Decimal("9.00")),
        "salmon": ("lb", Decimal("16.00")),
        "tenderloin": ("lb", Decimal("32.00")),
        "short_rib": ("lb", Decimal("11.00")),
        "chicken": ("lb", Decimal("4.00")),
        "arborio": ("lb", Decimal("3.00")),
        "chocolate": ("lb", Decimal("10.00")),
        "sugar": ("lb", Decimal("1.00")),
        "tomatoes": ("lb", Decimal("5.00")),
        "arugula": ("lb", Decimal("8.00")),
        "mushrooms": ("lb", Decimal("12.00")),
        "herbs": ("oz", Decimal("1.00")),
        "lemons": ("each", Decimal("0.50")),
        "potatoes": ("lb", Decimal("1.00")),
        "burrata": ("8 oz ball", Decimal("6.00")),
        "cream": ("qt", Decimal("5.00")),
        "eggs": ("each", Decimal("0.30")),
        "parmesan": ("lb", Decimal("16.00")),
        "butter": ("lb", Decimal("5.00")),
    }
    for ingredient_id, (unit, unit_cost) in expected_units_and_costs.items():
        ingredient = inventory["ingredients"][ingredient_id]
        assert ingredient["unit"] == unit
        assert Decimal(str(ingredient["unit_cost"])) == unit_cost

    expected_plate_costs = {
        "tuna_tartare": Decimal("7.12"),
        "crispy_calamari": Decimal("4.12"),
        "burrata_with_heirloom_tomatoes": Decimal("4.79"),
        "filet_mignon": Decimal("16.80"),
        "braised_short_rib": Decimal("12.35"),
        "pan_seared_salmon": Decimal("9.20"),
        "roasted_half_chicken": Decimal("8.00"),
        "wild_mushroom_risotto": Decimal("5.76"),
        "chocolate_torte": Decimal("2.45"),
        "creme_brulee": Decimal("1.91"),
    }
    plate_costs = {}
    for item_id, recipe in inventory["recipes"].items():
        computed_cost = sum(
            Decimal(str(quantity))
            * Decimal(str(inventory["ingredients"][ingredient_id]["unit_cost"]))
            for ingredient_id, quantity in recipe.items()
        )
        rounded_cost = computed_cost.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_EVEN
        )
        assert rounded_cost == expected_plate_costs[item_id]
        plate_costs[item_id] = computed_cost

    weighted_cost = Decimal(0)
    weighted_revenue = Decimal(0)
    daypart_weights = {"lunch": Decimal("0.30"), "dinner": Decimal("0.70")}
    for daypart, daypart_weight in daypart_weights.items():
        for item_id, mix_share in config["sales_mix"]["entree"][daypart].items():
            weight = daypart_weight * Decimal(str(mix_share))
            weighted_cost += weight * plate_costs[item_id]
            weighted_revenue += (
                weight * Decimal(str(config["menu_items"][item_id]["price"]))
            )
        for course in ("starter", "dessert"):
            add_on_rate = Decimal(
                str(config["sales_mix"]["add_on_rates"][daypart][course])
            )
            for item_id, mix_share in config["sales_mix"][course].items():
                weight = daypart_weight * add_on_rate * Decimal(str(mix_share))
                weighted_cost += weight * plate_costs[item_id]
                weighted_revenue += (
                    weight * Decimal(str(config["menu_items"][item_id]["price"]))
                )

    blended_food_cost = weighted_cost / weighted_revenue * Decimal(100)
    assert blended_food_cost == pytest.approx(Decimal("30.8"), abs=Decimal("0.1"))
