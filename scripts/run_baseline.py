"""Run the baseline policy for one development year and print diagnostics."""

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


def main() -> None:
    config = load_config()
    print(
        f"Seed: 1001 | policy days 1-{config['world']['policy_days']}, "
        f"settlement {config['world']['policy_days'] + 1}-{config['world']['day_count']} | "
        f"safety_buffer: "
        f"{config['baseline']['safety_buffer']:.2f} | "
        f"saturday_seafood_buffer: "
        f"{config['baseline']['saturday_seafood_buffer']:.2f}"
    )
    world = generate_world(1001, config, seed_set="development")
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    result = run_simulation(
        connection,
        world,
        config,
        "baseline-development-1001",
        BaselinePolicy(config),
    )
    sales = connection.execute(
        "SELECT COALESCE(SUM(usage_cost), 0), COALESCE(SUM(revenue), 0) "
        "FROM sales_daily WHERE run_id = ?",
        (result["run_id"],),
    ).fetchone()
    stockout_count = connection.execute(
        "SELECT COUNT(*) FROM item_stockouts WHERE run_id = ?",
        (result["run_id"],),
    ).fetchone()[0]
    lost_sales = connection.execute(
        """
        SELECT COUNT(*) FROM substitutions
        WHERE run_id = ? AND outcome IN (
            'left', 'lost_sale', 'unavailable_substitute', 'no_entree'
        )
        """,
        (result["run_id"],),
    ).fetchone()[0]
    seafood_ingredients = {
        ingredient_id
        for ingredient_id, ingredient in config["inventory"]["ingredients"].items()
        if ingredient["vendor_id"] == "seafood"
    }
    weekday_by_day = {row["day_number"]: row["day_of_week"] for row in world.daily}
    waste_rows = connection.execute(
        "SELECT day_number, ingredient_id, cost FROM waste_log WHERE run_id = ?",
        (result["run_id"],),
    ).fetchall()
    saturday_close_seafood_waste = 0.0
    for day_number, day_name in weekday_by_day.items():
        if day_name != "Saturday":
            continue
        saturday_close_seafood_waste += sum(
            cost
            for waste_day, ingredient_id, cost in waste_rows
            if ingredient_id in seafood_ingredients
            and waste_day in (day_number + 1, day_number + 2)
        )

    seafood_items = {
        item_id
        for item_id, recipe in config["inventory"]["recipes"].items()
        if seafood_ingredients.intersection(recipe)
    }
    monday_lunch_seafood_stockouts = sum(
        1
        for item_id, day_number, daypart in connection.execute(
            "SELECT item_id, day_number, daypart FROM item_stockouts "
            "WHERE run_id = ?",
            (result["run_id"],),
        )
        if item_id in seafood_items
        and daypart == "lunch"
        and weekday_by_day.get(day_number) == "Monday"
    )
    food_cost_percent = sales[0] / sales[1] * 100 if sales[1] else 0.0
    print(f"Revenue: ${sales[1]:,.2f}")
    print(f"Food cost: {food_cost_percent:.1f}%")
    print(f"Waste: ${result['waste_cost']:,.2f}")
    print(f"Stockout count: {stockout_count}")
    print(f"Lost sales: {lost_sales}")
    print(f"Seafood waste at Saturday close: ${saturday_close_seafood_waste:,.2f}")
    print(f"Seafood stockouts at Monday lunch: {monday_lunch_seafood_stockouts}")
    connection.close()


if __name__ == "__main__":
    main()
