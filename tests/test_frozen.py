"""Frozen chicken with thaw pulls (D47), afternoon meat deliveries (D46)
and opening stock brought in before day 1 (D48)."""

import sqlite3

import pytest

from simulator import BaselinePolicy, create_schema, evaluate_run, generate_world, load_config, run_simulation
from simulator.policy import OrderLine, PullLine

SEED = 1001  # 2027-01-01 is a Friday


class Scripted:
    """Returns fixed decisions on given days and records observations."""

    def __init__(self, by_day=None, name="scripted"):
        self.by_day = by_day or {}
        self.name = name
        self.observations = {}

    def decide(self, observation):
        day = observation["day_number"]
        self.observations[day] = observation
        return list(self.by_day.get(day, []))


def _config(day_count=20):
    config = load_config()
    config["world"]["day_count"] = day_count
    config["world"]["policy_days"] = day_count - 1
    return config


def _run(config, policy, settlement=None, seed=SEED):
    world = generate_world(seed, config, events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection, world, config, "r", policy, settlement_policy=settlement or Scripted()
    )
    return world, connection


def _lots(connection, ingredient):
    return connection.execute(
        "SELECT lot_id, quantity, received_day, last_usable_day, state, usable_from_day "
        "FROM inventory_lots WHERE run_id = 'r' AND ingredient_id = ? ORDER BY lot_id",
        (ingredient,),
    ).fetchall()


def test_opening_stock_has_thawed_chicken_and_a_full_freezer():
    config = _config(5)
    world, connection = _run(config, Scripted())
    rows = connection.execute(
        "SELECT o.quantity, l.state, l.last_usable_day FROM opening_inventory o "
        "JOIN inventory_lots l ON l.lot_id = o.lot_id WHERE o.ingredient_id = 'chicken' "
        "ORDER BY l.state"
    ).fetchall()
    (ready, ready_state, ready_last), (frozen, frozen_state, frozen_last) = rows
    assert (ready_state, frozen_state) == ("fresh", "frozen")
    # Ready stock was pulled 2 days before day 1 and keeps 5 days from the
    # pull (2 thawing + 3 usable, D51).
    assert ready_last == (1 - 2) + 5 - 1 == 3
    assert frozen_last is None
    assert frozen == pytest.approx(ready / 2 * 7)  # 7 storage days; ready is 2 days


def test_pulled_chicken_thaws_for_two_days_then_keeps_three():
    config = _config(12)
    # Day 4 is a Monday. Pull 10 lb; no other decisions.
    policy = Scripted({4: [PullLine("chicken", 10.0, "test pull")]})
    _, connection = _run(config, policy)
    pull = connection.execute(
        "SELECT day_number, quantity, usable_from_day, last_usable_day, thawed_lot_id "
        "FROM thaw_pulls WHERE run_id = 'r'"
    ).fetchone()
    assert pull[:4] == (4, 10.0, 6, 8)  # usable days 6, 7 and 8 (D51)
    # Observations: thawing on days 5 (not servable), servable from day 6.
    day5 = policy.observations[5]["inventory"]["chicken"]
    assert [lot["usable_from_day"] for lot in day5["thawing_lots"]] == [6]
    assert all(lot["lot_id"] != pull[4] for lot in day5["lots"])
    day6 = policy.observations[6]["inventory"]["chicken"]
    assert any(lot["lot_id"] == pull[4] for lot in day6["lots"])
    assert day6["thawing_lots"] == []
    # Whatever is left is wasted on day 9, after its last usable day 8.
    waste_days = [
        row[0]
        for row in connection.execute(
            "SELECT day_number FROM waste_log WHERE run_id = 'r' AND ingredient_id = 'chicken'"
        )
    ]
    assert 9 in waste_days or connection.execute(
        "SELECT quantity FROM inventory_lots WHERE lot_id = ?", (pull[4],)
    ).fetchone()[0] == 0


def test_without_pulls_no_chicken_is_served_after_the_opening_stock():
    config = _config(12)
    _, connection = _run(config, Scripted())
    sold = dict(
        connection.execute(
            "SELECT day_number, SUM(quantity) FROM sales_daily WHERE run_id = 'r' "
            "AND item_id = 'roasted_half_chicken' GROUP BY day_number"
        ).fetchall()
    )
    assert sum(sold[d] for d in (1, 2)) > 0
    # Opening thawed stock lasts through day 3 (a closed Sunday); none after.
    assert all(sold[d] == 0 for d in range(4, 13))
    frozen = [row for row in _lots(connection, "chicken") if row[4] == "frozen"]
    assert sum(row[1] for row in frozen) > 0  # it is all still in the freezer


