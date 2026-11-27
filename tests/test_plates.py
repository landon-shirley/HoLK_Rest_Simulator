"""Dish availability with garnish (D53) and borrowed-side (D60) rules,
staple top-ups (D59), add-on rows for guests who leave (D55) and the
baseline's long-life cover (D54)."""

import sqlite3
from datetime import date, timedelta

import pytest

from simulator import (
    BaselinePolicy,
    create_schema,
    evaluate_run,
    generate_world,
    load_config,
    run_simulation,
)
from simulator.inventory import (
    _consume_recipe,
    _item_available,
    _make_staple_top_up,
    _plate_plan,
    _staple_plate_need,
    _unavailable_result,
)
from tests.test_baseline import _observation


def _stock(config, **overrides):
    """Plenty of every ingredient, with overrides by ingredient."""
    lots = {}
    for ingredient_id in config["inventory"]["ingredients"]:
        quantity = overrides.get(ingredient_id, 1000.0)
        lots[ingredient_id] = (
            [
                {
                    "lot_id": f"{ingredient_id}-1",
                    "quantity": quantity,
                    "received_day": 1,
                    "unit_cost": 1.0,
                    "state": "fresh",
                }
            ]
            if quantity > 0
            else []
        )
    return lots


def test_full_stock_plate_uses_the_recipe_with_no_changes():
    config = load_config()
    uses, changes = _plate_plan("filet_mignon", config, _stock(config))
    assert uses == config["inventory"]["recipes"]["filet_mignon"]
    assert changes == []


def test_dish_sells_without_a_missing_garnish():
    config = load_config()
    lots = _stock(config, herbs=0.0)
    assert _item_available("filet_mignon", config, lots)
    uses, changes = _plate_plan("filet_mignon", config, lots)
    assert "herbs" not in uses
    assert changes == [("herbs", "garnish_short", pytest.approx(0.1), None)]


def test_partial_garnish_uses_what_is_on_hand():
    config = load_config()
    lots = _stock(config, lemons=0.2)
    uses, changes = _plate_plan("pan_seared_salmon", config, lots)
    assert uses["lemons"] == pytest.approx(0.2)
    assert changes == [("lemons", "garnish_short", pytest.approx(0.3), None)]


def test_missing_main_ingredient_86s_the_dish():
    config = load_config()
    assert not _item_available("filet_mignon", config, _stock(config, tenderloin=0.4))
    # Butter and mushrooms are neither garnish nor side: still required.
    assert not _item_available("braised_short_rib", config, _stock(config, mushrooms=0.0))


RISOTTO_SIDE = {"arborio": 0.1, "mushrooms": 0.1, "parmesan": 0.03, "butter": 0.03, "cream": 0.025}


def test_short_side_borrows_from_other_dishes_split_evenly():
    config = load_config()
    lots = _stock(config, potatoes=0.3)
    low, high = (_plate_plan("filet_mignon", config, lots, u) for u in (0.2, 0.7))
    # Two options on hand: a pick below 0.5 gets the first, above it the second.
    assert low[1] == [("potatoes", "side_substituted", pytest.approx(0.4), "risotto side")]
    assert high[1] == [("potatoes", "side_substituted", pytest.approx(0.4), "sauteed mushrooms")]
    assert "potatoes" not in low[0]
    assert low[0]["arborio"] == pytest.approx(0.1)
    # Filet's own butter plus each side's butter.
    assert low[0]["butter"] == pytest.approx(0.06 + 0.03)
    assert high[0]["mushrooms"] == pytest.approx(0.15)
    assert high[0]["butter"] == pytest.approx(0.06 + 0.02)


def test_only_sides_on_hand_are_offered():
    config = load_config()
    # No parmesan: the risotto side is out, so every guest gets mushrooms.
    lots = _stock(config, potatoes=0.0, parmesan=0.0)
    for u in (0.0, 0.3, 0.99):
        assert _plate_plan("filet_mignon", config, lots, u)[1][0][3] == "sauteed mushrooms"


def test_dish_is_86d_when_no_side_is_on_hand():
    config = load_config()
    assert not _item_available("filet_mignon", config, _stock(config, potatoes=0.0, mushrooms=0.05))


