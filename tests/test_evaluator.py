import sqlite3
from dataclasses import replace

import pytest

from simulator import (
    BaselinePolicy,
    OrderLine,
    compare_runs,
    create_schema,
    evaluate_run,
    generate_world,
    load_config,
    paired_summary,
    persist_world,
    run_simulation,
)


class FixedPolicy:
    name = "fixed"

    def __init__(self, quantities=None, name="fixed"):
        self.quantities = quantities or {}
        self.name = name

    def decide(self, observation):
        return [
            OrderLine(ingredient_id, quantity)
            for ingredient_id, quantity in self.quantities.items()
        ]


class SettlementProbe:
    name = "settlement-probe"

    def decide(self, observation):
        day_number = observation["day_number"]
        if day_number > 365:
            raise AssertionError("test policy must not decide during settlement")
        return []


class Day365TenderloinOrder:
    name = "day365-order"

    def decide(self, observation):
        if observation["day_number"] == 365:
            return [OrderLine("tenderloin", 1.0, "settlement observation test")]
        return []


class SettlementObserver(BaselinePolicy):
    def __init__(self, config):
        super().__init__(config)
        self.day_366_observation = None

    def decide(self, observation):
        if observation["day_number"] == 366:
            self.day_366_observation = observation
        return super().decide(observation)


def _config(day_count=395, base_covers=40):
    config = load_config()
    config["world"]["day_count"] = day_count
    config["world"]["policy_days"] = (
        365 if day_count == 395 else
        (day_count if day_count == 365 else day_count - 1)
    )
    config["world"]["demand"]["base_covers"] = base_covers
    return config


def test_paired_summary_exact_t_interval_cases():
    summary = paired_summary([1, 2, 3, 4, 5], [100] * 5)
    assert summary["n"] == 5
    assert summary["mean_difference"] == pytest.approx(3.0)
    assert summary["sample_standard_deviation"] == pytest.approx(1.5811, abs=0.0001)
    assert summary["ci_lower"] == pytest.approx(1.0368, abs=0.0001)
    assert summary["ci_upper"] == pytest.approx(4.9632, abs=0.0001)
    assert summary["pass"] is True

    summary = paired_summary([-1, 1, -1, 1], [100] * 4)
    assert summary["mean_difference"] == pytest.approx(0.0)
    assert summary["ci_lower"] == pytest.approx(-1.8374, abs=0.0001)
    assert summary["ci_upper"] == pytest.approx(1.8374, abs=0.0001)
    assert summary["pass"] is False

    summary = paired_summary([0.20, 0.21, 0.22, 0.23], [100] * 4)
    assert summary["mean_difference"] == pytest.approx(0.215)
    assert summary["ci_lower"] == pytest.approx(0.1945, abs=0.0001)
    assert summary["ci_upper"] == pytest.approx(0.2355, abs=0.0001)
    assert summary["pass"] is False

    with pytest.raises(ValueError):
        paired_summary([1.0], [100.0])


