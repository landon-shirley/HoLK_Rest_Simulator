import copy
import hashlib
import json
import sqlite3
from collections import defaultdict
from dataclasses import replace

import pytest

from simulator import (
    BaselinePolicy,
    create_schema,
    generate_world,
    load_config,
    persist_world,
)
from simulator.inventory import (
    _add_lot,
    _average_daily_use,
    _serve_daypart,
)
from simulator.lighthouse import LighthousePolicy
from simulator.world import (
    _generate_guests,
    _validate_config,
    add_on_courses,
    add_on_mix,
)


V1_GUEST_FINGERPRINTS = {
    "lunch": "4ebe8d0729ede1f9b1c780f70c3dbb010d8e6e3f6d5b1dc065b6bfbd4aace9f7",
    "dinner": "d08a6e0ce1ee286b7ea216cb0712a3e1d20c66c8db9995b5b079f1cffcc8ed5f",
}


def _guest_fingerprint(guests):
    payload = json.dumps(
        guests, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _without_side_course(config):
    result = copy.deepcopy(config)
    result["sales_mix"].pop("side")
    for rates in result["sales_mix"]["add_on_rates"].values():
        rates.pop("side")
    result["substitution"]["groups"].pop("side")
    for item_id in [
        item_id
        for item_id, item in result["menu_items"].items()
        if item["course"] == "side"
    ]:
        result["menu_items"].pop(item_id)
        result["inventory"]["recipes"].pop(item_id)
    return result


def _run_connection(config, run_id):
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    world_id = f"{run_id}-world"
    connection.execute(
        "INSERT INTO simulation_worlds VALUES (?, ?, ?, ?)",
        (world_id, 1001, "development", "test-config"),
    )
    connection.execute(
        """
        INSERT INTO simulation_runs (
            run_id, world_id, seed, seed_set, policy, scenario, config_hash,
            code_version, benchmark_version
        ) VALUES (?, ?, 1001, 'development', 'test', 'base', 'test-config', 'test', NULL)
        """,
        (run_id, world_id),
    )
    return connection


def _stock_recipes(connection, run_id, config, lots, *item_ids):
    lot_counter = [0]
    required = defaultdict(float)
    for item_id in item_ids:
        for ingredient_id, amount in config["inventory"]["recipes"][item_id].items():
            required[ingredient_id] += amount
    for ingredient_id, amount in required.items():
        ingredient = config["inventory"]["ingredients"][ingredient_id]
        _add_lot(
            connection,
            run_id,
            ingredient_id,
            amount,
            ingredient["unit_cost"],
            1,
            config,
            lot_counter,
            lots,
            state="fresh",
            last_usable_day=400,
        )
    return lot_counter


def _service_guest(side_id, *, entree_id="DSH-09", side_decision=0.0):
    guest = {
        "world_id": "test-world",
        "day_number": 1,
        "daypart": "lunch",
        "guest_index": 0,
        "entree_choice": entree_id,
        "orders_starter": 0,
        "starter_choice": None,
        "orders_dessert": 0,
        "dessert_choice": None,
        "entree_sub_decision_u": 0.99,
        "entree_sub_pick_u": 0.0,
        "starter_sub_decision_u": 0.0,
        "starter_sub_pick_u": 0.0,
        "dessert_sub_decision_u": 0.0,
        "dessert_sub_pick_u": 0.0,
        "side_pick_u": 0.0,
        "orders_side": 1,
        "side_choice": side_id,
        "side_sub_decision_u": side_decision,
        "side_sub_pick_u": 0.0,
    }
    return guest


def _serve(config, guest, *, stocked_items, disabled=frozenset()):
    run_id = "side-service"
    connection = _run_connection(config, run_id)
    lots = {}
    lot_counter = _stock_recipes(
        connection, run_id, config, lots, *stocked_items
    )
    sold = defaultdict(
        lambda: {"quantity": 0, "revenue": 0.0, "usage_cost": 0.0}
    )
    _serve_daypart(
        connection,
        run_id,
        1,
        "lunch",
        [guest],
        config,
        lots,
        sold,
        [0],
        disabled=disabled,
    )
    return connection, lots, sold, lot_counter


def test_add_on_helpers_keep_v1_shape_and_support_daypart_mixes():
    v1 = load_config()
    moors = load_config(menu_profile="moors_v2")

    assert add_on_courses(v1) == ("starter", "dessert")
    assert add_on_courses(moors) == ("starter", "side", "dessert")
    assert add_on_mix(v1, "starter", "lunch") is v1["sales_mix"]["starter"]
    assert add_on_mix(moors, "starter", "lunch") == moors["sales_mix"]["starter"]["lunch"]
    assert add_on_mix(moors, "side", "dinner") == moors["sales_mix"]["side"]["dinner"]
    _validate_config(moors)


@pytest.mark.parametrize("daypart", ["lunch", "dinner"])
def test_moors_guests_sample_side_and_daypart_specific_add_ons(daypart):
    config = load_config(menu_profile="moors_v2")
    guests = _generate_guests(1001, "moors", 1, daypart, 5000, config)
    side_ids = {
        item_id
        for item_id, item in config["menu_items"].items()
        if item["course"] == "side"
    }

    side_rate = sum(guest["orders_side"] for guest in guests) / len(guests)
    assert side_rate == pytest.approx(
        config["sales_mix"]["add_on_rates"][daypart]["side"], abs=0.02
    )
    assert all(
        guest["side_choice"] in side_ids
        for guest in guests
        if guest["orders_side"]
    )
    for course in ("starter", "dessert"):
        expected_choices = set(config["sales_mix"][course][daypart])
        assert all(
            guest[f"{course}_choice"] in expected_choices
            for guest in guests
            if guest[f"orders_{course}"]
        )


def test_moors_guest_generation_is_deterministic_and_v1_guest_rows_are_unchanged():
    v1 = load_config()
    moors = load_config(menu_profile="moors_v2")

    for daypart, expected in V1_GUEST_FINGERPRINTS.items():
        guests = _generate_guests(1001, "1001-v1", 1, daypart, 50, v1)
        assert _guest_fingerprint(guests) == expected

    first = _generate_guests(1001, "moors", 1, "dinner", 500, moors)
    second = _generate_guests(1001, "moors", 1, "dinner", 500, moors)
    assert first == second
    assert "orders_side" not in _generate_guests(1001, "v1", 1, "dinner", 1, v1)[0]


def test_world_guest_sides_is_empty_for_v1_and_persists_only_ordered_sides():
    v1 = load_config()
    v1_world = generate_world(1001, v1, events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, v1_world, "v1-sides-schema")
    assert connection.execute("SELECT COUNT(*) FROM world_guest_sides").fetchone()[0] == 0
    connection.close()

    moors = load_config(menu_profile="moors_v2")
    side_guests = _generate_guests(1001, v1_world.world_id, 1, "lunch", 500, moors)
    synthetic_world = replace(v1_world, guests=tuple(side_guests))
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, synthetic_world, "moors-side-persist")
    side_rows = connection.execute(
        """
        SELECT guest_index, side_choice, side_sub_decision_u, side_sub_pick_u
        FROM world_guest_sides
        ORDER BY guest_index
        """
    ).fetchall()
    ordered = [guest for guest in side_guests if guest["orders_side"]]
    assert len(side_rows) == len(ordered)
    assert [row[1] for row in side_rows] == [guest["side_choice"] for guest in ordered]
    connection.close()