def test_borrowed_side_cannot_overdraw_a_shared_ingredient():
    config = load_config()
    # 0.07 lb butter covers the filet's 0.06 but not the extra for either side.
    lots = _stock(config, potatoes=0.0, butter=0.07)
    assert not _item_available("filet_mignon", config, lots)


def test_consuming_a_changed_plate_draws_the_planned_stock():
    config = load_config()
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    lots = _stock(config, potatoes=0.0, herbs=0.04)
    cost, changes = _consume_recipe(connection, "r", "filet_mignon", config, lots, 0.9)
    assert lots["herbs"] == []
    assert lots["mushrooms"][0]["quantity"] == pytest.approx(1000 - 0.15)
    assert lots["tenderloin"][0]["quantity"] == pytest.approx(1000 - 0.5)
    # Every lot here costs 1.0 per unit: tenderloin, butter, herbs, mushroom side.
    assert cost == pytest.approx(0.5 + 0.06 + 0.04 + 0.15 + 0.02)
    assert {change[1] for change in changes} == {"garnish_short", "side_substituted"}


def _top_up(config, lots, recovers):
    connection = _connection()
    top_up = _make_staple_top_up(
        connection, "r", 3, "dinner", config, lots, [0],
        {(3, "dinner", "butter"): recovers}, {"butter": 12.0}, _staple_plate_need(config),
    )
    return connection, top_up


def test_staple_that_runs_out_is_topped_up_when_the_draw_recovers():
    config = load_config()
    lots = _stock(config, butter=0.01)
    connection, top_up = _top_up(config, lots, 1)
    top_up()
    assert sum(lot["quantity"] for lot in lots["butter"]) == pytest.approx(12.01)
    assert connection.execute(
        "SELECT day_number, daypart, ingredient_id, quantity, unit_cost FROM staple_top_ups"
    ).fetchall() == [(3, "dinner", "butter", 12.0, 5.0)]
    # One top-up per staple per daypart.
    lots["butter"].clear()
    top_up()
    assert connection.execute("SELECT COUNT(*) FROM staple_top_ups").fetchone()[0] == 1


def test_staple_stays_out_when_the_draw_does_not_recover():
    config = load_config()
    lots = _stock(config, butter=0.0)
    connection, top_up = _top_up(config, lots, 0)
    top_up()
    assert lots["butter"] == []
    assert connection.execute("SELECT COUNT(*) FROM staple_top_ups").fetchone()[0] == 0


def test_staple_with_enough_for_a_plate_is_not_topped_up():
    config = load_config()
    lots = _stock(config, butter=0.06)  # the most any plate or side uses
    connection, top_up = _top_up(config, lots, 1)
    top_up()
    assert connection.execute("SELECT COUNT(*) FROM staple_top_ups").fetchone()[0] == 0


def test_staple_recovery_draws_are_pre_generated_at_the_configured_rate():
    config = load_config()
    world = generate_world(1001, config, events=())
    rows = world.staple_recovery
    staples = config["inventory"]["staple_ingredients"]
    assert staples == ["butter", "arborio", "sugar", "chocolate"]
    assert len(rows) == config["world"]["day_count"] * 2 * len(staples)
    share = sum(row["recovers"] for row in rows) / len(rows)
    assert share == pytest.approx(config["inventory"]["staple_recovery_rate"], abs=0.03)
    assert generate_world(1001, config, events=()).staple_recovery == rows
    assert all(0 <= guest["side_pick_u"] < 1 for guest in world.guests)


def test_adding_a_staple_leaves_other_staples_draws_unchanged():
    config = load_config()
    before = generate_world(1001, config, events=()).staple_recovery
    config["inventory"]["staple_ingredients"] = ["butter", "arborio", "sugar"]
    after = generate_world(1001, config, events=()).staple_recovery
    def key(rows):
        return {(r["day_number"], r["daypart"], r["ingredient_id"]): r["recovers"] for r in rows}
    shared = key(after)
    assert {k: v for k, v in key(before).items() if k in shared} == shared


