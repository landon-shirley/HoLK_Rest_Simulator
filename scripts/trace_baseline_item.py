"""Trace baseline supply accounting for one item and decision date."""

import argparse
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulator import (
    BaselinePolicy,
    create_schema,
    generate_world,
    load_config,
    run_simulation,
)


def _date_for(config, day_number):
    start = date.fromisoformat(config["world"]["start_date"])
    return (start + timedelta(days=day_number - 1)).isoformat()


def _expected_by_day(policy, item, observation, today_number, coverage_days):
    return {
        row["day_number"]: policy._expected_usage(
            item,
            row,
            today_number,
            observation["sales_history"],
        )
        for row in coverage_days
    }


def trace_item(connection, config, run_id, world, policy, item, target_day, label):
    observation = None

    class TracingPolicy:
        name = "baseline-trace"

        def decide(self, current):
            nonlocal observation
            if current["day_number"] != target_day:
                return policy.decide(current)
            observation = current
            today = current["calendar"]["horizon"][0]
            ingredient = policy.ingredients[item]
            coverage_days, delivery_after_next = policy._coverage_days(
                target_day,
                current["calendar"]["horizon"],
                policy.vendor_config[ingredient["vendor_id"]],
            )
            coverage_end = delivery_after_next - 1
            expected_by_day = _expected_by_day(
                policy, item, current, target_day, coverage_days
            )
            expected_usage = sum(expected_by_day.values())
            target, safety_amount, saturday_amount = policy._order_target(
                expected_usage,
                saturday_usage=policy._saturday_usage_served(
                    coverage_days,
                    expected_by_day,
                    policy._planned_delivery_day(
                        target_day,
                        current["calendar"]["horizon"],
                        policy.vendor_config[ingredient["vendor_id"]],
                    ),
                ),
                is_seafood=ingredient["vendor_id"] == "seafood",
                is_protein=ingredient.get("protein", False),
            )
            on_hand = current["inventory"][item]["lots"]
            open_orders = [
                order
                for order in current["open_orders"]
                if order["ingredient_id"] == item
            ]
            usable_by_source, usable_by_supply, _ = policy._usable_supply_details(
                item,
                ingredient,
                target_day,
                coverage_end,
                coverage_days,
                expected_by_day,
                on_hand,
                open_orders,
            )
            lines = policy.decide(current)
            line = next(
                (candidate for candidate in lines if candidate.ingredient_id == item),
                None,
            )

            print(
                f"\nCommit {label} | seed 1001 | item {item} | "
                f"safety_buffer {config['baseline']['safety_buffer']:.2f} | "
                f"saturday_seafood_buffer "
                f"{config['baseline']['saturday_seafood_buffer']:.2f}"
            )
            print(
                f"Decision date {today['date']} | coverage start "
                f"{coverage_days[0]['date']} (coverage day 1) | coverage end "
                f"{_date_for(config, coverage_end)} (day {coverage_end})"
            )
            print(
                "On-hand lots:\n"
                "lot_id | quantity | received_date | expiry_date | "
                "COUNTED | quantity_counted"
            )
            for lot in on_hand:
                lot_id = str(lot.get("lot_id", "on-hand"))
                counted = usable_by_supply.get(("on_hand", lot_id), 0.0)
                expiry = lot["last_usable_day"]
                print(
                    f"{lot_id} | {lot['quantity']:.3f} | "
                    f"{_date_for(config, lot.get('received_day', target_day))} | "
                    f"{'shelf-stable' if expiry is None else _date_for(config, expiry)} | "
                    f"{'yes' if counted > 1e-12 else 'no'} | {counted:.3f}"
                )
            print(
                "Open orders:\n"
                "order_id | quantity | order_date | arrival_date | "
                "arriving_stock_expiry | COUNTED | quantity_counted"
            )
            shelf_life = ingredient.get("shelf_life_days")
            for index, order in enumerate(open_orders):
                order_id = str(order.get("order_line_id", order["expected_delivery_day"]))
                counted = usable_by_supply.get(("open", order_id), 0.0)
                arrival = order["expected_delivery_day"]
                expiry = None if shelf_life is None else arrival + shelf_life - 1
                print(
                    f"{order_id} | {order['quantity']:.3f} | "
                    f"{_date_for(config, order['placed_day'])} | "
                    f"{_date_for(config, arrival)} | "
                    f"{'shelf-stable' if expiry is None else _date_for(config, expiry)} | "
                    f"{'yes' if counted > 1e-12 else 'no'} | {counted:.3f}"
                )
            usable_lots = usable_by_source["on_hand"]
            usable_open = usable_by_source["open"]
            print(
                f"Total counted on-hand {usable_lots:.3f} | "
                f"total counted open {usable_open:.3f} | "
                f"total usable supply {usable_lots + usable_open:.3f}"
            )
            print(
                f"Forecast demand over coverage {expected_usage:.3f} | "
                f"safety buffer {safety_amount:.3f} | "
                f"Saturday seafood buffer {saturday_amount:.3f} | "
                f"order-up-to level {target:.3f}"
            )
            print(
                f"Final order quantity {0.0 if line is None else line.quantity:.3f} | "
                f"reason {'none' if line is None else line.reason}"
            )
            return lines

    run_simulation(connection, world, config, run_id, TracingPolicy())


