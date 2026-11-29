"""M5a event injection tests: registry validation, world effects, run effects."""

import copy
import hashlib
import json
import sqlite3

import pytest

from simulator import (
    BaselinePolicy,
    OrderLine,
    create_schema,
    generate_world,
    load_config,
    persist_world,
    run_simulation,
)
from simulator.events import (
    TARGET_REGISTRY,
    EventValidationError,
    events_from_dicts,
    load_events,
    resolve,
)
from simulator.inventory import (
    _average_daily_use,
    _day_storage_capacities,
    _storage_capacities,
    _vendor_delivery_day,
)

SEED = 1001
# Original main fingerprint from SQLite's text dump (kept as provenance only;
# dump float formatting varies between SQLite versions).
MAIN_WORLD_TABLES_SHA256 = (
    "1827a7ad4fd4206350bf940e462855a49957e26ce693c0780acdd22a8f1820f5"
)
MAIN_WORLD_TABLES_CANONICAL_SHA256 = (
    "9918f4d5e209ed0e188b558d247d7bc6ebebe7cb5b664be0896b2165b1f3583f"
)
MAIN_NO_EVENT_RUN_SHA256 = "552860e43e34447fad2b4e053b96d9ca1e74344a6cf6653a2a9266928caa1892"


def _event(event_id="e1", start=10, end=12, impacts=None, **extra):
    raw = {
        "event_id": event_id,
        "start_day": start,
        "end_day": end,
        "impacts": impacts
        if impacts is not None
        else [{"target": "demand.covers", "operation": "multiply", "value": 1.1}],
    }
    raw.update(extra)
    return raw


def _write_events(directory, *events):
    for raw in events:
        (directory / f"{raw['event_id']}.json").write_text(json.dumps(raw))
    return directory


def _world_tables_sha256(world):
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "fingerprint", code_version="x")
    digest = _stable_table_sha256(
        connection, ("world_daily", "world_vendor_daily", "world_guests"), world.world_id
    )
    connection.close()
    return digest


