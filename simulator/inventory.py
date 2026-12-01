"""M2 inventory, purchasing, delivery, service, and daily operations."""

import copy
import hashlib
import json
import math
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Sequence

from simulator.database import persist_world
from simulator.events import disabled_items, resolve
from simulator.policy import OrderLine, Policy, PullLine
from simulator.world import (
    World,
    _active_events,
    add_on_courses,
    add_on_mix,
)


def needs_thaw_pull(ingredient: dict[str, Any]) -> bool:
    return bool(ingredient.get("frozen", False)) and not bool(
        ingredient.get("usable_from_frozen", False)
    )


def _validate_inventory_config(config: dict[str, Any]) -> None:
    inventory = config["inventory"]
    vendors = {vendor["vendor_id"]: vendor for vendor in config["vendors"]}
    if inventory["shrink_rate"] != 0:
        raise ValueError("M2 requires the configured placeholder shrink_rate to be 0")
    if inventory["starting_inventory_days"] < 0:
        raise ValueError("starting_inventory_days must not be negative")
    storage_areas = inventory.get("storage_areas", {})
    if not {"dry", "cooler"}.issubset(storage_areas):
        raise ValueError("inventory.storage_areas must define dry and cooler")
    for area_id, area in storage_areas.items():
        if area["storage_days"] <= 0:
            raise ValueError(f"{area_id} storage_days must be positive")

    ingredients = inventory["ingredients"]
    for ingredient_id, ingredient in ingredients.items():
        if ingredient["vendor_id"] not in vendors:
            raise ValueError(f"{ingredient_id} references an unknown vendor")
        if "protein" in ingredient and not isinstance(
            ingredient["protein"], bool
        ):
            raise ValueError(f"{ingredient_id} protein flag must be boolean")
        if ingredient["unit_cost"] < 0:
            raise ValueError(f"{ingredient_id} has a negative unit cost")
        has_shelf_life = "shelf_life_days" in ingredient
        shelf_stable = ingredient.get("shelf_stable", False)
        frozen = ingredient.get("frozen", False)
        usable_from_frozen = ingredient.get("usable_from_frozen", False)
        if frozen and not isinstance(usable_from_frozen, bool):
            raise ValueError(f"{ingredient_id} usable_from_frozen must be boolean")
        if frozen and usable_from_frozen:
            frozen_life = ingredient.get("frozen_shelf_life_days")
            if (
                not isinstance(frozen_life, int)
                or isinstance(frozen_life, bool)
                or frozen_life < 1
                or ingredient.get("thaw_days") != 0
                or has_shelf_life
                or shelf_stable
            ):
                raise ValueError(
                    f"{ingredient_id} usable-from-frozen stock needs a positive "
                    "frozen_shelf_life_days, zero thaw_days and no thawed shelf life"
                )
        elif has_shelf_life == shelf_stable:
            raise ValueError(
                f"{ingredient_id} must have either shelf_life_days or shelf_stable"
            )
        if has_shelf_life and ingredient["shelf_life_days"] < 1:
            raise ValueError(f"{ingredient_id} shelf life must be at least one day")
        if needs_thaw_pull(ingredient):
            # D47: frozen stock is pulled to thaw; it must become usable
            # before its life (counted from the pull) runs out.
            thaw_days = ingredient.get("thaw_days")
            if shelf_stable or not isinstance(thaw_days, int) or thaw_days < 0:
                raise ValueError(
                    f"{ingredient_id} is frozen and needs shelf_life_days and "
                    "a non-negative integer thaw_days"
                )
            if thaw_days >= ingredient["shelf_life_days"]:
                raise ValueError(
                    f"{ingredient_id} thaw_days must be less than shelf_life_days"
                )
        storage_area = _storage_area(ingredient)
        if storage_area not in storage_areas:
            raise ValueError(
                f"{ingredient_id} resolves to unknown storage area {storage_area}"
            )

    menu_items = config["menu_items"]
    recipes = inventory["recipes"]
    if set(recipes) != set(menu_items):
        raise ValueError("Every menu item must have exactly one recipe")
    for item_id, recipe in recipes.items():
        if not recipe:
            raise ValueError(f"{item_id} recipe must not be empty")
        for ingredient_id, quantity in recipe.items():
            if ingredient_id not in ingredients or quantity <= 0:
                raise ValueError(f"{item_id} has an invalid recipe line")
    for ingredient_id in inventory.get("garnish_ingredients", []):
        if ingredient_id not in ingredients:
            raise ValueError(f"Unknown garnish ingredient {ingredient_id}")
    for side_id, options in inventory.get("side_substitutes", {}).items():
        if side_id not in ingredients or side_id in inventory.get(
            "garnish_ingredients", []
        ):
            raise ValueError(f"Invalid side ingredient {side_id}")
        if not options or any(
            not option.get("name")
            or not option.get("uses")
            or any(
                ingredient_id not in ingredients or quantity <= 0
                for ingredient_id, quantity in option["uses"].items()
            )
            for option in options
        ):
            raise ValueError(f"{side_id} has an invalid side substitute")
    for ingredient_id in inventory.get("staple_ingredients", []):
        if ingredient_id not in ingredients:
            raise ValueError(f"Unknown staple ingredient {ingredient_id}")
    if not 0 <= inventory.get("staple_recovery_rate", 0.0) <= 1:
        raise ValueError("staple_recovery_rate must be between 0 and 1")

    for vendor_id, vendor in vendors.items():
        if vendor.get("minimum_order", 0) < 0:
            raise ValueError(f"{vendor_id} minimum order must not be negative")
        if _delivery_time(vendor) not in ("morning", "afternoon"):
            raise ValueError(f"{vendor_id} delivery_time must be morning or afternoon")

    for course, groups in config["substitution"]["groups"].items():
        for group in groups:
            if len(group) < 2 or any(
                item_id not in menu_items or menu_items[item_id]["course"] != course
                for item_id in group
            ):
                raise ValueError(f"Invalid {course} substitution group")
    if "pan_seared_salmon" in menu_items:
        salmon_outcomes = config["substitution"]["salmon_86_outcomes"]
        if (
            not salmon_outcomes
            or salmon_outcomes[-1]["upper_bound"] != 1.0
            or any(
                not 0 < outcome["upper_bound"] <= 1
                for outcome in salmon_outcomes
            )
            or any(
                salmon_outcomes[index]["upper_bound"]
                >= salmon_outcomes[index + 1]["upper_bound"]
                for index in range(len(salmon_outcomes) - 1)
            )
        ):
            raise ValueError("Salmon 86'd outcomes must partition [0, 1)")


def _average_daily_use(
    config: dict[str, Any], world: World
) -> dict[str, float]:
    policy_days = int(
        config["world"].get("policy_days", len(world.daily))
    )
    policy_world = [
        row
        for row in world.daily
        if row["day_number"] <= policy_days
    ]
    # Capacity and opening stock are physical facts set before the year starts,
    # so injected events must not move them: use event-free expected covers
    # and count only days that are open without events (a holiday opening of
    # a closed Sunday is not a normal open day).
    event_free = {
        day_number: dict(covers)
        for day_number, covers in world.event_free_expected_covers
    }

    def normally_open(row: dict[str, Any]) -> bool:
        if not event_free:
            return bool(row["is_open"])
        return not any(
            event["type"] == "closure"
            for event in json.loads(row["active_calendar_events"])
        )

    open_days = sum(normally_open(row) for row in policy_world)
    if open_days == 0:
        return {key: 0.0 for key in config["inventory"]["ingredients"]}

    def expected_covers(row: dict[str, Any], daypart: str) -> float:
        if event_free:
            return event_free[row["day_number"]][daypart]
        return row[f"expected_{daypart}_covers"]

    covers_by_daypart = {
        daypart: sum(expected_covers(row, daypart) for row in policy_world)
        / open_days
        for daypart in config["world"]["dayparts"]
    }
    expected = {key: 0.0 for key in config["inventory"]["ingredients"]}
    for daypart, covers in covers_by_daypart.items():
        mixes = [(1.0, config["sales_mix"]["entree"][daypart])]
        mixes.extend(
            (
                config["sales_mix"]["add_on_rates"][daypart][course],
                add_on_mix(config, course, daypart),
            )
            for course in add_on_courses(config)
        )
        for attach_rate, mix in mixes:
            for item_id, item_share in mix.items():
                for ingredient_id, quantity in config["inventory"]["recipes"][
                    item_id
                ].items():
                    expected[ingredient_id] += (
                        covers * attach_rate * item_share * quantity
                    )
    return expected