def coverage_audit(config):
    config = dict(config)
    config["world"] = dict(config["world"], day_count=365, policy_days=365)
    world = generate_world(1001, config, seed_set="development")
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    baseline = BaselinePolicy(config)
    window_ends = {}

    class AuditingPolicy:
        name = "baseline-coverage-audit"

        def decide(self, observation):
            today_number = observation["day_number"]
            horizon = observation["calendar"]["horizon"]
            for ingredient_id, ingredient in baseline.ingredients.items():
                vendor = baseline.vendor_config[ingredient["vendor_id"]]
                _, delivery_after_next = baseline._coverage_days(
                    today_number, horizon, vendor
                )
                window_ends[(ingredient_id, today_number)] = delivery_after_next - 1
            return baseline.decide(observation)

    run_id = "baseline-coverage-audit-1001"
    run_simulation(connection, world, config, run_id, AuditingPolicy())
    salmon_orders = connection.execute(
        """
        SELECT ingredient_id, placed_day, planned_delivery_day,
               actual_delivery_day, status
        FROM purchase_orders
        WHERE run_id = ? AND ingredient_id = 'salmon' AND placed_day <= 28
        ORDER BY placed_day, order_line_id
        """,
        (run_id,),
    ).fetchall()
    print("\nSalmon orders in the first four weeks:")
    print("order_date | arrival_date | coverage_start | coverage_end | status")
    for item, placed, planned, actual, status in salmon_orders:
        print(
            f"{_date_for(config, placed)} | "
            f"{_date_for(config, actual or planned)} | "
            f"{_date_for(config, placed)} | "
            f"{_date_for(config, window_ends[(item, placed)])} | {status}"
        )

    seafood_items = [
        item
        for item, ingredient in baseline.ingredients.items()
        if ingredient["vendor_id"] == "seafood"
    ]
    print("\nSeafood orders arriving after their coverage window:")
    print("ingredient | orders | after_window | rate")
    for item in seafood_items:
        rows = connection.execute(
            """
            SELECT placed_day, planned_delivery_day, actual_delivery_day
            FROM purchase_orders
            WHERE run_id = ? AND ingredient_id = ?
            ORDER BY placed_day, order_line_id
            """,
            (run_id, item),
        ).fetchall()
        late_count = sum(
            (actual or planned) > window_ends[(item, placed)]
            for placed, planned, actual in rows
        )
        rate = 100.0 * late_count / len(rows) if rows else 0.0
        print(f"{item} | {len(rows)} | {late_count} | {rate:.1f}%")
    connection.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit-label", required=True)
    parser.add_argument("--item", required=True)
    parser.add_argument("--date", required=True)
    parser.add_argument("--audit-coverage", action="store_true")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    config["world"]["day_count"] = 365
    config["world"]["policy_days"] = 365
    world = generate_world(1001, config, seed_set="development")
    if args.date.isdigit():
        target_day = int(args.date)
    else:
        target_day = next(
            row["day_number"]
            for row in world.daily
            if row["calendar_date"] == args.date
        )
    run_id = f"trace-{args.commit_label}-{args.item}-{target_day}"
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    trace_item(
        connection,
        config,
        run_id,
        world,
        BaselinePolicy(config),
        args.item,
        target_day,
        args.commit_label,
    )
    connection.close()
    if args.audit_coverage:
        coverage_audit(load_config())


if __name__ == "__main__":
    main()