def _no_event_run_sha256():
    config = load_config()
    world = generate_world(SEED, config, events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(
        connection, world, config, "no-events-regression", BaselinePolicy(config)
    )
    connection.execute("UPDATE simulation_runs SET code_version = 'x'")
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    digest = _stable_table_sha256(connection, tables, world.world_id)
    connection.close()
    return digest


def _stable_table_sha256(connection, tables, world_id):
    """Hash typed table values, formatting every float to 17 significant digits."""
    digest = hashlib.sha256()
    for table in tables:
        info = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
        columns = [row[1] for row in info]
        primary_key = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]]
        ordering = primary_key or columns
        selected_columns = ", ".join(f'"{column}"' for column in columns)
        ordered_columns = ", ".join(f'"{column}"' for column in ordering)
        query = (
            f'SELECT {selected_columns} FROM "{table}" ORDER BY {ordered_columns}'
        )
        for row in connection.execute(query):
            values = []
            for value in row:
                if isinstance(value, float):
                    values.append({"float": format(value, ".17g")})
                elif isinstance(value, str) and world_id:
                    values.append(value.replace(world_id, "WORLD"))
                else:
                    values.append(value)
            digest.update(
                json.dumps(
                    [table, values],
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            )
            digest.update(b"\n")
    return digest.hexdigest()


def _without(rows, excluded):
    excluded = set(excluded) | {"world_id"}
    return [
        tuple((key, value) for key, value in row.items() if key not in excluded)
        for row in rows
    ]


# --- Load-time validation -------------------------------------------------


def test_unknown_vendor_target_fails_at_load_naming_event_and_target(tmp_path):
    config = load_config()
    _write_events(
        tmp_path,
        _event(
            "vendor_delay_001",
            120,
            135,
            [
                {
                    "target": "vendor.vendor_3.lead_time_days",
                    "operation": "add",
                    "value": 5,
                }
            ],
        ),
    )
    with pytest.raises(EventValidationError) as error:
        load_events(tmp_path, config)
    message = str(error.value)
    assert "vendor_delay_001" in message
    assert "vendor.vendor_3.lead_time_days" in message


@pytest.mark.parametrize(
    "raw, fragment",
    [
        (
            _event(
                "bad_op",
                impacts=[
                    {"target": "demand.covers", "operation": "divide", "value": 2}
                ],
            ),
            "operation 'divide' is not allowed",
        ),
        (_event("bad_days", start=20, end=10), "start_day <= end_day"),
        (_event("too_late", start=390, end=396), "end_day <= 395"),
        (
            _event(
                "string_value",
                impacts=[
                    {"target": "demand.covers", "operation": "multiply", "value": "1.2"}
                ],
            ),
            "must be a finite number",
        ),
    ],
    ids=["unknown_operation", "start_after_end", "end_past_day_count", "string_multiply"],
)
def test_invalid_events_fail_at_load(tmp_path, raw, fragment):
    _write_events(tmp_path, raw)
    with pytest.raises(EventValidationError) as error:
        load_events(tmp_path, load_config())
    message = str(error.value)
    assert raw["event_id"] in message
    assert fragment in message
    if fragment != "start_day <= end_day" and fragment != "end_day <= 395":
        assert "demand.covers" in message


@pytest.mark.parametrize(
    "impact, fragment",
    [
        ({"target": "demand.weather", "operation": "set", "value": 1}, "unknown target"),
        (
            {"target": "demand.covers.brunch", "operation": "set", "value": 1},
            "unknown daypart id 'brunch'",
        ),
        ({"target": "menu.lobster", "operation": "disable"}, "unknown menu_item id"),
        (
            {"target": "inventory.saffron.storage_capacity", "operation": "set", "value": 1},
            "unknown ingredient id",
        ),
        (
            {"target": "menu.pan_seared_salmon", "operation": "multiply", "value": 2},
            "not allowed",
        ),
        (
            {"target": "vendor.seafood.lead_time_days", "operation": "multiply", "value": 2},
            "not allowed",
        ),
        (
            {"target": "vendor.seafood.lead_time_days", "operation": "add", "value": 1.5},
            "integer number of days",
        ),
        (
            {"target": "vendor.seafood.lead_time_days", "operation": "add", "value": -1},
            "lead time falls to 0",
        ),
        (
            {"target": "vendor.seafood.late_delivery_rate", "operation": "set", "value": 1.5},
            "between 0 and 1",
        ),
        (
            {"target": "vendor.produce.short_shipment_rate", "operation": "multiply", "value": 6},
            "rate becomes",
        ),
        (
            {"target": "demand.covers", "operation": "multiply", "value": True},
            "must be a finite number",
        ),
        (
            {"target": "demand.covers", "operation": "multiply", "value": -1},
            "must not be negative",
        ),
        (
            {"target": "inventory.salmon.unit_cost", "operation": "set", "value": -1},
            "must not be negative",
        ),
        (
            {"target": "menu.pan_seared_salmon", "operation": "disable", "value": 0},
            "disable takes value true",
        ),
    ],
)
def test_registry_rejects_bad_targets_operations_and_values(impact, fragment):
    with pytest.raises(EventValidationError) as error:
        events_from_dicts([_event("bad", impacts=[impact])], load_config())
    assert "'bad'" in str(error.value)
    assert impact["target"] in str(error.value)
    assert fragment in str(error.value)


def test_event_structure_errors_fail_loudly():
    config = load_config()
    with pytest.raises(EventValidationError, match="duplicate event_id"):
        events_from_dicts([_event("same"), _event("same")], config)
    with pytest.raises(EventValidationError, match="unknown fields"):
        events_from_dicts([_event("typo", visiblity="announced")], config)
    with pytest.raises(EventValidationError, match="visibility"):
        events_from_dicts([_event("vis", visibility="secret")], config)
    with pytest.raises(EventValidationError, match="impacts must be a non-empty"):
        events_from_dicts([_event("empty", impacts=[])], config)
    with pytest.raises(EventValidationError, match="integers"):
        events_from_dicts([_event("float_day", start=1.0)], config)
    with pytest.raises(EventValidationError, match="unit cost becomes invalid"):
        events_from_dicts(
            [
                _event(
                    "price_overflow",
                    impacts=[
                        {
                            "target": "inventory.salmon.unit_cost",
                            "operation": "multiply",
                            "value": 1e308,
                        }
                    ],
                )
            ],
            config,
        )


def test_every_registry_target_accepts_its_allowed_operations():
    config = load_config()
    for vendor in config["vendors"]:
        vendor["same_day_late_rate"] = 0.05
        vendor["next_day_miss_rate"] = 0.01
    examples = {
        "demand.covers": "demand.covers",
        "demand.covers.<daypart>": "demand.covers.dinner",
        "vendor.<vendor_id>.lead_time_days": "vendor.seafood.lead_time_days",
        "vendor.<vendor_id>.late_delivery_rate": "vendor.produce.late_delivery_rate",
        "vendor.<vendor_id>.same_day_late_rate": "vendor.produce.same_day_late_rate",
        "vendor.<vendor_id>.next_day_miss_rate": "vendor.produce.next_day_miss_rate",
        "vendor.<vendor_id>.short_shipment_rate": "vendor.meat_dry_goods.short_shipment_rate",
        "menu.<item_id>": "menu.filet_mignon",
        "calendar.open.<daypart>": "calendar.open.lunch",
        "calendar.closed": "calendar.closed",
        "calendar.deliveries": "calendar.deliveries",
        "inventory.<ingredient_id>.storage_capacity": "inventory.arborio.storage_capacity",
        "inventory.<ingredient_id>.unit_cost": "inventory.salmon.unit_cost",
    }
    assert {spec.pattern for spec in TARGET_REGISTRY} == set(examples)
    values = {"add": 1, "multiply": 0.5, "set": 1, "disable": True}
    impacts = [
        {
            "target": examples[spec.pattern],
            "operation": op,
            "value": True if spec.value_type == "flag" else values[op],
        }
        for spec in TARGET_REGISTRY
        for op in spec.operations
    ]
    closed = [i for i in impacts if i["target"] == "calendar.closed"]
    impacts = [i for i in impacts if i["target"] != "calendar.closed"]
    events = events_from_dicts(
        [_event("all", impacts=impacts), _event("closed", impacts=closed)], config
    )
    assert len(events[0].impacts) == len(impacts) and len(events[1].impacts) == 1
    defaulted = events_from_dicts(
        [_event("menu", impacts=[{"target": "menu.creme_brulee", "operation": "disable"}])],
        config,
    )
    assert defaulted[0].visibility == "hidden"
    assert defaulted[0].impacts[0].value is True


# --- World generation -----------------------------------------------------


@pytest.mark.slow
def test_no_events_world_tables_match_main():
    config = load_config()
    world = generate_world(SEED, config, events=())
    assert world.events == ()
    assert world.world_id == f"{SEED}-{world.config_hash}"
    assert _world_tables_sha256(world) == MAIN_WORLD_TABLES_CANONICAL_SHA256
    assert _world_tables_sha256(generate_world(SEED, config, events=())) == (
        MAIN_WORLD_TABLES_CANONICAL_SHA256
    )


@pytest.mark.slow
def test_no_event_simulation_outputs_match_main():
    assert _no_event_run_sha256() == MAIN_NO_EVENT_RUN_SHA256


def test_demand_covers_multiply_changes_only_covers_inside_window():
    config = load_config()
    base = generate_world(SEED, config, events=())
    events = events_from_dicts(
        [
            _event(
                "covers_up",
                120,
                135,
                [{"target": "demand.covers", "operation": "multiply", "value": 1.2}],
            )
        ],
        config,
    )
    event_world = generate_world(SEED, config, events=events)
    assert event_world.world_id != base.world_id

    window = range(120, 136)
    for before, after in zip(base.daily, event_world.daily):
        day = before["day_number"]
        for column in ("actual_weather", "weather_forecast", "is_open"):
            assert before[column] == after[column]
        if day in window:
            for daypart in ("lunch", "dinner"):
                expected = before[f"expected_{daypart}_covers"] * 1.2
                assert after[f"expected_{daypart}_covers"] == expected
            if before["is_open"]:
                assert after["expected_dinner_covers"] > before["expected_dinner_covers"]
            assert "covers_up" in after["active_calendar_events"]
        else:
            assert _without([before], ()) == _without([after], ())

    # Vendor outcomes do not depend on covers: identical on every day.
    assert _without(base.vendor_daily, ()) == _without(event_world.vendor_daily, ())
    # Guest choices and substitution draws outside the window are identical.
    outside = lambda guests: [g for g in guests if g["day_number"] not in window]
    assert _without(outside(base.guests), ()) == _without(
        outside(event_world.guests), ()
    )
    # Inside the window more guests are drawn on open days.
    inside = lambda guests: [g for g in guests if g["day_number"] in window]
    assert len(inside(event_world.guests)) > len(inside(base.guests))


def test_demand_covers_set_and_daypart_targets():
    config = load_config()
    base = generate_world(SEED, config, events=())
    events = events_from_dicts(
        [
            _event(
                "set_total",
                120,
                120,
                [{"target": "demand.covers", "operation": "set", "value": 200}],
            ),
            _event(
                "dinner_only",
                121,
                121,
                [{"target": "demand.covers.dinner", "operation": "multiply", "value": 0.5}],
            ),
        ],
        config,
    )
    world = generate_world(SEED, config, events=events)
    day120 = world.daily[119]
    assert day120["expected_lunch_covers"] == pytest.approx(200 * 0.30)
    assert day120["expected_dinner_covers"] == pytest.approx(200 * 0.70)
    day121, base121 = world.daily[120], base.daily[120]
    assert day121["expected_lunch_covers"] == base121["expected_lunch_covers"]
    assert day121["true_lunch_covers"] == base121["true_lunch_covers"]
    assert day121["expected_dinner_covers"] == base121["expected_dinner_covers"] * 0.5


def test_events_never_open_a_closed_day():
    config = load_config()
    events = events_from_dicts(
        [
            _event(
                "sunday",
                3,
                3,  # 2027-01-03 is a Sunday
                [{"target": "demand.covers", "operation": "set", "value": 300}],
            )
        ],
        config,
    )
    day = generate_world(SEED, config, events=events).daily[2]
    assert day["day_of_week"] == "Sunday"
    assert day["is_open"] == 0
    assert day["expected_lunch_covers"] == 0.0
    assert day["true_dinner_covers"] == 0


def test_vendor_rate_events_change_outcomes_only_inside_window():
    config = load_config()
    base = generate_world(SEED, config, events=())
    events = events_from_dicts(
        [
            _event(
                "seafood_bad_week",
                50,
                56,
                [
                    {"target": "vendor.seafood.late_delivery_rate", "operation": "set", "value": 1.0},
                    {"target": "vendor.seafood.short_shipment_rate", "operation": "set", "value": 0.0},
                ],
            )
        ],
        config,
    )
    world = generate_world(SEED, config, events=events)
    for before, after in zip(base.vendor_daily, world.vendor_daily):
        in_window = after["vendor_id"] == "seafood" and 50 <= after["day_number"] <= 56
        if in_window:
            assert after["is_late"] == 1
            assert after["is_short"] == 0
            assert after["fill_fraction"] == before["fill_fraction"]
            assert after["hotshot_recovers"] == before["hotshot_recovers"]
        else:
            assert _without([before], ()) == _without([after], ())
    # Demand is untouched by vendor events (only the calendar entry differs).
    assert _without(base.daily, {"active_calendar_events"}) == _without(
        world.daily, {"active_calendar_events"}
    )
    assert base.guests == tuple(
        {**guest, "world_id": base.world_id} for guest in world.guests
    )


@pytest.mark.slow
def test_same_seed_and_same_events_give_identical_worlds(tmp_path):
    config = load_config()
    _write_events(
        tmp_path,
        _event("a", 120, 135),
        _event(
            "b",
            50,
            56,
            [{"target": "vendor.seafood.late_delivery_rate", "operation": "multiply", "value": 2}],
        ),
    )
    first = generate_world(SEED, config, events=load_events(tmp_path, config))
    second = generate_world(SEED, config, events=load_events(tmp_path, config))
    assert first == second
    assert _world_tables_sha256(first) == _world_tables_sha256(second)


def test_capacity_and_opening_stock_ignore_demand_events():
    config = load_config()
    base = generate_world(SEED, config, events=())
    events = events_from_dicts([_event("big", 120, 135)], config)
    world = generate_world(SEED, config, events=events)
    assert _average_daily_use(config, world) == _average_daily_use(config, base)


def test_storage_capacity_multiply_doubles_only_inside_window():
    config = load_config()
    events = events_from_dicts(
        [
            _event(
                "arborio_space",
                300,
                310,
                [
                    {
                        "target": "inventory.arborio.storage_capacity",
                        "operation": "multiply",
                        "value": 2,
                    }
                ],
            )
        ],
        config,
    )
    world = generate_world(SEED, config, events=events)
    base_caps = _storage_capacities(config, _average_daily_use(config, world))
    for day in range(1, 396):
        caps = _day_storage_capacities(world, base_caps, day)
        expected = base_caps["arborio"] * (2 if 300 <= day <= 310 else 1)
        assert caps["arborio"] == expected
        assert {k: v for k, v in caps.items() if k != "arborio"} == {
            k: v for k, v in base_caps.items() if k != "arborio"
        }


def test_unit_cost_event_changes_purchase_cost_only_for_orders_placed_in_window(
    tmp_path,
):
    config = _short_config()
    _write_events(
        tmp_path,
        _event(
            "salmon_price_shock",
            30,
            30,
            [
                {
                    "target": "inventory.salmon.unit_cost",
                    "operation": "multiply",
                    "value": 2,
                }
            ],
        ),
    )
    events = load_events(tmp_path, config)
    world = generate_world(SEED, config, events=events)

    class SalmonOrderingPolicy:
        name = "salmon_ordering"

        def decide(self, observation):
            if observation["day_number"] in (29, 30, 31):
                return [OrderLine("salmon", 1, "price shock test")]
            return []

    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    policy = SalmonOrderingPolicy()
    run_simulation(connection, world, config, "price-shock", policy, policy)

    rows = connection.execute(
        """
        SELECT placed_day, unit_cost
        FROM purchase_orders
        WHERE run_id = 'price-shock' AND placed_day BETWEEN 29 AND 31
        ORDER BY placed_day
        """
    ).fetchall()
    assert [row[0] for row in rows] == [29, 30, 31]
    base_cost = config["inventory"]["ingredients"]["salmon"]["unit_cost"]
    assert [row[1] for row in rows] == [base_cost, 2 * base_cost, base_cost]

    shocked_deliveries = connection.execute(
        """
        SELECT d.quantity, d.unit_cost
        FROM deliveries d
        JOIN purchase_orders p ON p.order_line_id = d.order_line_id
        WHERE p.run_id = 'price-shock' AND p.placed_day = 30
        """
    ).fetchall()
    assert shocked_deliveries
    assert all(unit_cost == 2 * base_cost for _, unit_cost in shocked_deliveries)
    assert sum(
        quantity * unit_cost for quantity, unit_cost in shocked_deliveries
    ) == pytest.approx(
        sum(quantity for quantity, _ in shocked_deliveries) * 2 * base_cost
    )
    connection.close()


# --- Full-year run with inventory-side events -----------------------------


@pytest.fixture(scope="module")
def event_run():
    config = load_config()
    events = events_from_dicts(
        [
            _event(
                "seafood_slow",
                50,
                56,
                [{"target": "vendor.seafood.lead_time_days", "operation": "add", "value": 1}],
            ),
            _event(
                "no_salmon",
                200,
                202,
                [{"target": "menu.pan_seared_salmon", "operation": "disable"}],
            ),
            _event(
                "arborio_space",
                300,
                310,
                [
                    {
                        "target": "inventory.arborio.storage_capacity",
                        "operation": "multiply",
                        "value": 2,
                    }
                ],
            ),
        ],
        config,
    )
    world = generate_world(SEED, config, events=events)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "events-run", BaselinePolicy(config))
    yield config, world, connection
    connection.close()