def _storage_area(ingredient: dict[str, Any]) -> str:
    if "storage_area" in ingredient:
        return ingredient["storage_area"]
    if ingredient.get("frozen", False):
        return "freezer"
    return "dry" if ingredient.get("shelf_stable", False) else "cooler"


def _delivery_time(vendor: dict[str, Any]) -> str:
    """D46: when a vendor's deliveries arrive. Morning deliveries are in
    before lunch; afternoon ones arrive after lunch, before dinner."""
    return vendor.get("delivery_time", "morning")


def _is_frozen(config: dict[str, Any], ingredient_id: str) -> bool:
    return bool(config["inventory"]["ingredients"][ingredient_id].get("frozen", False))


def _storage_capacities(
    config: dict[str, Any], average_daily_use: dict[str, float]
) -> dict[str, float]:
    storage_areas = config["inventory"]["storage_areas"]
    ingredients = config["inventory"]["ingredients"]
    return {
        ingredient_id: (
            float(average_daily_use[ingredient_id])
            * storage_areas[_storage_area(ingredient)]["storage_days"]
        )
        for ingredient_id, ingredient in ingredients.items()
    }


def _day_storage_capacities(
    world: World, storage_capacities: dict[str, float], day_number: int
) -> dict[str, float]:
    """Storage capacities on one day, after injected capacity impacts."""
    if not world.events:
        return storage_capacities
    return {
        ingredient_id: float(
            resolve(
                world.events,
                f"inventory.{ingredient_id}.storage_capacity",
                capacity,
                day_number,
            )
        )
        for ingredient_id, capacity in storage_capacities.items()
    }


def _days_until_first_delivery(
    config: dict[str, Any], world: World, vendor: dict[str, Any]
) -> int:
    """Open days the opening stock must serve before a day-1 order can land:
    open days before that delivery, plus its own day when the vendor
    delivers after lunch (D46). Pre-opening orders bring this stock in
    before day 1 (D48)."""
    vendor_id = vendor["vendor_id"]
    is_delivery = {
        row["day_number"]: bool(row["is_delivery_day"])
        for row in world.vendor_daily
        if row["vendor_id"] == vendor_id
    }
    arrival = 1 + int(vendor["lead_time_days"])
    while arrival in is_delivery and not is_delivery[arrival]:
        arrival += 1
    open_by_day = {row["day_number"]: bool(row["is_open"]) for row in world.daily}
    days = sum(open_by_day.get(day, False) for day in range(1, arrival))
    if _delivery_time(vendor) == "afternoon" and open_by_day.get(arrival, False):
        days += 1
    return days


def _opening_split(
    config: dict[str, Any],
    world: World,
    average_daily_use: dict[str, float] | None = None,
) -> dict[str, tuple[float, float]]:
    """Opening stock per ingredient as (ready, frozen) quantities (D48).

    Orders come in before opening day, so each ingredient opens with enough
    average use to last until the first delivery a day-1 order can bring:
    at least starting_inventory_days, and no more than its shelf life. A
    frozen ingredient (D47) opens with starting_inventory_days thawed and
    ready, and a full freezer."""
    if average_daily_use is None:
        average_daily_use = _average_daily_use(config, world)
    days = config["inventory"]["starting_inventory_days"]
    ingredients = config["inventory"]["ingredients"]
    vendors = {vendor["vendor_id"]: vendor for vendor in config["vendors"]}
    freezer_days = config["inventory"]["storage_areas"].get("freezer", {}).get(
        "storage_days", 0
    )
    split = {}
    for ingredient_id, quantity in average_daily_use.items():
        ingredient = ingredients[ingredient_id]
        if ingredient.get("frozen", False):
            if needs_thaw_pull(ingredient):
                split[ingredient_id] = (quantity * days, quantity * freezer_days)
            else:
                split[ingredient_id] = (0.0, quantity * freezer_days)
            continue
        ready_days = max(
            days,
            _days_until_first_delivery(
                config, world, vendors[ingredient["vendor_id"]]
            ),
        )
        if not ingredient.get("shelf_stable", False):
            ready_days = min(ready_days, ingredient["shelf_life_days"])
        split[ingredient_id] = (quantity * ready_days, 0.0)
    return split


def _starting_quantities(
    config: dict[str, Any],
    world: World,
    average_daily_use: dict[str, float] | None = None,
) -> dict[str, float]:
    return {
        ingredient_id: ready + frozen
        for ingredient_id, (ready, frozen) in _opening_split(
            config, world, average_daily_use
        ).items()
    }


def _canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _vendor_delivery_day(
    target_day: int,
    vendor_id: str,
    vendor_config: dict[str, dict[str, Any]],
    vendor_rows: dict[tuple[int, str], dict[str, Any]],
    world_daily: dict[int, dict[str, Any]],
    config: dict[str, Any],
) -> int:
    weekdays = set(vendor_config[vendor_id]["delivery_weekdays"])
    start_date = date.fromisoformat(config["world"]["start_date"])
    weekly_closures = set(config["world"]["calendar"]["weekly_closed_days"])
    configured_closures = {
        event["date"]
        for event in config["world"]["calendar"]["closure_dates"]
    }
    day_number = max(target_day, 1)
    while True:
        if day_number in world_daily:
            if vendor_rows[(day_number, vendor_id)]["is_delivery_day"]:
                return day_number
        else:
            calendar_date = start_date + timedelta(days=day_number - 1)
            if (
                calendar_date.strftime("%A") in weekdays
                and calendar_date.strftime("%A") not in weekly_closures
                and calendar_date.isoformat() not in configured_closures
            ):
                return day_number
        day_number += 1


