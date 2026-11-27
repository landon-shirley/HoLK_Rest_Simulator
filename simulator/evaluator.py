"""Evaluator for run valuation and paired-policy comparisons."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from math import sqrt
from typing import Iterable

from scipy.stats import t

from simulator.costs import entree_items, per_entree_allowance


LOST_OUTCOMES = ("left", "lost_sale", "unavailable_substitute", "no_entree")


def _round_cent(value: float) -> float:
    return round(float(value), 2)


def _price_map(config: dict) -> dict[str, float]:
    return {
        item_id: float(item["price"])
        for item_id, item in config["menu_items"].items()
    }


def _starting_inventory_value(connection: sqlite3.Connection, run_id: str) -> float:
    row = connection.execute(
        """
        SELECT COALESCE(SUM(quantity * unit_cost), 0)
        FROM opening_inventory
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchone()
    return float(row[0])


def _ending_inventory_value(
    connection: sqlite3.Connection, run_id: str, config: dict
) -> float:
    value = 0.0
    ingredients = config["inventory"]["ingredients"]
    rows = connection.execute(
        """
        SELECT ingredient_id, quantity, unit_cost, last_usable_day, state
        FROM inventory_lots
        WHERE run_id = ? AND quantity > 0
        """,
        (run_id,),
    ).fetchall()
    day_count = int(config["world"]["day_count"])
    for ingredient_id, quantity, unit_cost, last_usable_day, state in rows:
        quantity = float(quantity)
        unit_cost = float(unit_cost)
        if quantity <= 0:
            continue
        ingredient = ingredients[ingredient_id]
        # Frozen stock does not expire (D47), so it is valued like
        # shelf-stable stock at full cost.
        if ingredient.get("shelf_stable", False) or state == "frozen":
            value += quantity * unit_cost
            continue
        remaining = (
            int(last_usable_day) - day_count
            if last_usable_day is not None
            else 0
        )
        fraction = max(
            0.0,
            min(1.0, remaining / float(ingredient["shelf_life_days"])),
        )
        value += quantity * unit_cost * fraction
    return value


def _lost_sales_dollars(
    connection: sqlite3.Connection,
    run_id: str,
    config: dict,
    day_number: int | None = None,
) -> tuple[int, float]:
    prices = _price_map(config)
    placeholders = ",".join("?" for _ in LOST_OUTCOMES)
    parameters: list[object] = [run_id]
    query = (
        f"""
        SELECT original_item
        FROM substitutions
        WHERE run_id = ? AND outcome IN ({placeholders})
        """
    )
    parameters.extend(LOST_OUTCOMES)
    if day_number is not None:
        query += " AND day_number = ?"
        parameters.append(day_number)
    rows = connection.execute(query, parameters).fetchall()
    count = len(rows)
    dollars = sum(prices.get(str(row[0]), 0.0) for row in rows)
    return count, dollars


def _allowance_cost(
    connection: sqlite3.Connection,
    run_id: str,
    config: dict,
    day_number: int | None = None,
) -> float:
    """D70: per-entree pantry allowance, counted as used and bought on the
    day of the sale."""
    allowance = per_entree_allowance(config)
    entrees = entree_items(config)
    if not allowance or not entrees:
        return 0.0
    marks = ",".join("?" for _ in entrees)
    query = f"SELECT COALESCE(SUM(quantity), 0) FROM sales_daily WHERE run_id = ? AND item_id IN ({marks})"
    params: list = [run_id, *entrees]
    if day_number is not None:
        query += " AND day_number = ?"
        params.append(day_number)
    return allowance * float(connection.execute(query, params).fetchone()[0])