def test_pull_validation():
    config = _config(5)
    with pytest.raises(ValueError, match="not a frozen ingredient"):
        _run(config, Scripted({1: [PullLine("salmon", 1.0, "x")]}))
    with pytest.raises(ValueError, match="only"):
        _run(config, Scripted({1: [PullLine("chicken", 1e6, "x")]}))
    with pytest.raises(ValueError, match="finite and positive"):
        _run(config, Scripted({1: [PullLine("chicken", 0.0, "x")]}))


def test_afternoon_meat_delivery_arrives_after_the_morning_decision():
    config = _config(10)
    # Friday (day 1) tenderloin order is due Monday (day 4), after lunch.
    policy = Scripted({1: [OrderLine("tenderloin", 50.0, "test order")]})
    _, connection = _run(config, policy)
    planned, actual = connection.execute(
        "SELECT planned_delivery_day, actual_delivery_day FROM purchase_orders "
        "WHERE run_id = 'r' AND ingredient_id = 'tenderloin'"
    ).fetchone()
    assert planned == 4
    # At that day's morning decision it is still an open order and not stock.
    morning = policy.observations[actual]
    assert any(
        order["ingredient_id"] == "tenderloin" and order["expected_delivery_day"] == actual
        for order in morning["open_orders"]
    )
    assert all(lot["received_day"] != actual for lot in morning["inventory"]["tenderloin"]["lots"])
    # Next morning it is stock received that day.
    after = policy.observations[actual + 1]["inventory"]["tenderloin"]["lots"]
    assert any(lot["received_day"] == actual for lot in after)
    assert policy.observations[1]["vendor_status"][2]["delivery_time"] == "afternoon"


def test_lunch_cannot_use_an_afternoon_delivery():
    """One filet guest at lunch and one at dinner, no tenderloin on hand:
    only the dinner guest can be served from the afternoon delivery."""
    from dataclasses import replace

    config = _config(6)
    config["inventory"]["starting_inventory_days"] = 0
    world = generate_world(SEED, config, events=())
    daily = [dict(row) for row in world.daily]
    guests = []
    for daypart in ("lunch", "dinner"):
        guests.append(
            {
                "world_id": world.world_id, "day_number": 4, "daypart": daypart,
                "guest_index": 0, "entree_choice": "filet_mignon",
                "orders_starter": 0, "starter_choice": None,
                "orders_dessert": 0, "dessert_choice": None,
                "entree_sub_decision_u": 0.99, "entree_sub_pick_u": 0.5,
                "starter_sub_decision_u": 0.5, "starter_sub_pick_u": 0.5,
                "dessert_sub_decision_u": 0.5, "dessert_sub_pick_u": 0.5, "side_pick_u": 0.5,
            }
        )
    daily[3]["true_lunch_covers"] = daily[3]["true_dinner_covers"] = 1
    vendor = [dict(row) for row in world.vendor_daily]
    for row in vendor:
        if row["day_number"] == 4:
            row.update(is_late=0, is_short=0, fill_fraction=1.0)
    world = replace(world, daily=tuple(daily), guests=tuple(guests), vendor_daily=tuple(vendor))
    recipe = config["inventory"]["recipes"]["filet_mignon"]
    policy = Scripted({1: [OrderLine(i, q, "filet") for i, q in recipe.items()]})
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    import simulator.inventory as inventory_module

    original = inventory_module._opening_split
    inventory_module._opening_split = lambda config, world, average_daily_use=None: {
        key: (0.0, 0.0) for key in config["inventory"]["ingredients"]
    }
    try:
        run_simulation(connection, world, config, "r", policy, settlement_policy=Scripted())
    finally:
        inventory_module._opening_split = original
    sales = dict(
        connection.execute(
            "SELECT daypart, quantity FROM sales_daily WHERE run_id = 'r' "
            "AND day_number = 4 AND item_id = 'filet_mignon'"
        ).fetchall()
    )
    # Potatoes, butter and herbs come from produce in the morning; tenderloin
    # comes from the meat truck after lunch.
    assert sales == {"lunch": 0, "dinner": 1}


