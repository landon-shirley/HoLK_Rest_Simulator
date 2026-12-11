import sqlite3
import sys
from types import SimpleNamespace

import pytest

from scripts import run_benchmark_aa, run_h1, run_sm1_descriptive
from simulator import create_schema, load_config
from simulator.inventory import run_simulation
from simulator.lighthouse import LighthousePolicy
from simulator.runner import BASELINE, PolicySpec, run_many
from simulator.world import generate_world


def test_official_mode_refuses_missing_tag(monkeypatch):
    def missing_tag():
        raise SystemExit("Benchmark tag sm1-v1 does not exist; refusing to run")

    monkeypatch.setattr(run_sm1_descriptive, "_frozen_commit", missing_tag)
    with pytest.raises(SystemExit, match="sm1-v1"):
        run_sm1_descriptive.run_official()


@pytest.mark.parametrize(("report_exists", "db_exists"), [(False, True), (True, False)])
def test_official_mode_requires_h1_artifacts(monkeypatch, tmp_path, report_exists, db_exists):
    monkeypatch.setattr(run_sm1_descriptive, "_frozen_commit", lambda: "commit")
    report = tmp_path / "benchmark_sm1_h1.md"
    database = tmp_path / "benchmark_sm1_h1.sqlite"
    if report_exists:
        report.write_text("# H-SM1\n", encoding="utf-8")
    if db_exists:
        sqlite3.connect(database).close()
    monkeypatch.setattr(run_sm1_descriptive, "H1_REPORT", report)
    monkeypatch.setattr(run_sm1_descriptive, "H1_DB", database)
    with pytest.raises(SystemExit, match="requires both"):
        run_sm1_descriptive.run_official()


def test_development_seed_parser_refuses_outside_sm1_range():
    assert run_sm1_descriptive.parse_development_seeds("1001,1003-1005") == [
        1001,
        1003,
        1004,
        1005,
    ]
    with pytest.raises(ValueError, match="1001-1030"):
        run_sm1_descriptive.parse_development_seeds("1031")


def test_paired_metric_arithmetic_for_world_differences():
    metrics = {
        "drift-off": {
            1001: {"baseline": {"adjusted_profit": 100.0}},
            1002: {"baseline": {"adjusted_profit": 200.0}},
        },
        "sm1a": {
            1001: {"baseline": {"adjusted_profit": 115.0}},
            1002: {"baseline": {"adjusted_profit": 235.0}},
        },
        "sm1c": {},
    }
    summary = run_sm1_descriptive.paired_metric_summary(
        metrics, "sm1a", "drift-off", "baseline", "adjusted_profit"
    )
    assert summary["n"] == 2
    assert summary["mean_difference"] == 25.0
    assert summary["ci_lower"] < 25.0 < summary["ci_upper"]


def test_answer_key_arithmetic_uses_plain_counts_and_stage_days():
    target = SimpleNamespace(
        vendor_daily=[
            {"day_number": 1, "vendor_id": "VND-01", "is_delivery_day": 1},
            {"day_number": 2, "vendor_id": "VND-01", "is_delivery_day": 1},
        ],
        vendor_same_day_late=[
            {"day_number": 1, "vendor_id": "VND-01", "is_same_day_late": 0},
            {"day_number": 2, "vendor_id": "VND-01", "is_same_day_late": 1},
        ],
        vendor_drift_daily=[
            {
                "day_number": 1,
                "vendor_id": "VND-01",
                "stage": "yellow",
                "is_active_vendor": 1,
            },
            {
                "day_number": 2,
                "vendor_id": "VND-01",
                "stage": "orange",
                "is_active_vendor": 1,
            },
        ],
        vendor_drift=[
            {
                "vendor_id": "VND-01",
                "event_type": "transition",
                "to_stage": "yellow",
            },
            {
                "vendor_id": "VND-01",
                "event_type": "transition",
                "to_stage": "orange",
            },
        ],
    )
    reference = SimpleNamespace(
        vendor_daily=target.vendor_daily,
        vendor_same_day_late=[
            {"day_number": 1, "vendor_id": "VND-01", "is_same_day_late": 0},
            {"day_number": 2, "vendor_id": "VND-01", "is_same_day_late": 0},
        ],
    )
    rows = run_sm1_descriptive.answer_key_summary(
        {"sm1a": {1001: target}, "drift-off": {1001: reference}},
        "sm1a",
        "drift-off",
    )
    assert rows == [
        {
            "seed": 1001,
            "vendor_id": "VND-01",
            "episodes": 1,
            "yellow_count": 1,
            "orange_count": 1,
            "red_count": 0,
            "days_normal": 0,
            "days_yellow": 1,
            "days_orange": 1,
            "days_red": 0,
            "extra_same_day_lates": 1,
            "yellow_not_escalated": 0,
            "yellow_slot_days": 0,
        }
    ]