def evaluate_run(
    connection: sqlite3.Connection,
    run_id: str,
    config: dict,
) -> dict:
    """Read run facts, calculate the A1-A6 evaluator values, and persist daily metrics."""
    run = connection.execute(
        """
        SELECT world_id, seed, policy, config_hash, code_version
        FROM simulation_runs
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchone()
    if run is None:
        raise ValueError(f"Unknown run_id: {run_id}")

    revenue = float(
        connection.execute(
            "SELECT COALESCE(SUM(revenue), 0) FROM sales_daily WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]
    )
    usage_cost = float(
        connection.execute(
            "SELECT COALESCE(SUM(usage_cost), 0) FROM sales_daily WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]
    )
    purchases = float(
        connection.execute(
            """
            SELECT
                (SELECT COALESCE(SUM(quantity * unit_cost), 0)
                 FROM deliveries WHERE run_id = :run)
                + (SELECT COALESCE(SUM(quantity * unit_cost), 0)
                   FROM staple_top_ups WHERE run_id = :run)
            """,
            {"run": run_id},
        ).fetchone()[0]
    )  # D59: staple top-ups bought during service are purchases too (A1)
    allowance_cost = _allowance_cost(connection, run_id, config)
    usage_cost += allowance_cost
    purchases += allowance_cost
    waste = float(
        connection.execute(
            "SELECT COALESCE(SUM(cost), 0) FROM waste_log WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]
    )
    stockout_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM item_stockouts WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]
    )
    starting_value = _starting_inventory_value(connection, run_id)
    ending_value = _ending_inventory_value(connection, run_id, config)
    adjusted_profit = revenue - purchases + (ending_value - starting_value)
    lost_sales_count, lost_sales_dollars = _lost_sales_dollars(
        connection, run_id, config
    )

    world_id = str(run[0])
    true_covers = int(
        connection.execute(
            """
            SELECT COALESCE(SUM(true_lunch_covers + true_dinner_covers), 0)
            FROM world_daily
            WHERE world_id = ?
            """,
            (world_id,),
        ).fetchone()[0]
    )
    substitution_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM substitutions WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]
    )
    substitution_rate = (
        float(substitution_count) / true_covers if true_covers > 0 else 0.0
    )

    delivered_quantity = float(
        connection.execute(
            """
            SELECT COALESCE(SUM(quantity), 0)
            FROM deliveries
            WHERE run_id = ?
            """,
            (run_id,),
        ).fetchone()[0]
    )
    ordered_quantity = float(
        connection.execute(
            """
            SELECT COALESCE(SUM(quantity), 0)
            FROM purchase_orders
            WHERE run_id = ? AND planned_delivery_day <= ?
            """,
            (run_id, int(config["world"]["day_count"])),
        ).fetchone()[0]
    )
    fill_rate = (
        delivered_quantity / ordered_quantity
        if ordered_quantity > 0
        else 1.0
    )

    inventory_turnover = 0.0
    inventory_rows = connection.execute(
        """
        SELECT COALESCE(SUM(inventory_cost), 0), COUNT(DISTINCT day_number)
        FROM inventory_daily
        WHERE run_id = ?
        """,
        (run_id,),
    ).fetchone()
    inventory_total = float(inventory_rows[0])
    inventory_days = int(inventory_rows[1])
    average_inventory = inventory_total / inventory_days if inventory_days else 0.0
    if average_inventory > 0:
        inventory_turnover = usage_cost / average_inventory

    connection.execute(
        "DELETE FROM policy_metrics_daily WHERE run_id = ?",
        (run_id,),
    )
    cumulative_revenue = 0.0
    cumulative_purchases = 0.0
    cumulative_waste = 0.0
    cumulative_stockouts = 0
    day_count = int(config["world"]["day_count"])
    for day_number in range(1, day_count + 1):
        daily_revenue = float(
            connection.execute(
                """
                SELECT COALESCE(SUM(revenue), 0)
                FROM sales_daily
                WHERE run_id = ? AND day_number = ?
                """,
                (run_id, day_number),
            ).fetchone()[0]
        )
        daily_purchases = float(
            connection.execute(
                """
                SELECT
                    (SELECT COALESCE(SUM(quantity * unit_cost), 0)
                     FROM deliveries WHERE run_id = :run AND delivery_day = :day)
                    + (SELECT COALESCE(SUM(quantity * unit_cost), 0)
                       FROM staple_top_ups WHERE run_id = :run AND day_number = :day)
                """,
                {"run": run_id, "day": day_number},
            ).fetchone()[0]
        ) + _allowance_cost(connection, run_id, config, day_number)
        if day_number == day_count:
            inventory_value = ending_value
        else:
            inventory_value = float(
                connection.execute(
                    """
                    SELECT COALESCE(SUM(inventory_cost), 0)
                    FROM inventory_daily
                    WHERE run_id = ? AND day_number = ?
                    """,
                    (run_id, day_number),
                ).fetchone()[0]
            )
        daily_waste = float(
            connection.execute(
                """
                SELECT COALESCE(SUM(cost), 0)
                FROM waste_log
                WHERE run_id = ? AND day_number = ?
                """,
                (run_id, day_number),
            ).fetchone()[0]
        )
        daily_stockouts = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM item_stockouts
                WHERE run_id = ? AND day_number = ?
                """,
                (run_id, day_number),
            ).fetchone()[0]
        )
        _, daily_lost_sales = _lost_sales_dollars(
            connection, run_id, config, day_number
        )
        cumulative_revenue += daily_revenue
        cumulative_purchases += daily_purchases
        cumulative_waste += daily_waste
        cumulative_stockouts += daily_stockouts
        running_profit = (
            cumulative_revenue
            - cumulative_purchases
            + (inventory_value - starting_value)
        )
        connection.execute(
            """
            INSERT INTO policy_metrics_daily (
                run_id, day_number, revenue, purchases, inventory_value,
                waste, stockouts, lost_sales, running_adjusted_profit
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                day_number,
                daily_revenue,
                daily_purchases,
                inventory_value,
                daily_waste,
                daily_stockouts,
                daily_lost_sales,
                _round_cent(running_profit),
            ),
        )
    connection.commit()

    return {
        "adjusted_profit": _round_cent(adjusted_profit),
        "revenue": _round_cent(revenue),
        "purchases": _round_cent(purchases),
        "starting_inventory_value": _round_cent(starting_value),
        "ending_inventory_value": _round_cent(ending_value),
        "food_cost_pct": (
            _round_cent(usage_cost / revenue * 100.0) if revenue else 0.0
        ),
        "waste": _round_cent(waste),
        "inventory_turnover": inventory_turnover,
        "stockout_count": stockout_count,
        "lost_sales_count": lost_sales_count,
        "lost_sales_dollars": _round_cent(lost_sales_dollars),
        "substitution_rate": substitution_rate,
        "fill_rate": fill_rate,
    }


def compare_runs(
    connection: sqlite3.Connection,
    baseline_run_id: str,
    policy_run_id: str,
    config: dict,
) -> dict:
    baseline = connection.execute(
        "SELECT world_id, seed, config_hash, code_version FROM simulation_runs WHERE run_id = ?",
        (baseline_run_id,),
    ).fetchone()
    policy = connection.execute(
        "SELECT world_id, seed, config_hash, code_version FROM simulation_runs WHERE run_id = ?",
        (policy_run_id,),
    ).fetchone()
    if baseline is None or policy is None:
        raise ValueError("Both run IDs must exist")
    if baseline[0] != policy[0]:
        raise ValueError("Runs must share world_id")
    existing = connection.execute(
        """
        SELECT comparison_id
        FROM seed_results
        WHERE baseline_run_id = ? AND policy_run_id = ?
        """,
        (baseline_run_id, policy_run_id),
    ).fetchone()
    if existing is not None:
        raise ValueError("This baseline/policy run pair has already been compared")

    baseline_metrics = evaluate_run(connection, baseline_run_id, config)
    policy_metrics = evaluate_run(connection, policy_run_id, config)
    baseline_profit = float(baseline_metrics["adjusted_profit"])
    policy_profit = float(policy_metrics["adjusted_profit"])
    difference = policy_profit - baseline_profit
    comparison_id = hashlib.sha256(
        f"{baseline_run_id}|{policy_run_id}".encode("utf-8")
    ).hexdigest()
    created_at = datetime.now(timezone.utc).isoformat()
    connection.execute(
        """
        INSERT INTO seed_results (
            comparison_id, seed, world_id, baseline_run_id, policy_run_id,
            baseline_profit, policy_profit, difference, baseline_revenue,
            config_hash, code_version, benchmark_version, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
        """,
        (
            comparison_id,
            int(baseline[1]),
            str(baseline[0]),
            baseline_run_id,
            policy_run_id,
            baseline_profit,
            policy_profit,
            difference,
            float(baseline_metrics["revenue"]),
            str(baseline[2]),
            str(baseline[3]),
            created_at,
        ),
    )
    connection.commit()
    return {
        "comparison_id": comparison_id,
        "seed": int(baseline[1]),
        "world_id": str(baseline[0]),
        "baseline_profit": _round_cent(baseline_profit),
        "policy_profit": _round_cent(policy_profit),
        "difference": _round_cent(difference),
        "baseline_revenue": _round_cent(baseline_metrics["revenue"]),
    }


def paired_summary(
    differences: Iterable[float],
    baseline_revenues: Iterable[float],
) -> dict:
    differences = [float(value) for value in differences]
    baseline_revenues = [float(value) for value in baseline_revenues]
    n = len(differences)
    if n < 2:
        raise ValueError("paired_summary requires at least 2 differences")
    if len(baseline_revenues) != n:
        raise ValueError("differences and baseline_revenues must have equal length")
    mean = sum(differences) / n
    sample_sd = sqrt(
        sum((value - mean) ** 2 for value in differences) / (n - 1)
    )
    if n == 2:
        ci_half = t.ppf(0.975, n - 1) * sample_sd / sqrt(n)
    else:
        ci_half = t.ppf(0.975, n - 1) * sample_sd / sqrt(n)
    lower = mean - ci_half
    upper = mean + ci_half
    mean_baseline_revenue = sum(baseline_revenues) / n
    threshold = 0.005 * mean_baseline_revenue
    return {
        "n": n,
        "mean_difference": mean,
        "sample_standard_deviation": sample_sd,
        "ci_lower": lower,
        "ci_upper": upper,
        "mean_baseline_revenue": mean_baseline_revenue,
        "threshold": threshold,
        "pass": bool(lower > 0 and mean >= threshold),
    }
