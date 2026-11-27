"""Run M4 development-seed diagnostics (not an H1 result)."""

import re
import sqlite3
import sys
from pathlib import Path
from datetime import date, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulator import (
    BaselinePolicy,
    compare_runs,
    create_schema,
    evaluate_run,
    generate_world,
    load_config,
    paired_summary,
    run_simulation,
)


def run_pair(seed: int) -> tuple[dict, dict, dict]:
    baseline_config = load_config()
    baseline_config["world"]["day_count"] = 395
    baseline_config["world"]["policy_days"] = 365
    world = generate_world(seed, baseline_config, seed_set="development")

    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    baseline_run_id = f"m4-baseline-{seed}"
    run_simulation(
        connection,
        world,
        baseline_config,
        baseline_run_id,
        BaselinePolicy(baseline_config),
    )
    baseline_metrics = evaluate_run(
        connection, baseline_run_id, baseline_config
    )

    policy_run_id = f"baseline-buffer25-{seed}"
    run_simulation(
        connection,
        world,
        baseline_config,
        policy_run_id,
        BaselinePolicy(
            baseline_config,
            settings_overrides={"safety_buffer": 0.25},
            name="baseline_buffer25",
        ),
    )
    policy_metrics = evaluate_run(connection, policy_run_id, baseline_config)
    comparison = compare_runs(
        connection, baseline_run_id, policy_run_id, baseline_config
    )
    return baseline_metrics, policy_metrics, {
        "connection": connection,
        "baseline_run_id": baseline_run_id,
        "policy_run_id": policy_run_id,
        "comparison": comparison,
        "world": world,
        "baseline_config": baseline_config,
        "baseline_config_hash": connection.execute(
            "SELECT config_hash FROM simulation_runs WHERE run_id = ?",
            (baseline_run_id,),
        ).fetchone()[0],
        "policy_config_hash": connection.execute(
            "SELECT config_hash FROM simulation_runs WHERE run_id = ?",
            (policy_run_id,),
        ).fetchone()[0],
    }


def print_storage_diagnostics(connection, run_ids: dict[str, str]) -> None:
    for label, run_id in run_ids.items():
        print(f"\n{label}: ending inventory at cost (top 6 by value)")
        rows = connection.execute(
            """
            SELECT ingredient_id, quantity, inventory_cost
            FROM inventory_daily
            WHERE run_id = ? AND day_number = 395
            ORDER BY inventory_cost DESC, ingredient_id
            LIMIT 6
            """,
            (run_id,),
        ).fetchall()
        print("ingredient | quantity | value")
        for ingredient_id, quantity, value in rows:
            print(f"{ingredient_id} | {quantity:.3f} | {value:.2f}")

        print(f"{label}: refused deliveries by ingredient and stage")
        refused_rows = connection.execute(
            """
            SELECT ingredient_id, stage, COUNT(*), SUM(quantity),
                SUM(quantity * unit_cost)
            FROM refused_deliveries
            WHERE run_id = ?
            GROUP BY ingredient_id, stage
            ORDER BY ingredient_id, stage
            """,
            (run_id,),
        ).fetchall()
        print("ingredient | stage | refusals | quantity | uncharged cost")
        for ingredient_id, stage, count, quantity, uncharged_cost in refused_rows:
            print(
                f"{ingredient_id} | {stage} | {count} | {quantity:.3f} | "
                f"{uncharged_cost:.2f}"
            )
        if not refused_rows:
            print("(none)")

        values = {
            day: connection.execute(
                """
                SELECT COALESCE(SUM(inventory_cost), 0)
                FROM inventory_daily WHERE run_id = ? AND day_number = ?
                """,
                (run_id, day),
            ).fetchone()[0]
            for day in (365, 395)
        }
        print(
            f"{label}: inventory at cost | day 365={values[365]:.2f} | "
            f"day 395={values[395]:.2f}"
        )

        print(f"{label}: chocolate order trace")
        order_rows = connection.execute(
            """
            SELECT p.placed_day, p.quantity, p.reason
            FROM purchase_orders p
            WHERE p.run_id = ? AND p.ingredient_id = 'chocolate'
            ORDER BY p.placed_day, p.order_line_id
            """,
            (run_id,),
        ).fetchall()
        first_orders = order_rows[:3]
        june_orders = [
            row for row in order_rows
            if 152 <= row[0] <= 181
        ][:3]
        print(
            "period | day | on hand | open | credited supply | target | "
            "requested | accepted"
        )
        for period, selected in (
            ("first", first_orders),
            ("month 6", june_orders),
        ):
            for day_number, accepted, reason in selected:
                match = re.search(
                    r"par: expected ([0-9.]+) lb over .*?"
                    r"safety buffer [0-9.]+%=([0-9.]+) lb; .*?"
                    r"on hand ([0-9.]+) \+ open ([0-9.]+).*?"
                    r"; order ([0-9.]+) lb",
                    reason,
                )
                if match is None:
                    raise ValueError(
                        f"Could not parse chocolate order reason: {reason}"
                    )
                expected, safety, on_hand, open_orders, requested = map(
                    float, match.groups()
                )
                target = expected + safety
                print(
                    f"{period} | {day_number} | {on_hand:.1f} | "
                    f"{open_orders:.1f} | {on_hand + open_orders:.1f} | "
                    f"{target:.1f} | {requested:.1f} | {accepted:.1f}"
                )