def test_item_episode_arithmetic_supports_during_episode_and_lesson_measures():
    episodes = [
        {
            "seed": 1001,
            "vendor_id": "VND-01",
            "start_day": 3,
            "end_day": 4,
        }
    ]
    rows = [
        {
            "seed": 1001,
            "vendor_id": "VND-01",
            "day_number": 2,
            "arm": "baseline",
            "stockouts": 1,
            "lost_sales": 10,
            "waste": 2,
        },
        {
            "seed": 1001,
            "vendor_id": "VND-01",
            "day_number": 3,
            "arm": "baseline",
            "stockouts": 2,
            "lost_sales": 30,
            "waste": 4,
        },
    ]
    assert run_sm1_descriptive.item_episode_summary(rows, episodes) == {
        "baseline": {
            "inside": {"stockouts": 2.0, "lost_sales": 30.0, "waste": 4.0},
            "outside": {"stockouts": 1.0, "lost_sales": 10.0, "waste": 2.0},
        }
    }


def test_offline_estimator_uses_end_of_day_observations():
    config = load_config(menu_profile="moors_v2")
    vendor_id = config["vendors"][0]["vendor_id"]
    observations = {
        (vendor_id, 2): "same_day_late",
        (vendor_id, 4): None,
    }
    expected = LighthousePolicy(config)
    expected._d76_delivery_days = {(vendor_id, 2): "same_day_late"}
    assert run_sm1_descriptive.offline_estimate(
        config, observations, vendor_id, 3
    ) == pytest.approx(expected.d76_late_rate(vendor_id, "same_day_late"))
    expected._d76_delivery_days = dict(observations)
    assert run_sm1_descriptive.offline_estimate(
        config, observations, vendor_id, 4
    ) == pytest.approx(expected.d76_late_rate(vendor_id, "same_day_late"))


def test_offline_estimator_matches_policy_internal_estimate_on_dev_seed():
    config = load_config(menu_profile="moors_v2")
    config["world"]["day_count"] = 30
    config["world"]["policy_days"] = 29
    world = generate_world(1001, config, events=(), world_mode="sm1a")

    class RecordingLighthouse(LighthousePolicy):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.current_day = 0
            self.internal_reads = {}
            self.observation_snapshots = {}

        def d76_late_rate(self, vendor_id, late_type):
            value = super().d76_late_rate(vendor_id, late_type)
            if late_type == "same_day_late" and self.current_day:
                self.internal_reads[(self.current_day, vendor_id)] = value
                self.observation_snapshots[(self.current_day, vendor_id)] = dict(
                    self._d76_delivery_days
                )
            return value

        def decide(self, observation):
            self.current_day = observation["day_number"]
            return super().decide(observation)

    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    policy = RecordingLighthouse(config)
    run_simulation(connection, world, config, "offline-estimator", policy)
    assert policy.internal_reads
    orders = connection.execute(
        """
        SELECT vendor_id, planned_delivery_day
        FROM purchase_orders
        WHERE run_id = 'offline-estimator'
        """
    ).fetchall()
    ordered_by_vendor = {}
    for vendor_id, planned_day in orders:
        ordered_by_vendor.setdefault(vendor_id, set()).add(planned_day)
    for (day, vendor_id), internal in policy.internal_reads.items():
        reconstructed = run_sm1_descriptive.observed_late_types(
            world,
            vendor_id,
            day - 1,
            ordered_by_vendor.get(vendor_id, ()),
        )
        policy_snapshot = {
            key: value
            for key, value in policy.observation_snapshots[
                (day, vendor_id)
            ].items()
            if key[0] == vendor_id
        }
        assert reconstructed == policy_snapshot
        offline = run_sm1_descriptive.offline_estimate(
            config,
            reconstructed,
            vendor_id,
            day - 1,
        )
        assert offline == pytest.approx(internal)
    connection.close()