def test_lead_time_add_moves_planned_delivery_only_for_orders_in_window(event_run):
    config, world, connection = event_run
    vendor_config = {v["vendor_id"]: v for v in config["vendors"]}
    vendor_rows = {(r["day_number"], r["vendor_id"]): r for r in world.vendor_daily}
    world_daily = {r["day_number"]: r for r in world.daily}

    def planned(day, lead):
        return _vendor_delivery_day(
            day + lead, "seafood", vendor_config, vendor_rows, world_daily, config
        )

    rows = connection.execute(
        "SELECT placed_day, planned_delivery_day FROM purchase_orders "
        "WHERE run_id = 'events-run' AND vendor_id = 'seafood'"
    ).fetchall()
    in_window = [row for row in rows if 50 <= row[0] <= 56]
    assert in_window and len(in_window) < len(rows)
    for placed_day, planned_day in rows:
        lead = 2 if 50 <= placed_day <= 56 else 1
        assert planned_day == planned(placed_day, lead)
    # Weekday orders in the window land exactly one seafood delivery day later.
    # (A Saturday order lands Monday either way: Sunday is not a delivery day.)
    for placed_day, planned_day in in_window:
        if world_daily[placed_day]["day_of_week"] != "Saturday":
            normal = planned(placed_day, 1)
            assert planned_day == planned(normal + 1, 0)
            assert planned_day > normal
    # Other vendors are not affected.
    for placed_day, planned_day in connection.execute(
        "SELECT placed_day, planned_delivery_day FROM purchase_orders "
        "WHERE run_id = 'events-run' AND vendor_id = 'produce' "
        "AND placed_day BETWEEN 50 AND 56"
    ):
        assert planned_day == _vendor_delivery_day(
            placed_day + 1, "produce", vendor_config, vendor_rows, world_daily, config
        )


