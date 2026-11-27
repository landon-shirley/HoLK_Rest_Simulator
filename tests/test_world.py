import ast
import copy
import json
import random
import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from simulator import create_schema, generate_world, load_config, persist_world


ROOT = Path(__file__).resolve().parents[1]


def _generate(config=None, seed=1001):
    return generate_world(seed, config if config is not None else load_config())


def _daily_without(world, excluded):
    excluded = set(excluded) | {"world_id"}
    return tuple(
        tuple((key, value) for key, value in row.items() if key not in excluded)
        for row in world.daily
    )


def _vendor_without(world, excluded):
    excluded = set(excluded) | {"world_id"}
    return tuple(
        tuple((key, value) for key, value in row.items() if key not in excluded)
        for row in world.vendor_daily
    )


def _guests_without(guests, excluded):
    excluded = set(excluded) | {"world_id"}
    return tuple(
        tuple((key, value) for key, value in row.items() if key not in excluded)
        for row in guests
    )


def test_same_seed_produces_identical_world_tables():
    first = _generate()
    second = _generate()
    assert first.daily == second.daily
    assert first.vendor_daily == second.vendor_daily
    assert first.guests == second.guests


@pytest.mark.parametrize("seed", [1001, 1500, 1999])
def test_seasonality_changes_only_covers_in_that_month(seed):
    baseline = load_config()
    modified = copy.deepcopy(baseline)
    modified["world"]["demand"]["seasonality"]["January"] = 0.90
    # Base calendar only: the D30 Valentine's opening reads January Saturdays
    # (covered in tests/test_holidays.py).
    before = generate_world(seed, baseline, events=())
    after = generate_world(seed, modified, events=())

    for before_row, after_row in zip(before.daily, after.daily):
        assert before_row["calendar_date"] == after_row["calendar_date"]
        if before_row["calendar_date"][5:7] == "01" and before_row["is_open"]:
            assert before_row["expected_lunch_covers"] != after_row["expected_lunch_covers"]
            assert before_row["expected_dinner_covers"] != after_row["expected_dinner_covers"]
        else:
            assert before_row["expected_lunch_covers"] == after_row["expected_lunch_covers"]
            assert before_row["expected_dinner_covers"] == after_row["expected_dinner_covers"]
            assert before_row["true_lunch_covers"] == after_row["true_lunch_covers"]
            assert before_row["true_dinner_covers"] == after_row["true_dinner_covers"]
            assert before_row["actual_weather"] == after_row["actual_weather"]
            assert before_row["weather_forecast"] == after_row["weather_forecast"]
    assert _vendor_without(before, set()) == _vendor_without(after, set())


@pytest.mark.parametrize("seed", [1001, 1500, 1999])
def test_football_factor_changes_covers_only_on_matching_game_days(seed):
    baseline = load_config()
    modified = copy.deepcopy(baseline)
    modified["world"]["calendar"]["football"]["factors"]["home"]["early"][
        "lunch"
    ] = 0.50
    before = generate_world(seed, baseline)
    after = generate_world(seed, modified)
    matching_dates = {
        game["date"]
        for game in baseline["world"]["calendar"]["football"]["schedule"]
        if game["status"] == "home" and game["kickoff"] == "early"
    }

    for before_row, after_row in zip(before.daily, after.daily):
        assert before_row["calendar_date"] == after_row["calendar_date"]
        if before_row["calendar_date"] in matching_dates:
            assert before_row["expected_lunch_covers"] != after_row["expected_lunch_covers"]
        else:
            assert before_row["expected_lunch_covers"] == after_row["expected_lunch_covers"]
            assert before_row["true_lunch_covers"] == after_row["true_lunch_covers"]
        assert before_row["expected_dinner_covers"] == after_row["expected_dinner_covers"]
        assert before_row["true_dinner_covers"] == after_row["true_dinner_covers"]
        assert before_row["actual_weather"] == after_row["actual_weather"]
        assert before_row["weather_forecast"] == after_row["weather_forecast"]
    assert _vendor_without(before, set()) == _vendor_without(after, set())