def test_staple_top_ups_count_as_purchases():
    config = load_config()
    config["world"]["day_count"] = 6
    config["world"]["policy_days"] = 5
    world = generate_world(1001, config, events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "r", BaselinePolicy(config))
    before = evaluate_run(connection, "r", config)["purchases"]
    connection.execute(
        "INSERT INTO staple_top_ups VALUES ('r', 2, 'lunch', 'butter', 4.0, 5.0, 'x')"
    )
    assert evaluate_run(connection, "r", config)["purchases"] == pytest.approx(before + 20.0)


def _guest(decision_u=0.99):
    guest = {"guest_index": 7, "orders_starter": True, "orders_dessert": True,
             "starter_choice": "crispy_calamari", "dessert_choice": "creme_brulee"}
    for course in ("entree", "starter", "dessert"):
        guest[f"{course}_sub_decision_u"] = decision_u
        guest[f"{course}_sub_pick_u"] = 0.5
    return guest


def _connection():
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    connection.execute("PRAGMA foreign_keys = OFF")  # no run row in these unit tests
    return connection


def _substitution_rows(connection):
    return connection.execute(
        "SELECT course, original_item, outcome FROM substitutions ORDER BY substitution_id"
    ).fetchall()


def test_guest_who_leaves_after_a_lost_entree_also_loses_add_ons():
    config = load_config()
    connection = _connection()
    result, leaves = _unavailable_result(
        connection, "r", 1, "dinner", _guest(), "entree", "filet_mignon",
        config, _stock(config), [0],
    )
    assert (result, leaves) == (None, True)
    assert _substitution_rows(connection) == [
        ("entree", "filet_mignon", "lost_sale"),
        ("starter", "crispy_calamari", "left"),
        ("dessert", "creme_brulee", "left"),
    ]


def test_salmon_guest_whose_substitute_is_out_also_loses_add_ons():
    config = load_config()
    connection = _connection()
    # decision 0.5 picks the chicken substitute (0.40-0.71); chicken is out.
    _unavailable_result(
        connection, "r", 1, "dinner", _guest(0.5), "entree", "pan_seared_salmon",
        config, _stock(config, chicken=0.0), [0],
    )
    assert _substitution_rows(connection) == [
        ("entree", "pan_seared_salmon", "unavailable_substitute"),
        ("starter", "crispy_calamari", "left"),
        ("dessert", "creme_brulee", "left"),
    ]


def test_guest_who_stays_keeps_add_ons_unrecorded():
    config = load_config()
    connection = _connection()
    # A lost starter does not make the guest leave.
    _unavailable_result(
        connection, "r", 1, "dinner", _guest(), "starter", "crispy_calamari",
        config, _stock(config), [0],
    )
    assert _substitution_rows(connection) == [("starter", "crispy_calamari", "lost_sale")]


def _order_lines(settings=None):
    config = load_config()
    policy = BaselinePolicy(config, settings_overrides=settings)
    today_number = 29
    start_date = date.fromisoformat(config["world"]["start_date"])
    observation = _observation(today_number, start_date + timedelta(days=today_number - 1))
    return {line.ingredient_id: line for line in policy.decide(observation)}


def test_long_life_ingredients_cover_at_least_seven_days():
    lines = _order_lines()
    short = _order_lines({"long_life_cover_days": 0})
    # Potatoes (21-day life, daily produce) now cover a week, not two days.
    assert "over 7 days" in lines["potatoes"].reason
    assert lines["potatoes"].quantity > 2 * short["potatoes"].quantity
    assert "over 7 days" in lines["lemons"].reason  # 14 days: included
    # Cream (10 days) and tomatoes (4 days) keep the usual window.
    for ingredient_id in ("cream", "tomatoes"):
        assert lines[ingredient_id].quantity == pytest.approx(short[ingredient_id].quantity)


def test_long_life_cover_never_shortens_a_longer_window():
    # Arborio (shelf-stable, meat vendor) already covers past 7 days on some
    # order days; the rule only lengthens a window.
    lines = _order_lines({"long_life_cover_days": 1})
    default = _order_lines({"long_life_cover_days": 0})
    assert lines["arborio"].quantity == pytest.approx(default["arborio"].quantity)