def test_disabled_salmon_sells_nothing_and_guests_substitute(event_run):
    config, world, connection = event_run
    sold = dict(
        connection.execute(
            "SELECT day_number, SUM(quantity) FROM sales_daily "
            "WHERE run_id = 'events-run' AND item_id = 'pan_seared_salmon' "
            "GROUP BY day_number"
        ).fetchall()
    )
    for day in (200, 201, 202):
        assert sold[day] == 0
    assert sold[198] > 0 and sold[203] > 0  # day 199 is a closed Sunday

    choosers = {
        (g["day_number"], g["daypart"], g["guest_index"]): g
        for g in world.guests
        if 200 <= g["day_number"] <= 202 and g["entree_choice"] == "pan_seared_salmon"
    }
    assert len(choosers) > 100
    rows = connection.execute(
        "SELECT day_number, daypart, guest_index, result_item, outcome, decision_u "
        "FROM substitutions WHERE run_id = 'events-run' AND course = 'entree' "
        "AND original_item = 'pan_seared_salmon' AND day_number BETWEEN 200 AND 202"
    ).fetchall()
    assert {(r[0], r[1], r[2]) for r in rows} == set(choosers)
    outcomes = config["substitution"]["salmon_86_outcomes"]
    for _, _, _, result_item, outcome, decision_u in rows:
        rule = next(o for o in outcomes if decision_u < o["upper_bound"])
        expected_label = {"leave": "left", "no_entree": "no_entree"}.get(rule["action"])
        if expected_label:
            assert outcome == expected_label and result_item is None
        else:
            assert outcome in ("substituted", "unavailable_substitute")
            assert result_item in (rule["item_id"], None)
        assert result_item != "pan_seared_salmon"