def test_side_course_sells_and_consumes_its_recipe():
    config = load_config(menu_profile="moors_v2")
    guest = _service_guest("DSH-25")
    connection, _, sold, _ = _serve(
        config, guest, stocked_items=("DSH-09", "DSH-25")
    )

    assert sold[("lunch", "DSH-25")]["quantity"] == 1
    assert sold[("lunch", "DSH-25")]["revenue"] == config["menu_items"]["DSH-25"]["price"]
    assert sold[("lunch", "DSH-25")]["usage_cost"] > 0
    assert connection.execute(
        "SELECT COUNT(*) FROM substitutions WHERE course = 'side'"
    ).fetchone()[0] == 0
    connection.close()


def test_unavailable_side_substitutes_within_group_or_is_lost_sale_without_leaving():
    config = load_config(menu_profile="moors_v2")
    guest = _service_guest("DSH-25")
    group = next(
        group for group in config["substitution"]["groups"]["side"]
        if "DSH-25" in group
    )
    alternate = next(item for item in group if item != "DSH-25")
    connection, _, sold, _ = _serve(
        config,
        guest,
        stocked_items=("DSH-09", alternate),
        disabled=frozenset({"DSH-25"}),
    )

    assert sold[("lunch", alternate)]["quantity"] == 1
    row = connection.execute(
        "SELECT original_item, result_item, outcome FROM substitutions WHERE course = 'side'"
    ).fetchone()
    assert row == ("DSH-25", alternate, "substituted")
    connection.close()

    lost_guest = _service_guest("DSH-25", side_decision=0.99)
    connection, _, sold, _ = _serve(
        config,
        lost_guest,
        stocked_items=("DSH-09",),
        disabled=frozenset({"DSH-25"}),
    )
    assert sold[("lunch", "DSH-09")]["quantity"] == 1
    assert connection.execute(
        "SELECT original_item, outcome FROM substitutions WHERE course = 'side'"
    ).fetchone() == ("DSH-25", "lost_sale")
    assert connection.execute(
        "SELECT outcome FROM substitutions WHERE course = 'entree'"
    ).fetchone() is None
    connection.close()


def test_guest_leaving_records_ordered_side_as_left():
    config = load_config(menu_profile="moors_v2")
    guest = _service_guest("DSH-25", entree_id="DSH-22")
    connection, _, sold, _ = _serve(config, guest, stocked_items=())

    assert sold[("lunch", "DSH-09")]["quantity"] == 0
    assert connection.execute(
        "SELECT course, original_item, outcome FROM substitutions ORDER BY course"
    ).fetchall() == [
        ("entree", "DSH-22", "lost_sale"),
        ("side", "DSH-25", "left"),
    ]
    connection.close()


def test_baseline_lighthouse_and_average_daily_use_include_side_demand():
    moors = load_config(menu_profile="moors_v2")
    without_side = _without_side_course(moors)
    day = {
        "date": "2027-01-01",
        "day_of_week": "Friday",
        "known_events": [],
    }
    baseline = BaselinePolicy(moors)
    baseline_without_side = BaselinePolicy(without_side)
    assert baseline._config_expected_usage("ING-21", day) > (
        baseline_without_side._config_expected_usage("ING-21", day)
    )
    lighthouse = LighthousePolicy(moors)
    covers = lighthouse._config_covers(1)["lunch"]
    side_id = "DSH-25"
    projection = lighthouse._item_projection(1, "lunch", side_id)
    assert projection == pytest.approx(
        covers
        * moors["sales_mix"]["add_on_rates"]["lunch"]["side"]
        * moors["sales_mix"]["side"]["lunch"][side_id]
    )

    v1 = load_config()
    world = generate_world(1001, v1, events=())
    with_side_use = _average_daily_use(moors, world)
    without_side_use = _average_daily_use(without_side, world)
    assert with_side_use["ING-21"] > without_side_use["ING-21"]