def test_different_seeds_produce_different_worlds():
    first = _generate(seed=1001)
    second = _generate(seed=1002)
    assert first.daily != second.daily
    assert first.vendor_daily != second.vendor_daily
    assert first.guests != second.guests


def test_guest_count_matches_true_covers_and_closed_days_have_no_guests():
    world = _generate()
    expected_counts = {}
    for row in world.daily:
        for daypart in ("lunch", "dinner"):
            expected_counts[(row["day_number"], daypart)] = row[
                f"true_{daypart}_covers"
            ]
    actual_counts = {}
    for guest in world.guests:
        key = (guest["day_number"], guest["daypart"])
        actual_counts[key] = actual_counts.get(key, 0) + 1
    assert actual_counts == {
        key: count for key, count in expected_counts.items() if count > 0
    }
    guest_days = {guest["day_number"] for guest in world.guests}
    assert all(
        row["day_number"] not in guest_days for row in world.daily if not row["is_open"]
    )
    guest_indices = {}
    for guest in world.guests:
        guest_indices.setdefault((guest["day_number"], guest["daypart"]), []).append(
            guest["guest_index"]
        )
    assert all(
        indices == list(range(len(indices))) for indices in guest_indices.values()
    )


def test_changing_starter_mix_changes_only_starter_choices():
    baseline = load_config()
    modified = copy.deepcopy(baseline)
    modified["sales_mix"]["starter"] = {
        "crispy_calamari": 0.50,
        "tuna_tartare": 0.25,
        "burrata_with_heirloom_tomatoes": 0.25,
    }
    before = generate_world(1001, baseline)
    after = generate_world(1001, modified)
    assert _guests_without(before.guests, {"starter_choice"}) == _guests_without(
        after.guests, {"starter_choice"}
    )
    assert any(
        old["starter_choice"] != new["starter_choice"]
        for old, new in zip(before.guests, after.guests)
    )


def test_changing_dinner_entree_mix_changes_only_dinner_entree_choices():
    baseline = load_config()
    modified = copy.deepcopy(baseline)
    modified["sales_mix"]["entree"]["dinner"] = {
        "pan_seared_salmon": 0.30,
        "roasted_half_chicken": 0.15,
        "wild_mushroom_risotto": 0.15,
        "braised_short_rib": 0.18,
        "filet_mignon": 0.22,
    }
    before = generate_world(1001, baseline)
    after = generate_world(1001, modified)
    before_lunch = [row for row in before.guests if row["daypart"] == "lunch"]
    after_lunch = [row for row in after.guests if row["daypart"] == "lunch"]
    assert [row["entree_choice"] for row in before_lunch] == [
        row["entree_choice"] for row in after_lunch
    ]
    assert _guests_without(before_lunch, {"entree_choice"}) == _guests_without(
        after_lunch, {"entree_choice"}
    )
    assert any(
        old["entree_choice"] != new["entree_choice"]
        for old, new in zip(
            (row for row in before.guests if row["daypart"] == "dinner"),
            (row for row in after.guests if row["daypart"] == "dinner"),
        )
    )
    assert _guests_without(before.guests, {"entree_choice"}) == _guests_without(
        after.guests, {"entree_choice"}
    )


def test_year_guest_mix_and_add_on_rates_match_config():
    config = load_config()
    world = generate_world(1500, config)
    for daypart in ("lunch", "dinner"):
        guests = [guest for guest in world.guests if guest["daypart"] == daypart]
        assert guests
        entree_counts = {}
        for guest in guests:
            entree_counts[guest["entree_choice"]] = (
                entree_counts.get(guest["entree_choice"], 0) + 1
            )
        for item_id, probability in config["sales_mix"]["entree"][daypart].items():
            assert entree_counts.get(item_id, 0) / len(guests) == pytest.approx(
                probability, abs=0.015
            )
        for course in ("starter", "dessert"):
            observed_rate = sum(guest[f"orders_{course}"] for guest in guests) / len(
                guests
            )
            expected_rate = config["sales_mix"]["add_on_rates"][daypart][course]
            assert observed_rate == pytest.approx(expected_rate, abs=0.015)