def _add_lot(
    connection: sqlite3.Connection,
    run_id: str,
    ingredient_id: str,
    quantity: float,
    unit_cost: float,
    received_day: int,
    config: dict[str, Any],
    lot_counter: list[int],
    lots: dict[str, list[dict[str, Any]]],
    state: str | None = None,
    last_usable_day: int | None = None,
    usable_from_day: int | None = None,
) -> dict[str, Any] | None:
    """Add a lot. A frozen ingredient's delivery goes into the freezer
    (state frozen, never expires) unless a state is given (D47)."""
    if quantity <= 0:
        return None
    ingredient = config["inventory"]["ingredients"][ingredient_id]
    if state is None:
        state = "frozen" if ingredient.get("frozen", False) else "fresh"
    usable_from_frozen = (
        state == "frozen" and bool(ingredient.get("usable_from_frozen", False))
    )
    if usable_from_frozen:
        last_usable_day = received_day + ingredient["frozen_shelf_life_days"] - 1
    elif state == "frozen" or ingredient.get("shelf_stable", False):
        last_usable_day = None
    elif last_usable_day is None:
        last_usable_day = received_day + ingredient["shelf_life_days"] - 1
    lot_counter[0] += 1
    lot_id = f"{run_id}-lot-{lot_counter[0]}"
    lot = {
        "lot_id": lot_id,
        "ingredient_id": ingredient_id,
        "quantity": float(quantity),
        "unit_cost": float(unit_cost),
        "received_day": received_day,
        "last_usable_day": last_usable_day,
        "state": state,
        "usable_from_day": usable_from_day,
    }
    if usable_from_frozen:
        lot["usable_from_frozen"] = True
    lots.setdefault(ingredient_id, []).append(lot)
    connection.execute(
        """
        INSERT INTO inventory_lots (
            lot_id, run_id, ingredient_id, quantity, unit_cost,
            received_day, last_usable_day, state, usable_from_day
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lot_id,
            run_id,
            ingredient_id,
            quantity,
            unit_cost,
            received_day,
            last_usable_day,
            state,
            usable_from_day,
        ),
    )
    return lot


def _is_usable(lot: dict[str, Any]) -> bool:
    """Fresh lots and explicitly usable-from-frozen lots can be served."""
    return lot.get("state", "fresh") == "fresh" or (
        lot.get("state") == "frozen" and lot.get("usable_from_frozen", False)
    )


def _quantity_on_hand(lots: dict[str, list[dict[str, Any]]], ingredient_id: str) -> float:
    """Quantity that can be served now (fresh lots only)."""
    return sum(lot["quantity"] for lot in lots.get(ingredient_id, ()) if _is_usable(lot))


def _quantity_in_state(
    lots: dict[str, list[dict[str, Any]]], ingredient_id: str, state: str
) -> float:
    return sum(
        lot["quantity"]
        for lot in lots.get(ingredient_id, ())
        if lot.get("state", "fresh") == state
    )


def _total_on_hand(lots: dict[str, list[dict[str, Any]]], ingredient_id: str) -> float:
    """Everything physically in the restaurant: fresh, thawing and frozen."""
    return sum(lot["quantity"] for lot in lots.get(ingredient_id, ()))


def _plate_plan(
    item_id: str,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    side_pick_u: float = 0.0,
) -> tuple[dict[str, float], list[tuple[str, str, float, str | None]]] | None:
    """What one plate of item_id uses from current stock, or None when the
    dish is 86'd.

    D53: a garnish ingredient that is short is served with whatever is on
    hand (none at all if it is out). D60: a side ingredient that is short is
    swapped for a side borrowed from another dish; the guest's pre-drawn
    side_pick_u picks evenly among the options fully on hand. Any other short
    ingredient, or a side with no option on hand, 86s the dish.
    Returns (quantity per ingredient, plate changes), where each change is
    (ingredient_id, "garnish_short" or "side_substituted", quantity short,
    side option name or None).
    """
    inventory = config["inventory"]
    garnishes = inventory.get("garnish_ingredients", ())
    sides = inventory.get("side_substitutes", {})
    uses: dict[str, float] = defaultdict(float)
    changes: list[tuple[str, str, float, str | None]] = []
    side_swaps: list[tuple[str, float]] = []
    available: dict[str, float] = {}

    def quantity_on_hand(ingredient_id: str) -> float:
        if ingredient_id not in available:
            available[ingredient_id] = _quantity_on_hand(lots, ingredient_id)
        return available[ingredient_id]

    for ingredient_id, quantity in inventory["recipes"][item_id].items():
        on_hand = quantity_on_hand(ingredient_id)
        if on_hand + 1e-12 >= quantity:
            uses[ingredient_id] += quantity
        elif ingredient_id in garnishes:
            if on_hand > 1e-12:
                uses[ingredient_id] += on_hand
            changes.append((ingredient_id, "garnish_short", quantity - on_hand, None))
        elif ingredient_id in sides:
            side_swaps.append((ingredient_id, quantity))
        else:
            return None

    def fits(plan: dict[str, float]) -> bool:
        for ingredient_id, quantity in plan.items():
            if quantity_on_hand(ingredient_id) + 1e-12 < quantity:
                return False
        return True

    for side_id, quantity in side_swaps:
        options = []
        for option in sides[side_id]:
            trial = defaultdict(float, uses)
            for ingredient_id, amount in option["uses"].items():
                trial[ingredient_id] += amount
            if fits(trial):
                options.append((option, trial))
        if not options:
            return None
        option, uses = options[min(int(side_pick_u * len(options)), len(options) - 1)]
        changes.append((side_id, "side_substituted", quantity, option["name"]))
    if not fits(uses):
        return None
    return dict(uses), changes


def _item_available(
    item_id: str,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    disabled: frozenset[str] = frozenset(),
) -> bool:
    if item_id in disabled:
        return False
    return _plate_plan(item_id, config, lots) is not None


def consume_quantity_fifo(
    lots: list[dict[str, Any]], quantity: float
) -> list[tuple[dict[str, Any], float]]:
    """Consume quantity from lots in the inventory service's FIFO order."""
    remaining = quantity
    consumed: list[tuple[dict[str, Any], float]] = []
    for lot in sorted(
        lots, key=lambda row: (row["received_day"], row["lot_id"])
    ):
        if not _is_usable(lot):
            continue
        used = min(remaining, lot["quantity"])
        if used <= 0:
            continue
        lot["quantity"] -= used
        remaining -= used
        consumed.append((lot, used))
        if remaining <= 1e-12:
            break
    return consumed


def _record_stockouts(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    daypart: str,
    guest_index: int,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    seen: set[str],
) -> None:
    for item_id in config["menu_items"]:
        if item_id not in seen and not _item_available(item_id, config, lots):
            seen.add(item_id)
            connection.execute(
                """
                INSERT INTO item_stockouts (
                    stockout_id, run_id, item_id, day_number, daypart, guest_index
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{run_id}-stockout-{day_number}-{daypart}-{item_id}",
                    run_id,
                    item_id,
                    day_number,
                    daypart,
                    guest_index,
                ),
            )


def _consume_recipe(
    connection: sqlite3.Connection,
    run_id: str,
    item_id: str,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    side_pick_u: float = 0.0,
) -> tuple[float, list[tuple[str, str, float, str | None]]]:
    plan = _plate_plan(item_id, config, lots, side_pick_u)
    if plan is None:
        raise RuntimeError(f"Cannot consume unavailable item {item_id}")
    uses, changes = plan
    consumption_cost = 0.0
    for ingredient_id, quantity in uses.items():
        consumed = consume_quantity_fifo(lots[ingredient_id], quantity)
        used_total = sum(used for _, used in consumed)
        for lot, used in consumed:
            consumption_cost += used * lot["unit_cost"]
            connection.execute(
                "UPDATE inventory_lots SET quantity = ? WHERE lot_id = ?",
                (lot["quantity"], lot["lot_id"]),
            )
        if quantity - used_total > 1e-9:
            raise RuntimeError(f"FIFO consumption underflow for {ingredient_id}")
        lots[ingredient_id][:] = [
            lot for lot in lots[ingredient_id] if lot["quantity"] > 1e-12
        ]
    return consumption_cost, changes


def _expire_lots(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    lots: dict[str, list[dict[str, Any]]],
    waste_counter: list[int],
) -> None:
    for ingredient_id, ingredient_lots in lots.items():
        for lot in ingredient_lots:
            last_usable_day = lot["last_usable_day"]
            if (
                lot["quantity"] > 0
                and last_usable_day is not None
                and last_usable_day < day_number
            ):
                quantity = lot["quantity"]
                unit_cost = lot["unit_cost"]
                cost = quantity * unit_cost
                lot["quantity"] = 0.0
                waste_counter[0] += 1
                connection.execute(
                    "UPDATE inventory_lots SET quantity = 0 WHERE lot_id = ?",
                    (lot["lot_id"],),
                )
                connection.execute(
                    """
                    INSERT INTO waste_log (
                        waste_id, run_id, day_number, ingredient_id,
                        quantity, unit_cost, cost, reason
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{run_id}-waste-{waste_counter[0]}",
                        run_id,
                        day_number,
                        ingredient_id,
                        quantity,
                        unit_cost,
                        cost,
                        "expired",
                    ),
                )
        lots[ingredient_id][:] = [
            lot for lot in ingredient_lots if lot["quantity"] > 0
        ]


def _observe(
    run_id: str,
    day_number: int,
    daily_row: dict[str, Any],
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    sales_history: list[dict[str, Any]],
    connection: sqlite3.Connection,
    storage_capacities: dict[str, float],
    injected_events: tuple[Any, ...] = (),
) -> dict[str, Any]:
    calendar_date = date.fromisoformat(daily_row["calendar_date"])
    visible_events = tuple(
        event for event in injected_events if event.visibility != "hidden"
    )
    calendar_days = []
    for offset in range(15):
        target_date = calendar_date + timedelta(days=offset)
        day_name = target_date.strftime("%A")
        # Same calendar path as world generation; hidden events never leave it.
        # Only announced injected events go in, so a hidden event can neither
        # appear nor change whether a day looks open.
        known_events, day_is_open = _active_events(
            config, target_date, day_number + offset, visible_events
        )
        calendar_days.append(
            {
                "date": target_date.isoformat(),
                "day_number": day_number + offset,
                "day_of_week": day_name,
                "is_open": day_is_open,
                "known_events": known_events,
            }
        )

    today_forecasts = {
        int(lead_days): forecast
        for lead_days, forecast in json.loads(daily_row["weather_forecast"]).items()
    }
    weather_forecasts = []
    for offset in range(1, 8):
        available_leads = [lead for lead in today_forecasts if lead >= offset]
        if not available_leads:
            raise ValueError(
                f"No weather forecast is available for lead day {offset}"
            )
        lead_days = min(available_leads)
        forecast_date = calendar_date + timedelta(days=offset)
        weather_forecasts.append(
            {
                "date": forecast_date.isoformat(),
                "lead_days": lead_days,
                "forecast": today_forecasts[lead_days],
            }
        )

    has_d76_vendors = any(
        "next_day_miss_rate" in vendor for vendor in config["vendors"]
    )
    statuses = (
        "('pending', 'late', 'late_same_day')"
        if has_d76_vendors
        else "('pending', 'late')"
    )
    order_rows = connection.execute(
        f"""
        SELECT order_line_id, ingredient_id, vendor_id, quantity, placed_day,
            planned_delivery_day, actual_delivery_day, status
        FROM purchase_orders
        WHERE run_id = ? AND status IN {statuses}
        ORDER BY placed_day, order_line_id
        """,
        (run_id,),
    ).fetchall()
    open_orders = []
    for row in order_rows:
        order = {
            "order_line_id": row[0],
            "ingredient_id": row[1],
            "vendor_id": row[2],
            "quantity": row[3],
            "placed_day": row[4],
            "expected_delivery_day": row[6] or row[5],
        }
        if row[7] == "late_same_day":
            order["status"] = "late"
        else:
            order["status"] = row[7]
        if has_d76_vendors:
            order["late_type"] = {
                "late": "next_day_miss",
                "late_same_day": "same_day_late",
            }.get(row[7])
        open_orders.append(order)
    stockout_rows = connection.execute(
        """
        SELECT item_id, day_number, daypart, guest_index
        FROM item_stockouts
        WHERE run_id = ? AND day_number < ?
        ORDER BY day_number, daypart, guest_index, item_id
        """,
        (run_id, day_number),
    ).fetchall()
    inventory = {
        ingredient_id: {
            "quantity": _quantity_on_hand(lots, ingredient_id),
            "storage_capacity": storage_capacities[ingredient_id],
            "lots": [
                {
                    "lot_id": lot["lot_id"],
                    "quantity": lot["quantity"],
                    "received_day": lot["received_day"],
                    "last_usable_day": lot["last_usable_day"],
                }
                for lot in lots.get(ingredient_id, ())
                if lot["quantity"] > 0 and _is_usable(lot)
            ],
        }
        for ingredient_id in config["inventory"]["ingredients"]
    }
    for ingredient_id in config["inventory"]["ingredients"]:
        if not _is_frozen(config, ingredient_id):
            continue
        # D47: frozen stock and lots thawing in the walk-in. storage_capacity
        # is the freezer's; "quantity" and "lots" stay what can be served now.
        entry = inventory[ingredient_id]
        entry["frozen_quantity"] = _quantity_in_state(lots, ingredient_id, "frozen")
        entry["frozen_lots"] = [
            {
                "lot_id": lot["lot_id"],
                "quantity": lot["quantity"],
                "received_day": lot["received_day"],
            }
            for lot in lots[ingredient_id]
            if lot["quantity"] > 0 and lot["state"] == "frozen"
        ]
        entry["thawing_lots"] = [
            {
                "lot_id": lot["lot_id"],
                "quantity": lot["quantity"],
                "received_day": lot["received_day"],
                "usable_from_day": lot["usable_from_day"],
                "last_usable_day": lot["last_usable_day"],
            }
            for lot in lots[ingredient_id]
            if lot["quantity"] > 0 and lot["state"] == "thawing"
        ]
    return {
        "day_number": day_number,
        "calendar": {
            "date": daily_row["calendar_date"],
            "day_of_week": daily_row["day_of_week"],
            "is_open": bool(daily_row["is_open"]),
            "known_events": calendar_days[0]["known_events"],
            "horizon": calendar_days,
        },
        "weather_forecasts": weather_forecasts,
        "inventory": inventory,
        "sales_history": [dict(row) for row in sales_history],
        "stockout_history": [
            {
                "item_id": row[0],
                "day_number": row[1],
                "daypart": row[2],
                "guest_index": row[3],
            }
            for row in stockout_rows
        ],
        "open_orders": open_orders,
        "vendor_status": [
            {
                "vendor_id": vendor["vendor_id"],
                "lead_time_days": vendor["lead_time_days"],
                "minimum_order": vendor.get("minimum_order", 0),
                "delivery_weekdays": list(vendor["delivery_weekdays"]),
                "delivery_time": _delivery_time(vendor),
            }
            for vendor in config["vendors"]
        ],
    }


def _validate_pulls(
    decisions: Sequence[Any],
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
) -> list[PullLine]:
    """D47: pull lines must name a frozen ingredient, have a positive finite
    quantity and a reason, and not pull more than is in the freezer."""
    ingredients = config["inventory"]["ingredients"]
    pulls = [line for line in decisions if isinstance(line, PullLine)]
    totals: dict[str, float] = {}
    for line in pulls:
        if line.ingredient_id not in ingredients:
            raise ValueError(f"Policy pulled unknown ingredient {line.ingredient_id}")
        if not ingredients[line.ingredient_id].get("frozen", False):
            raise ValueError(f"{line.ingredient_id} is not a frozen ingredient")
        if not needs_thaw_pull(ingredients[line.ingredient_id]):
            raise ValueError(f"{line.ingredient_id} does not require a thaw pull")
        if not math.isfinite(line.quantity) or line.quantity <= 0:
            raise ValueError("Pull quantities must be finite and positive")
        if not isinstance(line.reason, str) or not line.reason:
            raise ValueError("Every pull line requires a reason")
        totals[line.ingredient_id] = totals.get(line.ingredient_id, 0.0) + line.quantity
    for ingredient_id, total in totals.items():
        frozen = _quantity_in_state(lots, ingredient_id, "frozen")
        if total > frozen + 1e-9:
            raise ValueError(
                f"Policy pulled {total:g} of {ingredient_id} but only "
                f"{frozen:g} is frozen"
            )
    return pulls


def _validate_orders(
    decisions: Sequence[OrderLine],
    config: dict[str, Any],
    unit_costs: dict[str, float] | None = None,
) -> list[OrderLine]:
    if isinstance(decisions, (str, bytes)):
        raise TypeError("Policy decisions must be a sequence of OrderLine values")
    ingredients = config["inventory"]["ingredients"]
    lines: list[OrderLine] = []
    vendor_totals: dict[str, float] = {}
    for line in decisions:
        if isinstance(line, PullLine):
            continue
        if not isinstance(line, OrderLine):
            raise TypeError("Policy decisions must contain OrderLine or PullLine values")
        if line.ingredient_id not in ingredients:
            raise ValueError(f"Policy ordered unknown ingredient {line.ingredient_id}")
        if not math.isfinite(line.quantity) or line.quantity <= 0:
            raise ValueError("Order quantities must be finite and positive")
        if not isinstance(line.reason, str) or not line.reason:
            raise ValueError("Every order line requires a reason")
        ingredient = ingredients[line.ingredient_id]
        unit_cost = (
            unit_costs[line.ingredient_id]
            if unit_costs is not None
            else ingredient["unit_cost"]
        )
        lines.append(line)
        vendor_totals[ingredient["vendor_id"]] = (
            vendor_totals.get(ingredient["vendor_id"], 0.0)
            + line.quantity * unit_cost
        )
    for vendor in config["vendors"]:
        total = vendor_totals.get(vendor["vendor_id"], 0.0)
        minimum = vendor.get("minimum_order", 0)
        if total > 0 and total + 1e-12 < minimum:
            raise ValueError(
                f"Orders for {vendor['vendor_id']} do not meet its minimum order"
            )
    return lines


def _receive_quantity_at_door(
    connection: sqlite3.Connection,
    run_id: str,
    order_line_id: str,
    ingredient_id: str,
    quantity: float,
    unit_cost: float,
    day_number: int,
    stage: str,
    config: dict[str, Any],
    storage_capacities: dict[str, float],
    lots: dict[str, list[dict[str, Any]]],
    lot_counter: list[int],
    delivery_counter: list[int],
    refused_counter: list[int],
) -> tuple[float, float]:
    capacity = storage_capacities[ingredient_id]
    # A frozen ingredient's capacity is freezer space (D47); thawing and
    # thawed stock do not use it.
    held = (
        _quantity_in_state(lots, ingredient_id, "frozen")
        if _is_frozen(config, ingredient_id)
        else _quantity_on_hand(lots, ingredient_id)
    )
    room = max(0.0, capacity - held)
    accepted = min(quantity, room)
    refused = quantity - accepted
    if accepted > 1e-12:
        delivery_counter[0] += 1
        connection.execute(
            """
            INSERT INTO deliveries (
                delivery_id, order_line_id, run_id, ingredient_id,
                delivery_day, stage, quantity, unit_cost
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"{run_id}-delivery-{delivery_counter[0]}",
                order_line_id,
                run_id,
                ingredient_id,
                day_number,
                stage,
                accepted,
                unit_cost,
            ),
        )
        _add_lot(
            connection,
            run_id,
            ingredient_id,
            accepted,
            unit_cost,
            day_number,
            config,
            lot_counter,
            lots,
        )
    if refused > 1e-12:
        refused_counter[0] += 1
        connection.execute(
            """
            INSERT INTO refused_deliveries (
                refused_delivery_id, order_line_id, run_id, ingredient_id,
                delivery_day, stage, quantity, unit_cost, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"{run_id}-refused-{refused_counter[0]}",
                order_line_id,
                run_id,
                ingredient_id,
                day_number,
                stage,
                refused,
                unit_cost,
                f"refused: shelf full (capacity {capacity:g})",
            ),
        )
    return accepted, refused


def _apply_delivery(
    connection: sqlite3.Connection,
    run_id: str,
    order: tuple[Any, ...],
    day_number: int,
    vendor_day: dict[str, Any],
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    lot_counter: list[int],
    delivery_counter: list[int],
    refused_counter: list[int],
    hotshots: list[tuple[str, str, float, float]],
    storage_capacities: dict[str, float],
) -> None:
    order_line_id, ingredient_id, quantity, unit_cost = order
    is_short = bool(vendor_day["is_short"])
    fill_fraction = vendor_day["fill_fraction"] if is_short else 1.0
    regular_quantity = quantity * fill_fraction
    _receive_quantity_at_door(
        connection,
        run_id,
        order_line_id,
        ingredient_id,
        regular_quantity,
        unit_cost,
        day_number,
        "regular",
        config,
        storage_capacities,
        lots,
        lot_counter,
        delivery_counter,
        refused_counter,
    )

    shortfall = quantity - regular_quantity
    if is_short and shortfall > 1e-12 and vendor_day["hotshot_recovers"]:
        hotshots.append((order_line_id, ingredient_id, shortfall, unit_cost))
    connection.execute(
        """
        UPDATE purchase_orders
        SET status = 'delivered', actual_delivery_day = ?
        WHERE order_line_id = ?
        """,
        (day_number, order_line_id),
    )


def _receive_deliveries(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    config: dict[str, Any],
    vendor_config: dict[str, dict[str, Any]],
    vendor_rows: dict[tuple[int, str], dict[str, Any]],
    world_daily: dict[int, dict[str, Any]],
    lots: dict[str, list[dict[str, Any]]],
    lot_counter: list[int],
    delivery_counter: list[int],
    refused_counter: list[int],
    hotshots: list[tuple[str, str, float, float]],
    storage_capacities: dict[str, float],
    same_day_late_rows: dict[tuple[int, str], dict[str, Any]] | None = None,
    delivery_time: str = "morning",
) -> None:
    """Receive (or mark late) deliveries due at this point in the day."""
    has_d76_vendors = any(
        "next_day_miss_rate" in vendor for vendor in vendor_config.values()
    )
    if same_day_late_rows is None:
        same_day_late_rows = {}
    statuses = (
        "('pending', 'late', 'late_same_day')"
        if has_d76_vendors
        else "('pending', 'late')"
    )
    due_lines = connection.execute(
        f"""
        SELECT order_line_id, ingredient_id, vendor_id, quantity, unit_cost,
            planned_delivery_day, status, actual_delivery_day
        FROM purchase_orders
        WHERE run_id = ? AND (
            (status = 'pending' AND planned_delivery_day = ?)
            OR (status IN {statuses} AND actual_delivery_day = ?)
        )
        ORDER BY placed_day, order_line_id
        """,
        (run_id, day_number, day_number),
    ).fetchall()
    for row in due_lines:
        (
            order_line_id,
            ingredient_id,
            vendor_id,
            quantity,
            unit_cost,
            planned_day,
            status,
            _,
        ) = row
        vendor = vendor_config[vendor_id]
        vendor_delivery_time = _delivery_time(vendor)
        if status == "late_same_day":
            receive_slot = (
                "afternoon" if vendor_delivery_time == "morning" else "late_morning"
            )
            if delivery_time != receive_slot:
                continue
        elif vendor_delivery_time != delivery_time:
            continue
        actual_day = day_number
        if status == "pending" and vendor_rows[(day_number, vendor_id)]["is_late"]:
            actual_day = _vendor_delivery_day(
                day_number + 1,
                vendor_id,
                vendor_config,
                vendor_rows,
                world_daily,
                config,
            )
            connection.execute(
                """
                UPDATE purchase_orders
                SET status = 'late', actual_delivery_day = ?
                WHERE order_line_id = ?
                """,
                (actual_day, order_line_id),
            )
            continue
        if (
            status == "pending"
            and has_d76_vendors
            and same_day_late_rows.get((day_number, vendor_id), {}).get(
                "is_same_day_late", 0
            )
        ):
            actual_day = (
                day_number
                if vendor_delivery_time == "morning"
                else day_number + 1
            )
            connection.execute(
                """
                UPDATE purchase_orders
                SET status = 'late_same_day', actual_delivery_day = ?
                WHERE order_line_id = ?
                """,
                (actual_day, order_line_id),
            )
            continue
        vendor_day = vendor_rows[(actual_day, vendor_id)]
        _apply_delivery(
            connection,
            run_id,
            (order_line_id, ingredient_id, quantity, unit_cost),
            actual_day,
            vendor_day,
            config,
            lots,
            lot_counter,
            delivery_counter,
            refused_counter,
            hotshots,
            storage_capacities,
        )


def _record_substitution(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    daypart: str,
    guest: dict[str, Any],
    course: str,
    original_item: str,
    result_item: str | None,
    outcome: str,
    decision_u: float,
    pick_u: float,
    substitution_counter: list[int],
) -> None:
    substitution_counter[0] += 1
    connection.execute(
        """
        INSERT INTO substitutions (
            substitution_id, run_id, day_number, daypart, guest_index, course,
            original_item, result_item, outcome, decision_u, pick_u
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"{run_id}-sub-{substitution_counter[0]}",
            run_id,
            day_number,
            daypart,
            guest["guest_index"],
            course,
            original_item,
            result_item,
            outcome,
            decision_u,
            pick_u,
        ),
    )


def _weighted_choice(
    candidates: list[str], mix: dict[str, float], pick_u: float
) -> str:
    total = sum(mix[item_id] for item_id in candidates)
    threshold = pick_u * total
    cumulative = 0.0
    for item_id in candidates:
        cumulative += mix[item_id]
        if threshold < cumulative:
            return item_id
    return candidates[-1]


def _unavailable_result(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    daypart: str,
    guest: dict[str, Any],
    course: str,
    original_item: str,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    substitution_counter: list[int],
    disabled: frozenset[str] = frozenset(),
) -> tuple[str | None, bool]:
    decision_u = guest[f"{course}_sub_decision_u"]
    pick_u = guest[f"{course}_sub_pick_u"]
    if course == "entree" and original_item == "pan_seared_salmon":
        outcome = next(
            value
            for value in config["substitution"]["salmon_86_outcomes"]
            if decision_u < value["upper_bound"]
        )
        action = outcome["action"]
        if action == "leave":
            result, label, leaves = None, "left", True
        elif action == "no_entree":
            result, label, leaves = None, "no_entree", False
        else:
            candidate = outcome["item_id"]
            if _item_available(candidate, config, lots, disabled):
                result, label, leaves = candidate, "substituted", False
            else:
                result, label, leaves = None, "unavailable_substitute", True
    elif decision_u >= config["substitution"]["share"]:
        result, label, leaves = None, "lost_sale", course == "entree"
    else:
        group = next(
            (
                group
                for group in config["substitution"]["groups"][course]
                if original_item in group
            ),
            [],
        )
        mix = (
            config["sales_mix"]["entree"][daypart]
            if course == "entree"
            else add_on_mix(config, course, daypart)
        )
        candidates = [
            item_id
            for item_id in group
            if item_id != original_item
            and _item_available(item_id, config, lots, disabled)
            and mix.get(item_id, 0) > 0
        ]
        if candidates:
            result = _weighted_choice(candidates, mix, pick_u)
            label, leaves = "substituted", False
        else:
            result, label, leaves = None, "lost_sale", course == "entree"
    _record_substitution(
        connection,
        run_id,
        day_number,
        daypart,
        guest,
        course,
        original_item,
        result,
        label,
        decision_u,
        pick_u,
        substitution_counter,
    )
    if leaves:
        # D20 A6: a guest who leaves also loses the starter and dessert they
        # had ordered; each is recorded as its own "left" row. Before this
        # fix only the salmon "leave" outcome recorded them.
        for add_on_course in add_on_courses(config):
            if guest[f"orders_{add_on_course}"]:
                _record_substitution(
                    connection,
                    run_id,
                    day_number,
                    daypart,
                    guest,
                    add_on_course,
                    guest[f"{add_on_course}_choice"],
                    None,
                    "left",
                    guest[f"{add_on_course}_sub_decision_u"],
                    guest[f"{add_on_course}_sub_pick_u"],
                    substitution_counter,
                )
    return result, leaves


def _sell_item(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    daypart: str,
    item_id: str,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    sold: dict[tuple[str, str], dict[str, float]],
    guest_index: int,
    side_pick_u: float = 0.0,
) -> None:
    usage_cost, changes = _consume_recipe(
        connection, run_id, item_id, config, lots, side_pick_u
    )
    for ingredient_id, change, quantity_short, detail in changes:
        connection.execute(
            """
            INSERT INTO plate_changes (
                run_id, day_number, daypart, guest_index, item_id,
                ingredient_id, change, quantity_short, detail
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                day_number,
                daypart,
                guest_index,
                item_id,
                ingredient_id,
                change,
                quantity_short,
                detail,
            ),
        )
    item = config["menu_items"][item_id]
    row = sold[(daypart, item_id)]
    row["quantity"] += 1
    row["revenue"] += item["price"]
    row["usage_cost"] += usage_cost


def _staple_plate_need(config: dict[str, Any]) -> dict[str, float]:
    """D59: the most one plate can use of each staple, counting borrowed
    sides, so a staple below this counts as run out."""
    inventory = config["inventory"]
    need = {}
    for ingredient_id in inventory.get("staple_ingredients", []):
        amounts = [
            recipe.get(ingredient_id, 0.0) for recipe in inventory["recipes"].values()
        ]
        for options in inventory.get("side_substitutes", {}).values():
            for option in options:
                amounts.append(option["uses"].get(ingredient_id, 0.0))
        need[ingredient_id] = max(amounts)
    return need


def _make_staple_top_up(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    daypart: str,
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    lot_counter: list[int],
    recovery: dict[tuple[int, str, str], int],
    average_daily_use: dict[str, float],
    plate_need: dict[str, float],
    unit_costs: dict[str, float] | None = None,
) -> Any:
    """D59: when a staple runs out during a daypart, the kitchen gets more
    right away if that day-daypart's pre-drawn recovery says so: one day of
    average use at unit cost, recorded in staple_top_ups and counted as a
    purchase. At most one top-up per staple per daypart; without one the
    staple stays out for the rest of the daypart."""
    tried: set[str] = set()
    ingredients = config["inventory"]["ingredients"]

    def top_up() -> None:
        for ingredient_id, need in plate_need.items():
            if ingredient_id in tried or need <= 0:
                continue
            if _quantity_on_hand(lots, ingredient_id) + 1e-12 >= need:
                continue
            tried.add(ingredient_id)
            if not recovery.get((day_number, daypart, ingredient_id), 0):
                continue
            quantity = max(average_daily_use.get(ingredient_id, 0.0), need)
            unit_cost = (
                unit_costs[ingredient_id]
                if unit_costs is not None
                else ingredients[ingredient_id]["unit_cost"]
            )
            lot = _add_lot(
                connection,
                run_id,
                ingredient_id,
                quantity,
                unit_cost,
                day_number,
                config,
                lot_counter,
                lots,
            )
            connection.execute(
                """
                INSERT INTO staple_top_ups (
                    run_id, day_number, daypart, ingredient_id, quantity,
                    unit_cost, lot_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    day_number,
                    daypart,
                    ingredient_id,
                    quantity,
                    unit_cost,
                    lot["lot_id"],
                ),
            )

    return top_up


def _serve_daypart(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    daypart: str,
    guests: list[dict[str, Any]],
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    sold: dict[tuple[str, str], dict[str, float]],
    substitution_counter: list[int],
    disabled: frozenset[str] = frozenset(),
    staple_top_up: Any = None,
) -> None:
    """Serve one daypart. Items in disabled are off the menu (injected event):
    guests who choose them go through the normal substitution logic, and they
    are never offered as substitutes. The 86'd log still records stock only."""
    seen_stockouts: set[str] = set()
    for guest in sorted(guests, key=lambda row: row["guest_index"]):
        guest_index = guest["guest_index"]
        if staple_top_up is not None:
            staple_top_up()  # D59: before stock is checked for this guest
        _record_stockouts(
            connection,
            run_id,
            day_number,
            daypart,
            guest_index,
            config,
            lots,
            seen_stockouts,
        )
        entree = guest["entree_choice"]
        if _item_available(entree, config, lots, disabled):
            _sell_item(
                connection, run_id, day_number, daypart, entree, config, lots, sold,
                guest_index,
                guest.get("side_pick_u", 0.0),
            )
            _record_stockouts(
                connection,
                run_id,
                day_number,
                daypart,
                guest_index,
                config,
                lots,
                seen_stockouts,
            )
        else:
            result, leaves = _unavailable_result(
                connection,
                run_id,
                day_number,
                daypart,
                guest,
                "entree",
                entree,
                config,
                lots,
                substitution_counter,
                disabled,
            )
            if leaves:
                continue
            if result is not None:
                _sell_item(
                    connection,
                    run_id,
                    day_number,
                    daypart,
                    result,
                    config,
                    lots,
                    sold,
                    guest_index,
                    guest.get("side_pick_u", 0.0),
                )
                _record_stockouts(
                    connection,
                    run_id,
                    day_number,
                    daypart,
                    guest_index,
                    config,
                    lots,
                    seen_stockouts,
                )

        for course in add_on_courses(config):
            if not guest[f"orders_{course}"]:
                continue
            if staple_top_up is not None:
                staple_top_up()
            item_id = guest[f"{course}_choice"]
            if _item_available(item_id, config, lots, disabled):
                _sell_item(
                    connection,
                    run_id,
                    day_number,
                    daypart,
                    item_id,
                    config,
                    lots,
                    sold,
                    guest_index,
                    guest.get("side_pick_u", 0.0),
                )
                _record_stockouts(
                    connection,
                    run_id,
                    day_number,
                    daypart,
                    guest_index,
                    config,
                    lots,
                    seen_stockouts,
                )
            else:
                result, _ = _unavailable_result(
                    connection,
                    run_id,
                    day_number,
                    daypart,
                    guest,
                    course,
                    item_id,
                    config,
                    lots,
                    substitution_counter,
                    disabled,
                )
                if result is not None:
                    _sell_item(
                        connection,
                        run_id,
                        day_number,
                        daypart,
                        result,
                        config,
                        lots,
                        sold,
                        guest_index,
                        guest.get("side_pick_u", 0.0),
                    )
                    _record_stockouts(
                        connection,
                        run_id,
                        day_number,
                        daypart,
                        guest_index,
                        config,
                        lots,
                        seen_stockouts,
                    )


def _apply_pulls(
    connection: sqlite3.Connection,
    run_id: str,
    day_number: int,
    pulls: Sequence[PullLine],
    config: dict[str, Any],
    lots: dict[str, list[dict[str, Any]]],
    lot_counter: list[int],
) -> None:
    """D47: move pulled quantity out of frozen lots (oldest first) into one
    thawing lot per pull, usable thaw_days later and last usable
    shelf_life_days - 1 after the pull."""
    ingredients = config["inventory"]["ingredients"]
    for index, line in enumerate(pulls, start=1):
        ingredient = ingredients[line.ingredient_id]
        if not needs_thaw_pull(ingredient):
            raise ValueError(f"{line.ingredient_id} does not require a thaw pull")
        frozen = sorted(
            (lot for lot in lots[line.ingredient_id] if lot["state"] == "frozen"),
            key=lambda lot: (lot["received_day"], lot["lot_id"]),
        )
        remaining = line.quantity
        pulled = 0.0
        cost = 0.0
        for lot in frozen:
            used = min(remaining, lot["quantity"])
            if used <= 0:
                continue
            lot["quantity"] -= used
            remaining -= used
            pulled += used
            cost += used * lot["unit_cost"]
            connection.execute(
                "UPDATE inventory_lots SET quantity = ? WHERE lot_id = ?",
                (lot["quantity"], lot["lot_id"]),
            )
            if remaining <= 1e-12:
                break
        lots[line.ingredient_id][:] = [
            lot for lot in lots[line.ingredient_id] if lot["quantity"] > 1e-12
        ]
        if pulled <= 1e-12:
            continue
        usable_from_day = day_number + ingredient["thaw_days"]
        last_usable_day = day_number + ingredient["shelf_life_days"] - 1
        lot = _add_lot(
            connection,
            run_id,
            line.ingredient_id,
            pulled,
            cost / pulled,
            day_number,
            config,
            lot_counter,
            lots,
            state="fresh" if ingredient["thaw_days"] == 0 else "thawing",
            last_usable_day=last_usable_day,
            usable_from_day=usable_from_day,
        )
        connection.execute(
            """
            INSERT INTO thaw_pulls (
                pull_id, run_id, day_number, ingredient_id, quantity,
                thawed_lot_id, usable_from_day, last_usable_day, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"{run_id}-pull-{day_number}-{index}",
                run_id,
                day_number,
                line.ingredient_id,
                pulled,
                lot["lot_id"],
                usable_from_day,
                last_usable_day,
                line.reason,
            ),
        )


def _finish_thawing(
    connection: sqlite3.Connection,
    day_number: int,
    lots: dict[str, list[dict[str, Any]]],
) -> None:
    """Thawing lots whose usable day has come become fresh (D47)."""
    for ingredient_lots in lots.values():
        for lot in ingredient_lots:
            if lot.get("state") == "thawing" and lot["usable_from_day"] <= day_number:
                lot["state"] = "fresh"
                connection.execute(
                    "UPDATE inventory_lots SET state = 'fresh' WHERE lot_id = ?",
                    (lot["lot_id"],),
                )


def _log_event_phase(
    connection: sqlite3.Connection,
    run_id: str,
    world: World,
    day_number: int,
    phase: str,
) -> None:
    """Log each injected event's start (before the day) and end (after it)."""
    for event in world.events:
        if (event.start_day if phase == "start" else event.end_day) == day_number:
            connection.execute(
                """
                INSERT INTO event_log (run_id, event_id, day_number, phase)
                VALUES (?, ?, ?, ?)
                """,
                (run_id, event.event_id, day_number, phase),
            )


def run_simulation(
    connection: sqlite3.Connection,
    world: World,
    config: dict[str, Any],
    run_id: str,
    policy: Policy,
    settlement_policy: Policy | None = None,
) -> dict[str, float | str]:
    """Run one policy against a pre-generated world and persist its M2 results."""
    if not run_id:
        raise ValueError("run_id must not be empty")
    _validate_inventory_config(config)
    day_count = len(world.daily)
    policy_days = int(config["world"].get("policy_days", day_count))
    if policy_days < 1 or policy_days > day_count:
        raise ValueError("world.policy_days must be between 1 and world.day_count - 1")
    if day_count == 395 and policy_days >= day_count:
        raise ValueError("world.policy_days must be less than world.day_count")

    policy_name = getattr(policy, "name", policy.__class__.__name__)
    benchmark_version = None
    if world.seed_set == "benchmark":
        # D66: only the frozen Benchmark30_v1 seeds run, and each run records
        # the benchmark version it belongs to.
        benchmark_key = "benchmark_v2" if config.get("menu_profile") == "moors_v2" else "benchmark_v1"
        frozen = config.get(benchmark_key)
        if not frozen or world.seed not in frozen["seeds"]:
            raise ValueError(
                f"Benchmark seed {world.seed} is not in the frozen Benchmark30_{benchmark_key[-2:]} set"
            )
        benchmark_version = frozen["version"]
    persist_world(
        connection, world, run_id, policy=policy_name, benchmark_version=benchmark_version
    )

    ingredients = config["inventory"]["ingredients"]
    menu_items = config["menu_items"]
    vendor_config = {vendor["vendor_id"]: vendor for vendor in config["vendors"]}
    vendor_rows = {
        (row["day_number"], row["vendor_id"]): row for row in world.vendor_daily
    }
    same_day_late_rows = {
        (row["day_number"], row["vendor_id"]): row
        for row in world.vendor_same_day_late
    }
    world_daily = {row["day_number"]: row for row in world.daily}
    guests_by_daypart: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for guest in world.guests:
        guests_by_daypart.setdefault(
            (guest["day_number"], guest["daypart"]), []
        ).append(guest)

    lots: dict[str, list[dict[str, Any]]] = {key: [] for key in ingredients}
    lot_counter = [0]
    delivery_counter = [0]
    refused_counter = [0]
    waste_counter = [0]
    substitution_counter = [0]
    decision_counter = [0]
    sales_history: list[dict[str, Any]] = []

    average_daily_use = _average_daily_use(config, world)
    staple_recovery = {
        (row["day_number"], row["daypart"], row["ingredient_id"]): row["recovers"]
        for row in world.staple_recovery
    }
    staple_plate_need = _staple_plate_need(config)
    for ingredient_id, (ready, frozen) in _opening_split(
        config, world, average_daily_use
    ).items():
        ingredient = ingredients[ingredient_id]
        if needs_thaw_pull(ingredient):
            # D47: ready stock was pulled thaw_days before day 1, so it is
            # usable from day 1 and keeps shelf_life_days from that pull.
            pulled_day = 1 - ingredient["thaw_days"]
            _add_lot(
                connection, run_id, ingredient_id, ready, ingredient["unit_cost"],
                1, config, lot_counter, lots, state="fresh",
                last_usable_day=pulled_day + ingredient["shelf_life_days"] - 1,
            )
            _add_lot(
                connection, run_id, ingredient_id, frozen, ingredient["unit_cost"],
                1, config, lot_counter, lots, state="frozen",
            )
            continue
        if ingredient.get("frozen", False):
            _add_lot(
                connection,
                run_id,
                ingredient_id,
                frozen,
                ingredient["unit_cost"],
                1,
                config,
                lot_counter,
                lots,
                state="frozen",
            )
            continue
        _add_lot(
            connection,
            run_id,
            ingredient_id,
            ready,
            ingredient["unit_cost"],
            1,
            config,
            lot_counter,
            lots,
        )

    connection.executemany(
        """
        INSERT INTO opening_inventory (
            run_id, lot_id, ingredient_id, quantity, unit_cost, last_usable_day
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                run_id,
                lot["lot_id"],
                lot["ingredient_id"],
                lot["quantity"],
                lot["unit_cost"],
                lot["last_usable_day"],
            )
            for ingredient_lots in lots.values()
            for lot in ingredient_lots
        ],
    )
    connection.commit()

    if settlement_policy is None:
        from simulator.baseline import BaselinePolicy

        settlement_policy = BaselinePolicy(config)
    storage_capacities = _storage_capacities(config, average_daily_use)

    for day_number in range(1, len(world.daily) + 1):
        daily_row = world_daily[day_number]
        todays_hotshots: list[tuple[str, str, float, float]] = []
        # Timeline step 1: apply active events (the world already holds their
        # demand and vendor-outcome effects; these are the run-time parameters).
        _log_event_phase(connection, run_id, world, day_number, "start")
        day_unit_costs = {
            ingredient_id: resolve(
                world.events,
                f"inventory.{ingredient_id}.unit_cost",
                ingredient["unit_cost"],
                day_number,
            )
            for ingredient_id, ingredient in ingredients.items()
        }
        day_capacities = _day_storage_capacities(
            world, storage_capacities, day_number
        )
        todays_disabled = disabled_items(world.events, day_number)
        _expire_lots(
            connection, run_id, day_number, lots, waste_counter
        )
        _finish_thawing(connection, day_number, lots)
        _receive_deliveries(
            connection,
            run_id,
            day_number,
            config,
            vendor_config,
            vendor_rows,
            world_daily,
            lots,
            lot_counter,
            delivery_counter,
            refused_counter,
            todays_hotshots,
            day_capacities,
            same_day_late_rows,
        )

        # Observations show base capacities and lead times: hidden events are
        # never visible, and announced ones appear only in the calendar.
        observation = _observe(
            run_id,
            day_number,
            daily_row,
            config,
            lots,
            sales_history,
            connection,
            storage_capacities,
            world.events,
        )
        observation_hash = _canonical_hash(observation)
        decision_policy = (
            settlement_policy if day_number > policy_days else policy
        )
        raw_decisions = decision_policy.decide(copy.deepcopy(observation))
        if not isinstance(raw_decisions, Sequence):
            raise TypeError("Policy.decide must return a sequence of OrderLine values")
        order_lines = _validate_orders(raw_decisions, config, day_unit_costs)
        pull_lines = _validate_pulls(raw_decisions, config, lots)
        decision_counter[0] += 1
        decision_id = f"{run_id}-decision-{decision_counter[0]}"
        serialized = [
            {
                "ingredient_id": line.ingredient_id,
                "quantity": line.quantity,
                "reason": line.reason,
            }
            for line in order_lines
        ]
        decision_reason = "; ".join(line.reason for line in order_lines)
        if not decision_reason:
            decision_reason = "policy placed no orders"
        connection.execute(
            """
            INSERT INTO decisions (
                decision_id, run_id, day_number, policy, decision_type,
                payload, reason, observation_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                run_id,
                day_number,
                getattr(decision_policy, "name", decision_policy.__class__.__name__),
                "purchase_orders",
                json.dumps(serialized, sort_keys=True, separators=(",", ":")),
                decision_reason,
                observation_hash,
            ),
        )
        order_id = f"{run_id}-day-{day_number}-orders"
        for line_index, line in enumerate(order_lines, start=1):
            ingredient = ingredients[line.ingredient_id]
            vendor_id = ingredient["vendor_id"]
            lead_time = resolve(
                world.events,
                f"vendor.{vendor_id}.lead_time_days",
                vendor_config[vendor_id]["lead_time_days"],
                day_number,
            )
            planned_day = _vendor_delivery_day(
                day_number + lead_time,
                vendor_id,
                vendor_config,
                vendor_rows,
                world_daily,
                config,
            )
            connection.execute(
                """
                INSERT INTO purchase_orders (
                    order_line_id, order_id, run_id, ingredient_id, vendor_id,
                    quantity, unit_cost, placed_day, planned_delivery_day,
                    actual_delivery_day, status, reason, observation_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'pending', ?, ?)
                """,
                (
                    f"{order_id}-line-{line_index}",
                    order_id,
                    run_id,
                    line.ingredient_id,
                    vendor_id,
                    line.quantity,
                    day_unit_costs[line.ingredient_id],
                    day_number,
                    planned_day,
                    line.reason,
                    observation_hash,
                ),
            )

        if pull_lines:
            decision_counter[0] += 1
            connection.execute(
                """
                INSERT INTO decisions (
                    decision_id, run_id, day_number, policy, decision_type,
                    payload, reason, observation_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{run_id}-decision-{decision_counter[0]}",
                    run_id,
                    day_number,
                    getattr(decision_policy, "name", decision_policy.__class__.__name__),
                    "thaw_pulls",
                    json.dumps(
                        [
                            {
                                "ingredient_id": line.ingredient_id,
                                "quantity": line.quantity,
                                "reason": line.reason,
                            }
                            for line in pull_lines
                        ],
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    "; ".join(line.reason for line in pull_lines),
                    observation_hash,
                ),
            )
            _apply_pulls(
                connection, run_id, day_number, pull_lines, config, lots, lot_counter
            )

        if same_day_late_rows:
            _receive_deliveries(
                connection,
                run_id,
                day_number,
                config,
                vendor_config,
                vendor_rows,
                world_daily,
                lots,
                lot_counter,
                delivery_counter,
                refused_counter,
                todays_hotshots,
                day_capacities,
                same_day_late_rows,
                delivery_time="late_morning",
            )

        sold = {
            (daypart, item_id): {
                "quantity": 0.0,
                "revenue": 0.0,
                "usage_cost": 0.0,
            }
            for daypart in config["world"]["dayparts"]
            for item_id in menu_items
        }
        if daily_row["is_open"]:
            _serve_daypart(
                connection,
                run_id,
                day_number,
                "lunch",
                guests_by_daypart.get((day_number, "lunch"), []),
                config,
                lots,
                sold,
                substitution_counter,
                todays_disabled,
                _make_staple_top_up(
                    connection,
                    run_id,
                    day_number,
                    "lunch",
                    config,
                    lots,
                    lot_counter,
                    staple_recovery,
                    average_daily_use,
                    staple_plate_need,
                    day_unit_costs,
                ),
            )
        # D46: afternoon vendors arrive after lunch, before dinner.
        _receive_deliveries(
            connection,
            run_id,
            day_number,
            config,
            vendor_config,
            vendor_rows,
            world_daily,
            lots,
            lot_counter,
            delivery_counter,
            refused_counter,
            todays_hotshots,
            day_capacities,
            same_day_late_rows,
            delivery_time="afternoon",
        )
        for order_line_id, ingredient_id, quantity, unit_cost in todays_hotshots:
            _receive_quantity_at_door(
                connection,
                run_id,
                order_line_id,
                ingredient_id,
                quantity,
                unit_cost,
                day_number,
                "hotshot",
                config,
                day_capacities,
                lots,
                lot_counter,
                delivery_counter,
                refused_counter,
            )
        if daily_row["is_open"]:
            _serve_daypart(
                connection,
                run_id,
                day_number,
                "dinner",
                guests_by_daypart.get((day_number, "dinner"), []),
                config,
                lots,
                sold,
                substitution_counter,
                todays_disabled,
                _make_staple_top_up(
                    connection,
                    run_id,
                    day_number,
                    "dinner",
                    config,
                    lots,
                    lot_counter,
                    staple_recovery,
                    average_daily_use,
                    staple_plate_need,
                    day_unit_costs,
                ),
            )

        for daypart in config["world"]["dayparts"]:
            for item_id in menu_items:
                values = sold[(daypart, item_id)]
                connection.execute(
                    """
                    INSERT INTO sales_daily (
                        run_id, day_number, daypart, item_id,
                        quantity, revenue, usage_cost
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        day_number,
                        daypart,
                        item_id,
                        int(values["quantity"]),
                        values["revenue"],
                        values["usage_cost"],
                    ),
                )
                sales_history.append(
                    {
                        "day_number": day_number,
                        "daypart": daypart,
                        "item_id": item_id,
                        "quantity": int(values["quantity"]),
                        "revenue": values["revenue"],
                    }
                )

        for ingredient_id in ingredients:
            quantity = _total_on_hand(lots, ingredient_id)
            inventory_cost = sum(
                lot["quantity"] * lot["unit_cost"]
                for lot in lots[ingredient_id]
            )
            connection.execute(
                """
                INSERT INTO inventory_daily (
                    run_id, day_number, ingredient_id, quantity, inventory_cost
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, day_number, ingredient_id, quantity, inventory_cost),
            )
        _log_event_phase(connection, run_id, world, day_number, "end")

    ending_inventory_cost = connection.execute(
        "SELECT COALESCE(SUM(inventory_cost), 0) FROM inventory_daily "
        "WHERE run_id = ? AND day_number = ?",
        (run_id, len(world.daily)),
    ).fetchone()[0]
    usage_cost = connection.execute(
        "SELECT COALESCE(SUM(usage_cost), 0) FROM sales_daily WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    waste_cost = connection.execute(
        "SELECT COALESCE(SUM(cost), 0) FROM waste_log WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    purchases_cost = connection.execute(
        "SELECT COALESCE(SUM(quantity * unit_cost), 0) FROM deliveries WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0] + connection.execute(
        # D59: staple top-ups bought during service.
        "SELECT COALESCE(SUM(quantity * unit_cost), 0) FROM staple_top_ups WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    starting_inventory_cost = sum(
        quantity * ingredients[ingredient_id]["unit_cost"]
        for ingredient_id, quantity in _starting_quantities(config, world).items()
    )
    revenue = connection.execute(
        "SELECT COALESCE(SUM(revenue), 0) FROM sales_daily WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    connection.commit()
    return {
        "run_id": run_id,
        "revenue": revenue,
        "starting_inventory_cost": starting_inventory_cost,
        "purchases_cost": purchases_cost,
        "ending_inventory_cost": ending_inventory_cost,
        "usage_cost": usage_cost,
        "waste_cost": waste_cost,
    }