def test_events_persisted_and_start_end_logged(event_run):
    _, world, connection = event_run
    rows = connection.execute(
        "SELECT event_id, start_day, end_day, visibility, impacts, intended_impact "
        "FROM events WHERE world_id = ? ORDER BY event_id",
        (world.world_id,),
    ).fetchall()
    assert [r[:4] for r in rows] == [
        ("arborio_space", 300, 310, "hidden"),
        ("no_salmon", 200, 202, "hidden"),
        ("seafood_slow", 50, 56, "hidden"),
    ]
    assert json.loads(rows[2][4]) == [
        {"operation": "add", "target": "vendor.seafood.lead_time_days", "value": 1}
    ]
    assert rows[2][5] == "days 50-56: vendor.seafood.lead_time_days add 1"
    assert rows[1][5] == "days 200-202: menu.pan_seared_salmon disabled"
    log = connection.execute(
        "SELECT event_id, phase, day_number FROM event_log "
        "WHERE run_id = 'events-run' ORDER BY day_number, phase DESC"
    ).fetchall()
    assert log == [
        ("seafood_slow", "start", 50),
        ("seafood_slow", "end", 56),
        ("no_salmon", "start", 200),
        ("no_salmon", "end", 202),
        ("arborio_space", "start", 300),
        ("arborio_space", "end", 310),
    ]


