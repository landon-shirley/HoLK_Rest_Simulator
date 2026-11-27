"""Check the inventory refactor against a fixed order policy."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulator import (
    BaselinePolicy,
    create_schema,
    generate_world,
    load_config,
    run_simulation,
)
from simulator.policy import OrderLine


class FixedPolicy:
    name = "fixed-inventory-equivalence"

    def __init__(self, quantities):
        self.quantities = quantities

    def decide(self, observation):
        today = observation["calendar"]["horizon"][0]
        if not today["is_open"]:
            return []
        return [
            OrderLine(item, quantity, "fixed equivalence quantity")
            for item, quantity in self.quantities.items()
        ]


def metrics(connection, run_id):
    revenue = connection.execute(
        "SELECT COALESCE(SUM(revenue), 0) FROM sales_daily WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    stockouts = connection.execute(
        "SELECT COUNT(*) FROM item_stockouts WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    lost_sales = connection.execute(
        """
        SELECT COUNT(*) FROM substitutions
        WHERE run_id = ? AND outcome IN (
            'left', 'lost_sale', 'unavailable_substitute', 'no_entree'
        )
        """,
        (run_id,),
    ).fetchone()[0]
    waste = connection.execute(
        "SELECT COALESCE(SUM(cost), 0) FROM waste_log WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    waste_by_ingredient = dict(
        connection.execute(
            """
            SELECT ingredient_id, COALESCE(SUM(cost), 0)
            FROM waste_log WHERE run_id = ?
            GROUP BY ingredient_id
            """,
            (run_id,),
        ).fetchall()
    )
    return {
        "revenue": float(revenue),
        "waste": float(waste),
        "stockouts": int(stockouts),
        "lost_sales": int(lost_sales),
        "waste_by_ingredient": waste_by_ingredient,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--commit-label", required=True)
    parser.add_argument("--quantities-json")
    parser.add_argument("--quantities-file")
    args = parser.parse_args()

    config = load_config()
    config["world"]["day_count"] = 365
    config["world"]["policy_days"] = 365
    config["world"]["policy_days"] = 364
    world = generate_world(1001, config, seed_set="development")

    baseline_connection = sqlite3.connect(":memory:")
    create_schema(baseline_connection)
    baseline_run = run_simulation(
        baseline_connection,
        world,
        config,
        "baseline-first-day-quantities",
        BaselinePolicy(config),
    )
    if args.quantities_file:
        quantities = json.loads(Path(args.quantities_file).read_text())
    elif args.quantities_json:
        quantities = json.loads(args.quantities_json)
    else:
        quantities = dict(
            baseline_connection.execute(
                """
                SELECT ingredient_id, quantity
                FROM purchase_orders
                WHERE run_id = ? AND placed_day = 1
                """,
                (baseline_run["run_id"],),
            ).fetchall()
        )
    baseline_connection.close()

    fixed_connection = sqlite3.connect(":memory:")
    create_schema(fixed_connection)
    fixed_run = run_simulation(
        fixed_connection,
        world,
        config,
        f"fixed-{args.commit_label}",
        FixedPolicy({item: float(quantity) for item, quantity in quantities.items()}),
    )
    result = metrics(fixed_connection, fixed_run["run_id"])
    print(
        f"Commit {args.commit_label} | seed 1001 | fixed quantities "
        f"from day-1 baseline | first-day lines {len(quantities)}"
    )
    print("Fixed quantities JSON:")
    print(json.dumps(quantities, sort_keys=True))
    print(f"Revenue: ${result['revenue']:,.2f}")
    print(f"Waste: ${result['waste']:,.2f}")
    print(f"Stockouts: {result['stockouts']}")
    print(f"Lost sales: {result['lost_sales']}")
    print("Waste by ingredient:")
    for ingredient, cost in sorted(
        result["waste_by_ingredient"].items(),
        key=lambda row: (-row[1], row[0]),
    ):
        print(f"{ingredient}: ${cost:,.2f}")
    fixed_connection.close()


if __name__ == "__main__":
    main()