def test_sm1_h1_uses_specific_title():
    assert run_h1._report_title("sm1") == "# H-SM1 on the SM-1 benchmark (D86)"
    assert run_h1._report_title("v1") == "# H1 on Benchmark v1 (D4, D6)"
    assert run_h1._report_title("v2") == "# H1 on Benchmark v2 (D4, D6)"


def _short_run_config() -> dict:
    config = load_config(menu_profile="moors_v2")
    config["world"]["day_count"] = 30
    config["world"]["policy_days"] = 29
    return config


@pytest.mark.parametrize(
    ("seed_set", "selected_benchmark"),
    [("development", None), ("benchmark", "sm1")],
)
def test_worlds_support_development_and_official_arguments(
    seed_set, selected_benchmark
):
    config = _short_run_config()
    if selected_benchmark:
        config["seed_policy"]["benchmark"] = {"minimum": 1000, "maximum": 1999}
        config["benchmark_sm1"] = {"version": "sm1", "seeds": [1001]}

    worlds = run_sm1_descriptive._worlds(
        config,
        [1001],
        seed_set,
        selected_benchmark,
    )

    assert set(worlds) == {"sm1a", "drift-off", "sm1c"}
    assert all(set(mode_worlds) == {1001} for mode_worlds in worlds.values())


def test_operational_storage_is_opt_in_and_does_not_change_scoring_tables():
    config = _short_run_config()
    policies = [
        BASELINE,
        PolicySpec(
            "lighthouse_v2",
            factory="simulator.lighthouse:LighthousePolicy",
        ),
    ]
    off = sqlite3.connect(":memory:")
    on = sqlite3.connect(":memory:")
    tables = (
        "item_stockouts",
        "substitutions",
        "waste_log",
        "purchase_orders",
    )
    run_many(
        off,
        [1001],
        config,
        "storage-off",
        policies,
        events=(),
        world_mode="sm1a",
    )
    for table in tables:
        assert off.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    run_many(
        on,
        [1001],
        config,
        "storage-on",
        policies,
        events=(),
        world_mode="sm1a",
        keep_item_rows=True,
    )
    for table in tables:
        assert on.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0
    queries = (
        (
            "SELECT seed, seed_set, policy, scenario, config_hash, "
            "benchmark_version FROM simulation_runs ORDER BY policy"
        ),
        "SELECT day_number, revenue, purchases, inventory_value, waste, "
        "stockouts, lost_sales, running_adjusted_profit "
        "FROM policy_metrics_daily JOIN simulation_runs USING (run_id) "
        "ORDER BY policy, day_number",
        "SELECT seed, policy_profit - baseline_profit, baseline_revenue "
        "FROM seed_results ORDER BY seed",
    )
    for query in queries:
        assert on.execute(query).fetchall() == off.execute(
            query
        ).fetchall()
    off.close()
    on.close()


@pytest.mark.parametrize("benchmark", ["v1", "v2", "sm1"])
def test_h1_passes_item_storage_only_for_sm1(monkeypatch, tmp_path, benchmark):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / f"benchmark_{benchmark}_aa.md").write_text(
        "- Result: **PASS**\n", encoding="utf-8"
    )
    captured = []

    def stop(*args, **kwargs):
        captured.append(kwargs.get("keep_item_rows"))
        raise RuntimeError("stop")

    monkeypatch.setattr(run_h1, "ROOT", tmp_path)
    monkeypatch.setattr(run_h1, "_frozen_commit", lambda tag: "commit")
    monkeypatch.setattr(run_h1, "run_many", stop)
    monkeypatch.setattr(
        sys, "argv", ["run_h1.py", "--benchmark", benchmark]
    )
    with pytest.raises(RuntimeError, match="stop"):
        run_h1.main()
    assert captured == [benchmark == "sm1"]


@pytest.mark.parametrize("benchmark", ["v1", "v2", "sm1"])
def test_aa_always_disables_item_storage(monkeypatch, tmp_path, benchmark):
    captured = []

    def stop(*args, **kwargs):
        captured.append(kwargs.get("keep_item_rows"))
        raise RuntimeError("stop")

    monkeypatch.setattr(
        run_benchmark_aa, "_frozen_code_matches", lambda tag: "commit"
    )
    monkeypatch.setattr(run_benchmark_aa, "run_many", stop)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_benchmark_aa.py",
            "--benchmark",
            benchmark,
            "--db",
            str(tmp_path / "aa.sqlite"),
            "--report",
            str(tmp_path / "aa.md"),
        ],
    )
    with pytest.raises(RuntimeError, match="stop"):
        run_benchmark_aa.main()
    assert captured == [False]