# --- Short runs: observations and run determinism ------------------------


class RecordingPolicy:
    name = "recording_baseline"

    def __init__(self, config):
        self.inner = BaselinePolicy(config)
        self.observations = []

    def decide(self, observation):
        self.observations.append(copy.deepcopy(observation))
        return self.inner.decide(observation)


def _short_config():
    config = load_config()
    config["world"]["day_count"] = 60
    config["world"]["policy_days"] = 50
    return config


SHORT_EVENTS = [
    _event(
        "secret_rush",
        30,
        32,
        [
            {"target": "demand.covers", "operation": "multiply", "value": 1.5},
            {"target": "vendor.produce.lead_time_days", "operation": "add", "value": 1},
            {"target": "inventory.salmon.storage_capacity", "operation": "set", "value": 1},
        ],
        description="Hidden rush",
    ),
    _event(
        "menu_change",
        40,
        41,
        [{"target": "menu.braised_short_rib", "operation": "disable"}],
        description="Short rib off the menu",
        visibility="announced",
    ),
]


def _short_run(config, events, policy=None):
    world = generate_world(SEED, config, events=events)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    if policy is None:
        run_simulation(connection, world, config, "short", BaselinePolicy(config))
    else:  # record settlement-day observations too
        run_simulation(connection, world, config, "short", policy, policy)
    connection.execute("UPDATE simulation_runs SET code_version = 'x'")
    dump = [line for line in connection.iterdump() if line.startswith("INSERT")]
    connection.close()
    return world, dump