def test_all_guest_substitution_draws_are_in_unit_interval():
    world = _generate()
    draw_fields = (
        "entree_sub_decision_u",
        "entree_sub_pick_u",
        "starter_sub_decision_u",
        "starter_sub_pick_u",
        "dessert_sub_decision_u",
        "dessert_sub_pick_u",
    )
    assert world.guests
    assert all(
        0 <= guest[field] < 1 for guest in world.guests for field in draw_fields
    )


@pytest.mark.parametrize(
    ("parameter_change", "changed_daily", "changed_vendor"),
    [
        (
            lambda config: config["world"]["demand"].update(base_covers=310),
            {
                "expected_lunch_covers",
                "true_lunch_covers",
                "expected_dinner_covers",
                "true_dinner_covers",
            },
            set(),
        ),
        (
            lambda config: config["world"]["weather"]["states"]["good"].update(
                probability=0.50
            )
            or config["world"]["weather"]["states"]["average"].update(
                probability=0.35
            ),
            {
                "actual_weather",
                "weather_forecast",
                "expected_lunch_covers",
                "true_lunch_covers",
                "expected_dinner_covers",
                "true_dinner_covers",
            },
            set(),
        ),
        (
            lambda config: config["world"]["weather"][
                "forecast_accuracy_by_lead_days"
            ].update({1: 0.70}),
            {"weather_forecast"},
            set(),
        ),
        (
            lambda config: config["world"]["calendar"]["football"]["factors"]["home"][
                "early"
            ].update(lunch=0.50),
            {
                "expected_lunch_covers",
                "true_lunch_covers",
            },
            set(),
        ),
    ],
)
def test_subsystem_parameter_changes_do_not_shift_other_subsystems(
    parameter_change, changed_daily, changed_vendor
):
    baseline = load_config()
    modified = copy.deepcopy(baseline)
    parameter_change(modified)
    before = _generate(baseline)
    after = _generate(modified)
    assert _daily_without(before, changed_daily) == _daily_without(after, changed_daily)
    assert _vendor_without(before, changed_vendor) == _vendor_without(
        after, changed_vendor
    )


@pytest.mark.parametrize("vendor_index", range(3))
@pytest.mark.parametrize(
    ("parameter", "new_value", "outcome_column"),
    [
        ("short_shipment_rate", 0.40, "is_short"),
        ("short_fill_fraction", [0.72, 0.82], "fill_fraction"),
        ("late_delivery_rate", 0.30, "is_late"),
        ("hotshot_recovery_rate", 0.50, "hotshot_recovers"),
    ],
)
def test_vendor_outcome_streams_are_independent(
    vendor_index, parameter, new_value, outcome_column
):
    baseline = load_config()
    modified = copy.deepcopy(baseline)
    target_vendor = baseline["vendors"][vendor_index]["vendor_id"]
    modified["vendors"][vendor_index][parameter] = new_value
    before = _generate(baseline)
    after = _generate(modified)

    for before_row, after_row in zip(before.vendor_daily, after.vendor_daily):
        excluded = {"world_id"}
        if before_row["vendor_id"] == target_vendor:
            excluded.add(outcome_column)
        assert {
            key: value for key, value in before_row.items() if key not in excluded
        } == {
            key: value for key, value in after_row.items() if key not in excluded
        }


def test_all_days_and_vendor_outcomes_are_generated():
    world = _generate()
    assert len(world.daily) == 395
    assert len(world.vendor_daily) == 395 * 3
    assert {row["vendor_id"] for row in world.vendor_daily} == {
        "seafood",
        "produce",
        "meat_dry_goods",
    }