def test_freezer_capacity_refuses_excess_frozen_chicken():
    config = _config(14)
    # Pull 40 lb on day 1 to make some room, then order far too much.
    policy = Scripted(
        {1: [PullLine("chicken", 40.0, "room"), OrderLine("chicken", 5000.0, "too much")]}
    )
    _, connection = _run(config, policy)
    accepted = connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM deliveries WHERE run_id = 'r' "
        "AND ingredient_id = 'chicken'"
    ).fetchone()[0]
    refused = connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM refused_deliveries WHERE run_id = 'r' "
        "AND ingredient_id = 'chicken'"
    ).fetchone()[0]
    assert accepted + refused == pytest.approx(5000.0)
    assert accepted == pytest.approx(40.0)  # only the room the pull freed
    capacity = policy.observations[1]["inventory"]["chicken"]["storage_capacity"]
    for observation in policy.observations.values():
        assert observation["inventory"]["chicken"]["frozen_quantity"] <= capacity + 1e-9


def test_frozen_stock_is_valued_at_full_cost_at_the_end():
    config = _config(6)
    _, connection = _run(config, Scripted())
    frozen = connection.execute(
        "SELECT SUM(quantity * unit_cost) FROM inventory_lots WHERE run_id = 'r' "
        "AND state = 'frozen' AND quantity > 0"
    ).fetchone()[0]
    metrics = evaluate_run(connection, "r", config)
    assert frozen > 0
    assert metrics["ending_inventory_value"] >= frozen - 0.01


def test_baseline_pull_nets_thawed_stock_left_over():
    config = load_config()
    policy = BaselinePolicy(config)
    day = 29  # a Friday; window is Sunday (closed), Monday and Tuesday
    horizon = [
        {
            "date": f"d{day + i}",
            "day_number": day + i,
            "day_of_week": ["Friday", "Saturday", "Sunday", "Monday", "Tuesday",
                            "Wednesday", "Thursday"][i % 7],
            "is_open": (i % 7) != 2,
            "known_events": [],
        }
        for i in range(15)
    ]
    for row in horizon:
        row["date"] = policy._date_for_day_number(row["day_number"])
    policy._expected_usage_with_source = lambda ingredient, day, today, history: (
        (100.0, False) if day["is_open"] else (0.0, False)
    )

    def observation(left_over):
        lots = (
            [{"lot_id": "a", "quantity": left_over, "received_day": 28,
              "last_usable_day": 31 if left_over == 150.0 else 32}]
            if left_over
            else []
        )
        inventory = {
            ingredient_id: {"quantity": 0.0, "lots": [], "storage_capacity": 1e6}
            for ingredient_id in config["inventory"]["ingredients"]
        }
        inventory["chicken"] = {
            "quantity": left_over, "lots": [], "storage_capacity": 1e6,
            "frozen_quantity": 1000.0, "frozen_lots": [], "thawing_lots": lots,
        }
        for lot in lots:
            lot["usable_from_day"] = 30
        return {
            "day_number": day,
            "calendar": {"horizon": horizon, "day_of_week": "Friday", "is_open": True,
                         "known_events": [], "date": horizon[0]["date"]},
            "inventory": inventory,
            "sales_history": [],
            "open_orders": [],
        }

    def pull(left_over):
        lines = policy._frozen_decisions(
            "chicken", policy.ingredients["chicken"],
            policy.vendor_config["meat_dry_goods"], observation(left_over),
        )
        return sum(line.quantity for line in lines if isinstance(line, PullLine))

    # Window days 31 (Sunday, closed), 32 (Monday), 33 (Tuesday): 200 x 1.05.
    assert pull(0) == pytest.approx(210.0)
    # 150 lb thawing, usable day 30 (Saturday) through 31: Saturday uses
    # 100, the rest expires before Monday, so nothing is left for the window.
    assert pull(150.0) == pytest.approx(210.0)
    # 180 lb usable Saturday through Monday: Saturday uses 100, 80 is left
    # for Monday, so the pull is 210 - 80.
    assert pull(180.0) == pytest.approx(130.0)


def test_baseline_pull_counts_leftover_that_lasts_into_the_window():
    config = load_config()
    world = generate_world(SEED, _config(40), events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, _config(40), "b", BaselinePolicy(_config(40)))
    pulls = connection.execute(
        "SELECT reason FROM thaw_pulls WHERE run_id = 'b'"
    ).fetchall()
    assert pulls
    assert any("left for them 0.0" not in reason for (reason,) in pulls)
    served = connection.execute(
        "SELECT SUM(quantity) FROM sales_daily WHERE run_id = 'b' "
        "AND item_id = 'roasted_half_chicken' AND day_number > 5"
    ).fetchone()[0]
    assert served > 0