@pytest.mark.slow
def test_hidden_event_never_observed_and_announced_only_within_horizon():
    config = _short_config()
    events = events_from_dicts(SHORT_EVENTS, config)
    policy = RecordingPolicy(config)
    world, _ = _short_run(config, events, policy)
    base_world = generate_world(SEED, config, events=())
    base_caps = _storage_capacities(config, _average_daily_use(config, base_world))
    assert len(policy.observations) == 60

    for observation in policy.observations:
        day = observation["day_number"]
        text = json.dumps(observation)
        assert "secret_rush" not in text and "Hidden rush" not in text
        assert observation["inventory"]["salmon"]["storage_capacity"] == base_caps["salmon"]
        produce = next(
            v for v in observation["vendor_status"] if v["vendor_id"] == "produce"
        )
        assert produce["lead_time_days"] == 1

        announced_days = [
            entry["day_number"]
            for entry in observation["calendar"]["horizon"]
            if any(e["event_id"] == "menu_change" for e in entry["known_events"])
        ]
        expected_days = [d for d in (40, 41) if day <= d <= day + 14]
        assert announced_days == expected_days
        today_ids = [e["event_id"] for e in observation["calendar"]["known_events"]]
        assert ("menu_change" in today_ids) == (day in (40, 41))

    first_seen = next(
        obs for obs in policy.observations if "menu_change" in json.dumps(obs)
    )
    assert first_seen["day_number"] == 26
    entry = next(
        e
        for day_entry in first_seen["calendar"]["horizon"]
        for e in day_entry["known_events"]
        if e["event_id"] == "menu_change"
    )
    assert entry == {
        "event_id": "menu_change",
        "type": "injected",
        "visibility": "announced",
        "description": "Short rib off the menu",
        "start_day": 40,
        "end_day": 41,
        "impacts": [{"operation": "disable", "target": "menu.braised_short_rib", "value": True}],
    }
    # Hidden events are still recorded in the hidden world table.
    assert "secret_rush" in world.daily[29]["active_calendar_events"]