def test_football_events_apply_calibrated_factors_and_forecasts_have_horizons():
    config = load_config()
    world = _generate(config)
    rows_by_date = {row["calendar_date"]: row for row in world.daily}
    weather_states = config["world"]["weather"]["states"]
    demand = config["world"]["demand"]
    football = config["world"]["calendar"]["football"]

    assert len(football["schedule"]) == 12
    for game in football["schedule"]:
        row = rows_by_date[game["date"]]
        events = json.loads(row["active_calendar_events"])
        assert any(event["type"] == "football" for event in events)
        for daypart in ("lunch", "dinner"):
            expected = (
                demand["base_covers"]
                * demand["daypart_share"][daypart]
                * demand["day_of_week_factors"][row["day_of_week"]]
                * demand["seasonality"][
                    date.fromisoformat(game["date"]).strftime("%B")
                ]
                * weather_states[row["actual_weather"]]["demand_factor"]
                * football["factors"][game["status"]][game["kickoff"]][daypart]
            )
            assert row[f"expected_{daypart}_covers"] == pytest.approx(expected)

    accuracy_by_lead = config["world"]["weather"]["forecast_accuracy_by_lead_days"]
    accuracies = [accuracy_by_lead[lead] for lead in sorted(accuracy_by_lead)]
    assert accuracies == sorted(accuracies, reverse=True)
    for row in world.daily:
        assert set(json.loads(row["weather_forecast"])) == {
            str(lead) for lead in accuracy_by_lead
        }


def test_sundays_thanksgiving_and_christmas_are_closed_without_deliveries():
    # Base calendar only: D30 holiday openings are covered in test_holidays.py.
    world = generate_world(1001, load_config(), events=())
    vendor_rows_by_day = {}
    for row in world.vendor_daily:
        vendor_rows_by_day.setdefault(row["day_number"], []).append(row)

    for row in world.daily:
        is_holiday = row["calendar_date"] in {"2027-11-25", "2027-12-25"}
        if row["day_of_week"] == "Sunday" or is_holiday:
            assert row["is_open"] == 0
            assert row["expected_lunch_covers"] == 0
            assert row["true_lunch_covers"] == 0
            assert row["expected_dinner_covers"] == 0
            assert row["true_dinner_covers"] == 0
            assert all(
                vendor["is_delivery_day"] == 0
                for vendor in vendor_rows_by_day[row["day_number"]]
            )


def test_vendor_outcomes_are_pre_drawn_on_non_delivery_days():
    world = _generate()
    non_delivery = [
        row for row in world.vendor_daily if row["is_delivery_day"] == 0
    ]
    assert non_delivery
    assert all(
        row["is_short"] in (0, 1)
        and 0.70 <= row["fill_fraction"] <= 0.90
        and row["is_late"] in (0, 1)
        and row["hotshot_recovers"] in (0, 1)
        for row in non_delivery
    )


def test_sqlite_persists_runs_and_both_world_tables():
    world = _generate()
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, run_id="run-baseline-1001")

    assert connection.execute("SELECT COUNT(*) FROM simulation_runs").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM world_daily").fetchone()[0] == 395
    assert (
        connection.execute("SELECT COUNT(*) FROM world_vendor_daily").fetchone()[0]
        == 395 * 3
    )
    assert connection.execute("SELECT COUNT(*) FROM world_guests").fetchone()[0] == len(
        world.guests
    )
    run = connection.execute(
        "SELECT seed, config_hash, world_id, code_version "
        "FROM simulation_runs WHERE run_id = ?",
        ("run-baseline-1001",),
    ).fetchone()
    assert run[:3] == (world.seed, world.config_hash, world.world_id)
    assert run[3] == "unknown" or (
        len(run[3]) in {40, 64}
        and all(character in "0123456789abcdef" for character in run[3])
    )
    connection.close()