@pytest.mark.parametrize(
    ("seed_set", "selected_benchmark"),
    [("development", None), ("benchmark", "sm1")],
)
def test_descriptive_modes_enable_item_storage(
    monkeypatch, seed_set, selected_benchmark
):
    captured = []

    def stop(*args, **kwargs):
        captured.append(kwargs.get("keep_item_rows"))
        raise RuntimeError("stop")

    monkeypatch.setattr(run_sm1_descriptive, "run_many", stop)
    with pytest.raises(RuntimeError, match="stop"):
        run_sm1_descriptive._run_new_worlds(
            sqlite3.connect(":memory:"),
            load_config(menu_profile="moors_v2"),
            [1001],
            seed_set=seed_set,
            selected_benchmark=selected_benchmark,
            modes=["sm1a"],
        )
    assert captured == [True]


def test_short_descriptive_results_do_not_depend_on_worker_count():
    config = _short_run_config()
    connections = [sqlite3.connect(":memory:"), sqlite3.connect(":memory:")]
    try:
        serial = run_sm1_descriptive._run_new_worlds(
            connections[0],
            config,
            [1001],
            seed_set="development",
            selected_benchmark=None,
            workers=1,
        )
        parallel = run_sm1_descriptive._run_new_worlds(
            connections[1],
            config,
            [1001],
            seed_set="development",
            selected_benchmark=None,
            workers=4,
        )

        def without_timings(value):
            if isinstance(value, dict):
                return {
                    key: without_timings(item)
                    for key, item in value.items()
                    if key not in {"created_at", "elapsed_seconds"}
                }
            if isinstance(value, list):
                return [without_timings(item) for item in value]
            return value

        assert without_timings(parallel) == without_timings(serial)
    finally:
        for connection in connections:
            connection.close()


def test_development_descriptive_report_smoke_on_short_world(
    monkeypatch, tmp_path
):
    config = _short_run_config()
    config["world"]["day_count"] = 3
    config["world"]["policy_days"] = 2
    database = tmp_path / "sm1_descriptive_development.sqlite"
    report = tmp_path / "sm1_descriptive_development.md"
    monkeypatch.setattr(
        run_sm1_descriptive,
        "load_config",
        lambda *args, **kwargs: config,
    )
    monkeypatch.setattr(run_sm1_descriptive, "DEVELOPMENT_DB", database)
    monkeypatch.setattr(run_sm1_descriptive, "DEVELOPMENT_REPORT", report)

    report_path, text = run_sm1_descriptive.run_development([1001], workers=1)

    assert report_path == report
    assert report.read_text(encoding="utf-8") == text
    for heading in (
        "## 3a. Cost of drift per arm",
        "## 3b. Answer-key summary",
        "## 3c. During-episode results",
        "## 3d. Lighthouse v2 late-rate estimate speed",
        "## 3e. Storm variant",
        "## 3f. Lesson-record follow-up",
    ):
        assert heading in text
    assert "- None. No drift episodes were generated." in text
    assert "- None. No estimator checkpoints were generated." in text
    assert "- None. No lesson records were generated." in text


@pytest.mark.slow
def test_development_descriptive_report_covers_all_world_modes(monkeypatch, tmp_path):
    database = tmp_path / "sm1_descriptive_development.sqlite"
    report = tmp_path / "sm1_descriptive_development.md"
    monkeypatch.setattr(run_sm1_descriptive, "DEVELOPMENT_DB", database)
    monkeypatch.setattr(run_sm1_descriptive, "DEVELOPMENT_REPORT", report)
    report_path, text = run_sm1_descriptive.run_development([1001])
    assert report_path == report
    assert "## 3a. Cost of drift per arm" in text
    assert "| sm1a | mean |" in text
    assert "| drift-off | mean |" in text
    assert "| sm1c | mean |" in text
    with sqlite3.connect(database) as connection:
        versions = connection.execute(
            "SELECT DISTINCT benchmark_version FROM simulation_runs"
        ).fetchall()
    assert versions == [(None,)]