def test_football_calendar_entries_unchanged_by_injected_events():
    """Football stays announced and keeps its existing entry (no visibility key)."""
    config = load_config()
    events = events_from_dicts(SHORT_EVENTS, config)
    from simulator.world import _active_events
    from datetime import date

    events_on_game_day, _ = _active_events(config, date(2027, 9, 4), 246, events)
    assert events_on_game_day == [
        {"event_id": "football_2027-09-04", "type": "football", "status": "away", "kickoff": "early"}
    ]


@pytest.mark.slow
def test_same_seed_and_same_events_give_identical_runs():
    config = _short_config()
    first_world, first = _short_run(config, events_from_dicts(SHORT_EVENTS, config))
    second_world, second = _short_run(config, events_from_dicts(SHORT_EVENTS, config))
    assert first_world == second_world
    assert first == second
    _, no_events = _short_run(config, ())
    assert no_events != first


def test_resolve_applies_overlapping_impacts_in_event_order():
    config = load_config()
    events = events_from_dicts(
        [
            _event(
                "first",
                10,
                20,
                [{"target": "vendor.seafood.lead_time_days", "operation": "add", "value": 2}],
            ),
            _event(
                "second",
                15,
                25,
                [{"target": "vendor.seafood.lead_time_days", "operation": "set", "value": 1}],
            ),
        ],
        config,
    )
    target = "vendor.seafood.lead_time_days"
    assert [resolve(events, target, 1, d) for d in (9, 10, 15, 20, 21, 26)] == [
        1, 3, 1, 1, 1, 1,
    ]


def test_repository_events_folder_holds_the_d30_holidays():
    events = load_events()
    assert [e.event_id for e in events] == [
        "valentines_day_2027",
        "new_years_eve_2027",
        "new_years_day_2028",
    ]
    assert {e.visibility for e in events} == {"announced"}


def test_scenario_column_marks_event_runs():
    config = load_config()
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    base = generate_world(SEED, config, events=())
    world = generate_world(SEED, config, events=events_from_dicts([_event("s")], config))
    persist_world(connection, base, "base-run", code_version="x")
    persist_world(connection, world, "event-run", code_version="x")
    scenarios = dict(connection.execute("SELECT run_id, scenario FROM simulation_runs"))
    suffix = world.world_id.rsplit("-events-", 1)[1]
    assert scenarios == {"base-run": "base", "event-run": f"events-{suffix}"}
    assert len(suffix) == 16


def test_missing_events_folder_fails_loudly(tmp_path):
    with pytest.raises(EventValidationError, match="does not exist"):
        load_events(tmp_path / "evnets", load_config())


@pytest.mark.slow
def test_evaluator_scores_and_compares_event_runs():
    from simulator import compare_runs, evaluate_run

    config = _short_config()
    world = generate_world(SEED, config, events=events_from_dicts(SHORT_EVENTS, config))
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    for run_id in ("ev-baseline", "ev-policy"):
        run_simulation(connection, world, config, run_id, BaselinePolicy(config))
    assert evaluate_run(connection, "ev-baseline", config)["revenue"] > 0
    comparison = compare_runs(connection, "ev-baseline", "ev-policy", config)
    assert comparison["world_id"] == world.world_id
    connection.close()
