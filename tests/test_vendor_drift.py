import sqlite3

import pytest

from simulator import create_schema, generate_world, load_config, persist_world
from simulator.inventory import run_simulation
from simulator.policy import Policy
from simulator.runner import BASELINE, PolicySpec, run_many
from simulator.vendor_drift import (
    SM1A,
    SM1C,
    SM1_DEVELOPMENT_SEEDS,
    VendorDriftEngine,
    validate_sm1_seed,
)


def _moors_config(day_count: int = 12) -> dict:
    config = load_config(menu_profile="moors_v2")
    config["world"]["day_count"] = day_count
    config["world"]["policy_days"] = day_count
    config["world"]["demand"]["base_covers"] = 0
    return config


def _record(
    engine: VendorDriftEngine,
    day_number: int,
    vendor_id: str,
    *,
    same_day_late: bool = False,
    next_day_miss: bool = False,
    weather: str = "average",
) -> None:
    engine.begin_day(day_number)
    engine.record_outcomes(
        day_number,
        vendor_id,
        is_delivery_day=True,
        is_same_day_late=same_day_late,
        is_next_day_miss=next_day_miss,
        actual_weather=weather,
    )


@pytest.mark.parametrize("seed", SM1_DEVELOPMENT_SEEDS)
def test_sm1_drift_off_matches_v2_world_fingerprint(seed):
    config = _moors_config(day_count=8)
    v2 = generate_world(seed, config, events=())
    reference = generate_world(
        seed,
        config,
        events=(),
        world_mode="drift-off",
    )

    assert reference.world_id == v2.world_id
    assert reference.daily == v2.daily
    assert reference.vendor_daily == v2.vendor_daily
    assert reference.vendor_same_day_late == v2.vendor_same_day_late
    assert reference.guests == v2.guests
    assert reference.staple_recovery == v2.staple_recovery
    assert reference.vendor_drift == reference.lesson_records == ()


def test_sm1_selector_accepts_only_its_development_range():
    validate_sm1_seed(1001, "development")
    validate_sm1_seed(1030, "development")
    for seed in (1000, 1031):
        with pytest.raises(ValueError, match="SM-1 development seed"):
            validate_sm1_seed(seed, "development")
    with pytest.raises(ValueError, match="development-only"):
        validate_sm1_seed(1001, "benchmark")


@pytest.mark.parametrize("seed", SM1_DEVELOPMENT_SEEDS)
def test_same_day_late_transitions_reset_and_recurrence_are_deterministic(seed):
    engine = VendorDriftEngine(f"{seed}-sm1", ["VND-01"], SM1A)
    for day in (1, 2):
        _record(engine, day, "VND-01", same_day_late=True)
    assert engine.states["VND-01"]["stage"] == "yellow"

    for day in (10, 11):
        _record(engine, day, "VND-01", same_day_late=True)
    assert engine.states["VND-01"]["yellow_extra_lates"] == 2
    assert engine.same_day_rate("VND-01", "average") == pytest.approx(0.125)

    _record(engine, 12, "VND-01", same_day_late=True)
    assert engine.states["VND-01"]["stage"] == "orange"
    assert engine.states["VND-01"]["episode_until_day"] == 19
    assert engine.same_day_rate("VND-01", "average") == pytest.approx(0.20)
    assert len(engine.lesson_records) == 1

    engine.begin_day(19)
    assert engine.states["VND-01"]["stage"] == "orange"
    assert engine.same_day_rate("VND-01", "average") == pytest.approx(0.20)
    engine.begin_day(20)
    assert engine.states["VND-01"]["stage"] == "normal"
    assert engine.same_day_rate("VND-01", "average") == pytest.approx(0.05)
    for day in (20, 21, 22):
        _record(engine, day, "VND-01", same_day_late=True)
    assert engine.states["VND-01"]["stage"] == "red"
    assert engine.states["VND-01"]["episode_count"] == 2

    engine.begin_day(30)
    assert engine.states["VND-01"]["stage"] == "normal"
    assert engine.states["VND-01"]["drift_complete"] is True
    assert sum(
        record["event_type"] == "reset" for record in engine.records
    ) == 2
    assert any(
        record["event_type"] == "flag" and record["to_stage"] == "orange"
        for record in engine.records
    )
    assert any(
        record["event_type"] == "flag" and record["to_stage"] == "red"
        for record in engine.records
    )


def test_next_day_misses_flag_yellow_orange_and_red_without_rate_change():
    engine = VendorDriftEngine("misses", ["VND-01"], SM1A)
    assert engine.next_day_miss_rate == pytest.approx(0.01)
    _record(engine, 1, "VND-01", next_day_miss=True)
    assert engine.states["VND-01"]["miss_flag"] == "yellow"
    assert engine.states["VND-01"]["stage"] == "normal"
    assert engine.active_vendor_id is None
    _record(engine, 9, "VND-01", next_day_miss=True)
    assert engine.states["VND-01"]["miss_flag"] == "orange"
    assert engine.active_vendor_id is None
    assert len(engine.lesson_records) == 1

    engine.begin_day(17)
    _record(engine, 17, "VND-01", next_day_miss=True)
    _record(engine, 18, "VND-01", next_day_miss=True)
    assert engine.states["VND-01"]["miss_flag"] == "red"
    assert engine.states["VND-01"]["stage"] == "normal"
    assert engine.active_vendor_id is None
    assert engine.next_day_miss_rate == pytest.approx(0.01)