def test_ending_inventory_valuation_by_lot_type_and_remaining_life():
    config = _config(day_count=395, base_covers=0)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "valuation")

    connection.executemany(
        """
        INSERT INTO inventory_lots (
            lot_id, run_id, ingredient_id, quantity, unit_cost,
            received_day, last_usable_day
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("valuation-stable", "valuation", "arborio", 10.0, 3.0, 1, None),
            ("valuation-perishable", "valuation", "salmon", 5.0, 4.0, 394, 397),
            ("valuation-expires-day395", "valuation", "chicken", 7.0, 4.0, 393, 395),
            ("valuation-used", "valuation", "chicken", 0.0, 4.0, 393, 397),
        ],
    )
    connection.execute(
        """
        INSERT INTO opening_inventory (
            run_id, lot_id, ingredient_id, quantity, unit_cost, last_usable_day
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        ("valuation", "valuation-opening", "arborio", 10.0, 3.0, None),
    )
    connection.commit()

    metrics = evaluate_run(connection, "valuation", config)
    # Shelf-stable 10 * $3 = $30.
    # Perishable 5 * $4 * 2/3 = $13.33.
    # The day-395 chicken lot and fully used lot are $0.
    assert metrics["ending_inventory_value"] == pytest.approx(43.33, abs=0.01)
    assert metrics["starting_inventory_value"] == pytest.approx(30.00)


def test_evaluator_reconciles_hand_built_tables():
    config = _config(day_count=3, base_covers=0)
    config["world"]["policy_days"] = 2
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "hand-built")

    connection.executemany(
        """
        INSERT INTO opening_inventory (
            run_id, lot_id, ingredient_id, quantity, unit_cost, last_usable_day
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            ("hand-built", "opening-salmon", "salmon", 10.0, 16.0, 3),
            ("hand-built", "opening-arborio", "arborio", 5.0, 3.0, None),
        ],
    )
    connection.executemany(
        """
        INSERT INTO purchase_orders (
            order_line_id, order_id, run_id, ingredient_id, vendor_id,
            quantity, unit_cost, placed_day, planned_delivery_day,
            actual_delivery_day, status, reason, observation_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "salmon-line", "salmon-order", "hand-built", "salmon", "seafood",
                4.0, 16.0, 1, 2, 2, "delivered", "test", "hash",
            ),
            (
                "chicken-line", "chicken-order", "hand-built", "chicken", "meat_dry_goods",
                2.0, 4.0, 1, 2, 2, "delivered", "test", "hash",
            ),
        ],
    )
    connection.executemany(
        """
        INSERT INTO deliveries (
            delivery_id, order_line_id, run_id, ingredient_id,
            delivery_day, stage, quantity, unit_cost
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("salmon-delivery", "salmon-line", "hand-built", "salmon", 2, "regular", 4.0, 16.0),
            ("chicken-delivery", "chicken-line", "hand-built", "chicken", 2, "hotshot", 2.0, 4.0),
        ],
    )
    connection.executemany(
        """
        INSERT INTO sales_daily (
            run_id, day_number, daypart, item_id, quantity, revenue, usage_cost
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("hand-built", 3, "dinner", "pan_seared_salmon", 3, 96.0, 27.6),
            ("hand-built", 3, "dinner", "filet_mignon", 1, 48.0, 38.4),
        ],
    )
    connection.executemany(
        """
        INSERT INTO inventory_lots (
            lot_id, run_id, ingredient_id, quantity, unit_cost,
            received_day, last_usable_day
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("end-salmon", "hand-built", "salmon", 6.0, 16.0, 2, 4),
            ("end-arborio", "hand-built", "arborio", 4.0, 3.0, 1, None),
            ("end-chicken", "hand-built", "chicken", 2.0, 4.0, 2, 3),
        ],
    )
    connection.executemany(
        """
        INSERT INTO inventory_daily (
            run_id, day_number, ingredient_id, quantity, inventory_cost
        ) VALUES (?, ?, ?, ?, ?)
        """,
        [
            ("hand-built", day, "salmon", 0.0, 0.0)
            for day in (1, 2, 3)
        ],
    )
    connection.commit()

    # Opening: salmon 10 * $16 = $160; arborio 5 * $3 = $15; total $175.
    # Purchases: salmon 4 * $16 = $64; chicken 2 * $4 = $8; total $72.
    # Revenue: salmon 3 * $32 = $96; filet 1 * $48 = $48; total $144.
    # Ending: salmon 6 * $16 * 1/3 = $32; arborio 4 * $3 = $12;
    # chicken 2 * $4 * 0/3 = $0; total $44.
    # Profit = $144 - $72 + ($44 - $175) = -$59.
    metrics = evaluate_run(connection, "hand-built", config)
    assert metrics["revenue"] == pytest.approx(144.00, abs=0.01)
    assert metrics["purchases"] == pytest.approx(72.00, abs=0.01)
    assert metrics["starting_inventory_value"] == pytest.approx(175.00, abs=0.01)
    assert metrics["ending_inventory_value"] == pytest.approx(44.00, abs=0.01)
    assert metrics["adjusted_profit"] == pytest.approx(-59.00, abs=0.01)
    assert connection.execute(
        """
        SELECT running_adjusted_profit
        FROM policy_metrics_daily
        WHERE run_id = 'hand-built' AND day_number = 3
        """
    ).fetchone()[0] == pytest.approx(-59.00, abs=0.01)


@pytest.mark.slow
def test_opening_inventory_rows_match_opening_lots():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    result = run_simulation(
        connection, world, config, "opening-check", FixedPolicy({}, name="none")
    )

    row_count = connection.execute(
        "SELECT COUNT(*) FROM opening_inventory WHERE run_id = 'opening-check'"
    ).fetchone()[0]
    lot_count = connection.execute(
        """
        SELECT COUNT(DISTINCT lot_id)
        FROM inventory_lots
        WHERE run_id = 'opening-check' AND received_day = 1
        """
    ).fetchone()[0]
    assert row_count == lot_count
    opening_total = connection.execute(
        """
        SELECT COALESCE(SUM(quantity * unit_cost), 0)
        FROM opening_inventory
        WHERE run_id = 'opening-check'
        """
    ).fetchone()[0]
    assert opening_total == pytest.approx(result["starting_inventory_cost"])


@pytest.mark.slow
def test_settlement_switches_to_baseline_and_probe_never_raises():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection,
        world,
        config,
        "settlement-probe-run",
        SettlementProbe(),
    )
    settlement_policies = connection.execute(
        """
        SELECT DISTINCT policy
        FROM decisions
        WHERE run_id = 'settlement-probe-run' AND day_number > 365
        """,
    ).fetchall()
    assert settlement_policies == [("baseline",)]


@pytest.mark.slow
def test_buffer_policy_settings_are_instance_local_and_settlement_defaults():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)

    baseline = BaselinePolicy(config)
    buffer25 = BaselinePolicy(
        config,
        settings_overrides={"safety_buffer": 0.25},
        name="baseline_buffer25",
    )
    assert config["baseline"]["safety_buffer"] == 0.30

    run_simulation(
        connection, world, config, "default-baseline", baseline
    )
    run_simulation(
        connection, world, config, "buffer25", buffer25
    )

    hashes = connection.execute(
        """
        SELECT DISTINCT config_hash
        FROM simulation_runs
        WHERE run_id IN ('default-baseline', 'buffer25')
        """
    ).fetchall()
    assert len(hashes) == 1
    assert connection.execute(
        "SELECT policy FROM simulation_runs WHERE run_id = 'buffer25'"
    ).fetchone()[0] == "baseline_buffer25"

    for day_range, expected_values in (
        ((1, 365), ("safety buffer 25%", "safety buffer 5%")),
        ((366, 395), ("safety buffer 30%", "safety buffer 5%")),
    ):
        rows = connection.execute(
            """
            SELECT day_number, policy, reason
            FROM decisions
            WHERE run_id = 'buffer25' AND day_number BETWEEN ? AND ?
                AND decision_type = 'purchase_orders'
            ORDER BY day_number
            """,
            day_range,
        ).fetchall()
        assert len(rows) == day_range[1] - day_range[0] + 1
        expected_policy = (
            "baseline_buffer25" if day_range[0] == 1 else "baseline"
        )
        assert all(policy == expected_policy for _, policy, _ in rows)
        for _, _, reason in rows:
            if "safety buffer" in reason:
                assert any(expected in reason for expected in expected_values)


@pytest.mark.slow
def test_settlement_baseline_observes_day365_order_and_inventory():
    config = _config(day_count=395, base_covers=40)
    config["inventory"]["starting_inventory_days"] = 0
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    settlement = SettlementObserver(config)
    run_simulation(
        connection,
        world,
        config,
        "settlement-observation",
        Day365TenderloinOrder(),
        settlement_policy=settlement,
    )

    observation = settlement.day_366_observation
    assert observation is not None
    assert any(
        order["ingredient_id"] == "tenderloin"
        and order["quantity"] == pytest.approx(1.0)
        and order["expected_delivery_day"] > 366
        for order in observation["open_orders"]
    )
    day365_inventory = dict(
        connection.execute(
            """
            SELECT ingredient_id, quantity
            FROM inventory_daily
            WHERE run_id = 'settlement-observation' AND day_number = 365
            """
        ).fetchall()
    )
    # inventory_daily counts everything on hand; the observation splits a
    # frozen ingredient into servable, thawing and frozen stock (D47).
    assert {
        ingredient_id: details["quantity"]
        + details.get("frozen_quantity", 0.0)
        + sum(lot["quantity"] for lot in details.get("thawing_lots", []))
        for ingredient_id, details in observation["inventory"].items()
    } == pytest.approx(day365_inventory)
    assert settlement.settings["safety_buffer"] == 0.30


@pytest.mark.slow
def test_compare_runs_guards_world_and_repeat_pair():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "baseline-a", BaselinePolicy(config))
    run_simulation(connection, world, config, "policy-a", FixedPolicy({}, name="fixed"))

    compare = compare_runs(connection, "baseline-a", "policy-a", config)
    assert compare["seed"] == 1001
    assert compare["difference"] == pytest.approx(
        compare["policy_profit"] - compare["baseline_profit"], abs=0.01
    )
    with pytest.raises(ValueError):
        compare_runs(connection, "baseline-a", "policy-a", config)

    other_world = generate_world(1002, config)
    run_simulation(connection, other_world, config, "baseline-b", BaselinePolicy(config))
    with pytest.raises(ValueError):
        compare_runs(connection, "baseline-a", "baseline-b", config)


@pytest.mark.slow
def test_daily_rows_reconcile_to_evaluate_run_totals():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "daily-check", BaselinePolicy(config))
    metrics = evaluate_run(connection, "daily-check", config)

    totals = connection.execute(
        """
        SELECT
            COALESCE(SUM(revenue), 0),
            COALESCE(SUM(purchases), 0),
            COALESCE(SUM(waste), 0),
            COALESCE(SUM(stockouts), 0)
        FROM policy_metrics_daily
        WHERE run_id = 'daily-check'
        """,
    ).fetchone()
    assert totals[0] == pytest.approx(metrics["revenue"], abs=0.01)
    assert totals[1] == pytest.approx(metrics["purchases"], abs=0.01)
    assert totals[2] == pytest.approx(metrics["waste"], abs=0.01)
    assert totals[3] == metrics["stockout_count"]
    final_profit = connection.execute(
        """
        SELECT running_adjusted_profit
        FROM policy_metrics_daily
        WHERE run_id = 'daily-check' AND day_number = 395
        """,
    ).fetchone()[0]
    assert final_profit == pytest.approx(metrics["adjusted_profit"], abs=0.01)


@pytest.mark.slow
def test_evaluate_run_does_not_change_operational_or_world_tables():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "isolation-check", BaselinePolicy(config))

    operational = (
        "inventory_lots",
        "opening_inventory",
        "inventory_daily",
        "sales_daily",
        "item_stockouts",
        "substitutions",
        "purchase_orders",
        "deliveries",
        "refused_deliveries",
        "waste_log",
        "decisions",
    )
    world_tables = ("world_daily", "world_vendor_daily", "world_guests")

    def snapshot(tables):
        return {
            table: connection.execute(
                f"SELECT * FROM {table} ORDER BY 1, 2"
            ).fetchall()
            for table in tables
        }

    before_operational = snapshot(operational)
    before_world = snapshot(world_tables)
    evaluate_run(connection, "isolation-check", config)
    assert snapshot(operational) == before_operational
    assert snapshot(world_tables) == before_world


@pytest.mark.slow
def test_365_day_baseline_matches_first_365_days_of_395_run():
    config395 = _config(day_count=395, base_covers=40)
    world395 = generate_world(1001, config395)
    connection395 = sqlite3.connect(":memory:")
    create_schema(connection395)
    run_simulation(
        connection395,
        world395,
        config395,
        "baseline-395",
        BaselinePolicy(config395),
    )

    config365 = _config(day_count=365, base_covers=40)
    world365 = replace(
        world395,
        daily=tuple(world395.daily[:365]),
        vendor_daily=tuple(
            row for row in world395.vendor_daily if row["day_number"] <= 365
        ),
        guests=tuple(row for row in world395.guests if row["day_number"] <= 365),
    )
    connection365 = sqlite3.connect(":memory:")
    create_schema(connection365)
    run_simulation(
        connection365,
        world365,
        config365,
        "baseline-365",
        BaselinePolicy(config365),
    )

    for table in ("sales_daily", "deliveries", "waste_log", "decisions"):
        where = "WHERE run_id = ?"
        parameters395 = ("baseline-395",)
        parameters365 = ("baseline-365",)
        if table == "decisions":
            columns = "day_number, policy, decision_type, payload, reason"
        elif table == "sales_daily":
            columns = "day_number, daypart, item_id, quantity, revenue, usage_cost"
        elif table == "deliveries":
            columns = (
                "order_line_id, ingredient_day_placeholder"
            )
            # Delivery rows do not have a stable row form for this test; compare
            # facts explicitly below.
            continue
        elif table == "waste_log":
            columns = "day_number, ingredient_id, quantity, unit_cost, cost, reason"

        rows395 = connection395.execute(
            f"SELECT {columns} FROM {table} "
            f"{where} AND day_number <= 365 ORDER BY 1, 2",
            parameters395,
        ).fetchall()
        rows365 = connection365.execute(
            f"SELECT {columns} FROM {table} "
            f"{where} AND day_number <= 365 ORDER BY 1, 2",
            parameters365,
        ).fetchall()
        assert rows395 == rows365

    delivered395 = connection395.execute(
        """
        SELECT ingredient_id, delivery_day, stage, quantity, unit_cost
        FROM deliveries
        WHERE run_id = 'baseline-395' AND delivery_day <= 365
        ORDER BY 1, 2, 3
        """,
    ).fetchall()
    delivered365 = connection365.execute(
        """
        SELECT ingredient_id, delivery_day, stage, quantity, unit_cost
        FROM deliveries
        WHERE run_id = 'baseline-365' AND delivery_day <= 365
        ORDER BY 1, 2, 3
        """,
    ).fetchall()
    assert delivered395 == delivered365


@pytest.mark.slow
def test_evaluate_is_deterministic_except_created_at():
    config = _config(day_count=395, base_covers=40)
    world = generate_world(1001, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection,
        world,
        config,
        "deterministic-evaluation",
        BaselinePolicy(config),
    )
    first = evaluate_run(connection, "deterministic-evaluation", config)
    second = evaluate_run(connection, "deterministic-evaluation", config)
    assert first == second