def test_policies_on_same_world_create_distinct_run_rows_without_overwriting():
    world = _generate()
    connection = sqlite3.connect(":memory:")
    create_schema(connection)

    persist_world(connection, world, run_id="run-baseline", policy="baseline")
    persist_world(connection, world, run_id="run-lighthouse", policy="lighthouse")

    assert connection.execute("SELECT COUNT(*) FROM simulation_runs").fetchone()[0] == 2
    assert connection.execute("SELECT COUNT(*) FROM simulation_worlds").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM world_daily").fetchone()[0] == 395
    runs = connection.execute(
        "SELECT run_id, world_id, policy FROM simulation_runs ORDER BY run_id"
    ).fetchall()
    assert runs == [
        ("run-baseline", world.world_id, "baseline"),
        ("run-lighthouse", world.world_id, "lighthouse"),
    ]
    with pytest.raises(sqlite3.IntegrityError):
        persist_world(connection, world, run_id="run-baseline", policy="changed")
    assert connection.execute(
        "SELECT policy FROM simulation_runs WHERE run_id = 'run-baseline'"
    ).fetchone()[0] == "baseline"
    connection.close()


def test_no_global_random_functions_are_called(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("A global random function was called")

    for function_name in (
        "random",
        "choice",
        "randint",
        "randrange",
        "uniform",
        "sample",
        "shuffle",
    ):
        monkeypatch.setattr(random, function_name, fail)
    for function_name in (
        "rand",
        "randint",
        "choice",
        "uniform",
        "poisson",
        "random",
        "normal",
        "binomial",
    ):
        monkeypatch.setattr(np.random, function_name, fail)

    _generate()


def test_source_does_not_call_built_in_hash_or_global_numpy_random_draws():
    source_files = list((ROOT / "simulator").glob("*.py"))
    allowed_numpy_random_constructors = {
        "numpy.random.SeedSequence",
        "numpy.random.default_rng",
        "np.random.SeedSequence",
        "np.random.default_rng",
    }
    forbidden_python_random_calls = {
        "random.betavariate",
        "random.choice",
        "random.expovariate",
        "random.gauss",
        "random.randint",
        "random.random",
        "random.randrange",
        "random.sample",
        "random.seed",
        "random.shuffle",
        "random.uniform",
    }
    violations = []
    for source_file in source_files:
        tree = ast.parse(source_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if isinstance(function, ast.Name) and function.id == "hash":
                violations.append(f"{source_file.name}: built-in hash()")
            call_name = _dotted_name(function)
            if call_name in forbidden_python_random_calls:
                violations.append(f"{source_file.name}: {call_name}()")
            if (
                call_name.startswith(("np.random.", "numpy.random."))
                and call_name not in allowed_numpy_random_constructors
            ):
                violations.append(f"{source_file.name}: {call_name}()")
    assert not violations


def _dotted_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted_name(node.value)}.{node.attr}"
    return ""


def test_seed_range_rejects_reserved_benchmark_seeds():
    with pytest.raises(ValueError, match="Development seed must be in"):
        _generate(seed=9000)


def test_generate_world_validates_each_seed_set():
    config = load_config()
    with pytest.raises(ValueError, match="Unknown seed set"):
        generate_world(1001, config, seed_set="unknown")
    with pytest.raises(ValueError, match="Benchmark seed must be in"):
        generate_world(1001, config, seed_set="benchmark")


def test_benchmark_v1_is_the_frozen_seeds_9001_to_9030():
    # D66: the set is fixed; no benchmark world is run here.
    frozen = load_config()["benchmark_v1"]
    assert frozen["version"] == "v1"
    assert frozen["seeds"] == list(range(9001, 9031))


def test_unlisted_benchmark_seed_cannot_be_run():
    from dataclasses import replace
    import sqlite3
    from simulator import BaselinePolicy, create_schema, run_simulation
    config = load_config()
    config["world"]["day_count"] = 3
    config["world"]["policy_days"] = 2
    world = replace(generate_world(1001, config), seed=9000, seed_set="benchmark")
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    with pytest.raises(ValueError, match="not in the frozen Benchmark30_v1 set"):
        run_simulation(connection, world, config, "r", BaselinePolicy(config))