def test_only_one_vendor_can_drift_and_other_vendor_is_not_queued():
    engine = VendorDriftEngine("cap", ["VND-01", "VND-02"], SM1A)
    for day in (1, 2):
        _record(engine, day, "VND-01", same_day_late=True)
    assert engine.active_vendor_id == "VND-01"

    for day in (1, 2):
        _record(engine, day, "VND-02", same_day_late=True)
    assert engine.states["VND-02"]["stage"] == "normal"
    assert any(
        record["event_type"] == "blocked"
        and record["vendor_id"] == "VND-02"
        for record in engine.records
    )

    engine.begin_day(4)
    assert engine.active_vendor_id == "VND-01"
    assert sum(
        state["stage"] != "normal" for state in engine.states.values()
    ) == 1


def test_next_day_miss_flags_are_independent_of_same_day_concurrency():
    engine = VendorDriftEngine("independent-flags", ["VND-01", "VND-02"], SM1A)
    for day in (1, 2):
        _record(engine, day, "VND-01", same_day_late=True)
    assert engine.active_vendor_id == "VND-01"

    _record(engine, 3, "VND-02", next_day_miss=True)
    assert engine.active_vendor_id == "VND-01"
    assert engine.states["VND-02"]["miss_flag"] == "yellow"
    assert engine.states["VND-02"]["stage"] == "normal"
    assert not any(
        record["event_type"] == "blocked"
        for record in engine.records
        if record["trigger_type"] == "next_day_miss"
    )


@pytest.mark.parametrize("seed", SM1_DEVELOPMENT_SEEDS)
def test_sm1c_doubles_bad_weather_odds_and_forgives_the_counter(seed):
    standard = VendorDriftEngine(f"{seed}-sm1a", ["VND-01"], SM1A)
    storm = VendorDriftEngine(f"{seed}-sm1c", ["VND-01"], SM1C)
    assert standard.same_day_rate("VND-01", "bad") == pytest.approx(0.05)
    assert storm.same_day_rate("VND-01", "bad") == pytest.approx(0.10)

    for day in (1, 2):
        _record(
            storm,
            day,
            "VND-01",
            same_day_late=True,
            weather="bad",
        )
    assert storm.states["VND-01"]["stage"] == "normal"
    assert storm.states["VND-01"]["same_day_lates"] == []
    assert all(
        record["detail"] != '{"counted":false,"storm_forgiven":true}'
        or record["event_type"] == "trigger"
        for record in storm.records
    )


class ObservationCapture(Policy):
    def __init__(self):
        self.observations = []

    @property
    def name(self):
        return "observation_capture"

    def decide(self, observation):
        self.observations.append(observation)
        return ()


def test_drift_answer_key_is_persisted_but_never_reaches_policy_observation():
    config = _moors_config(day_count=3)
    world = generate_world(
        1001,
        config,
        events=(),
        world_mode=SM1A,
    )
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    policy = ObservationCapture()
    run_simulation(connection, world, config, "sm1-no-leak", policy)

    assert {
        table
        for (table,) in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    } >= {"world_vendor_drift", "world_lesson_records"}
    assert connection.execute(
        "SELECT COUNT(*) FROM world_vendor_drift"
    ).fetchone()[0] == len(world.vendor_drift)
    assert connection.execute(
        "SELECT COUNT(*) FROM world_lesson_records"
    ).fetchone()[0] == len(world.lesson_records)
    assert policy.observations
    for observation in policy.observations:
        serialized = repr(observation)
        assert "vendor_drift" not in serialized
        assert "lesson_records" not in serialized
        assert "yellow" not in serialized
        assert "orange" not in serialized
        assert "red" not in serialized
    connection.close()


def test_new_answer_key_tables_accept_drift_off_worlds_without_rows():
    world = generate_world(1001, _moors_config(day_count=3), events=())
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "drift-off-reference")
    assert connection.execute(
        "SELECT COUNT(*) FROM world_vendor_drift"
    ).fetchone() == (0,)
    assert connection.execute(
        "SELECT COUNT(*) FROM world_lesson_records"
    ).fetchone() == (0,)
    connection.close()


def test_runner_preserves_sm1_answer_key_in_aggregated_database():
    config = _moors_config(day_count=3)
    world = generate_world(
        1001,
        config,
        events=(),
        world_mode=SM1A,
    )
    connection = sqlite3.connect(":memory:")
    run_many(
        connection,
        [1001],
        config,
        "sm1-dev",
        [BASELINE, PolicySpec("baseline_b")],
        events=(),
        world_mode=SM1A,
    )
    assert connection.execute(
        "SELECT DISTINCT benchmark_version FROM simulation_runs"
    ).fetchall() == [(None,)]
    assert connection.execute(
        "SELECT COUNT(*) FROM world_vendor_drift"
    ).fetchone()[0] == len(world.vendor_drift)
    assert connection.execute(
        "SELECT COUNT(*) FROM world_lesson_records"
    ).fetchone()[0] == len(world.lesson_records)
    connection.close()