def main() -> None:
    print("M4 development diagnostics; seeds 1001-1010; baseline_buffer25")
    rows = []
    seed1001 = None
    for seed in range(1001, 1011):
        baseline, policy, context = run_pair(seed)
        difference = policy["adjusted_profit"] - baseline["adjusted_profit"]
        rows.append(
            {
                "seed": seed,
                "baseline": baseline,
                "policy": policy,
                "difference": difference,
            }
        )
        if seed == 1001:
            seed1001 = (baseline, policy, context)
            print("\nSeed 1001 profit and supporting metrics")
            print(
                "metric | M3 baseline | baseline_buffer25"
            )
            keys = (
                "adjusted_profit",
                "revenue",
                "purchases",
                "starting_inventory_value",
                "ending_inventory_value",
                "food_cost_pct",
                "waste",
                "inventory_turnover",
                "stockout_count",
                "lost_sales_count",
                "lost_sales_dollars",
                "substitution_rate",
                "fill_rate",
            )
            for key in keys:
                print(f"{key} | {baseline[key]:.6f} | {policy[key]:.6f}")
            print_storage_diagnostics(
                context["connection"],
                {
                    "baseline": context["baseline_run_id"],
                    "baseline_buffer25": context["policy_run_id"],
                },
            )

    differences_8422ce1 = {
        1001: 24985.99,
        1002: 21818.47,
        1003: 7712.42,
        1004: 31145.26,
        1005: 13421.84,
        1006: 28879.79,
        1007: 22133.16,
        1008: 24737.11,
        1009: 14103.00,
        1010: 20973.90,
    }
    print(
        "\nSeed | baseline profit | policy profit | 8422ce1 difference | "
        "new difference | baseline revenue"
    )
    for row in rows:
        print(
            f"{row['seed']} | {row['baseline']['adjusted_profit']:.2f} | "
            f"{row['policy']['adjusted_profit']:.2f} | "
            f"{differences_8422ce1[row['seed']]:.2f} | "
            f"{row['difference']:.2f} | "
            f"{row['baseline']['revenue']:.2f}"
        )
    summary = paired_summary(
        [row["difference"] for row in rows],
        [row["baseline"]["revenue"] for row in rows],
    )
    print("\nPaired summary")
    for key, value in summary.items():
        print(f"{key}: {value}")
    old_mean_difference = sum(differences_8422ce1.values()) / len(
        differences_8422ce1
    )
    print(
        "D6: "
        f"{'PASS' if summary['pass'] else 'FAIL'}; "
        f"8422ce1 mean advantage={old_mean_difference:.2f}; "
        f"new mean advantage={summary['mean_difference']:.2f}; "
        f"advantage reduction={old_mean_difference - summary['mean_difference']:.2f}"
    )

    baseline395 = seed1001[0]

    config365 = load_config()
    config365["world"]["day_count"] = 365
    config365["world"]["policy_days"] = 365
    world365 = generate_world(1001, config365, seed_set="development")
    connection365 = sqlite3.connect(":memory:")
    create_schema(connection365)
    run_id365 = "m3-baseline-365"
    run_simulation(
        connection365,
        world365,
        config365,
        run_id365,
        BaselinePolicy(config365),
    )
    metrics365 = evaluate_run(connection365, run_id365, config365)

    revenue395 = baseline395["revenue"]
    waste395 = baseline395["waste"]
    stockouts395 = baseline395["stockout_count"]
    print("\n395-day baseline vs 365-day M3 baseline")
    print(
        f"395 revenue={revenue395:.2f}, waste={waste395:.2f}, "
        f"stockouts={stockouts395}"
    )
    print(
        f"365 revenue={metrics365['revenue']:.2f}, waste={metrics365['waste']:.2f}, "
        f"stockouts={metrics365['stockout_count']}"
    )
    baseline_connection = seed1001[2]["connection"]
    baseline_run_id = seed1001[2]["baseline_run_id"]
    first365_revenue = baseline_connection.execute(
        """
        SELECT COALESCE(SUM(revenue), 0) FROM sales_daily
        WHERE run_id = ? AND day_number <= 365
        """,
        (baseline_run_id,),
    ).fetchone()[0]
    first365_waste = baseline_connection.execute(
        """
        SELECT COALESCE(SUM(cost), 0) FROM waste_log
        WHERE run_id = ? AND day_number <= 365
        """,
        (baseline_run_id,),
    ).fetchone()[0]
    first365_stockouts = baseline_connection.execute(
        """
        SELECT COUNT(*) FROM item_stockouts
        WHERE run_id = ? AND day_number <= 365
        """,
        (baseline_run_id,),
    ).fetchone()[0]
    print(
        "Days 1-365 in 395 run "
        f"(revenue={first365_revenue:.2f}, waste={first365_waste:.2f}, "
        f"stockouts={first365_stockouts}); 365-run differences "
        f"are the settlement-period totals."
    )


if __name__ == "__main__":
    main()
