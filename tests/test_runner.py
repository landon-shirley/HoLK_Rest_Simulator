"""M6 runner tests: pairing, A/A, detectability, event impact, determinism.

Short 60-day worlds keep these fast; the 30-seed development run is
scripts/run_m6.py.
"""

import json
import sqlite3
from math import sqrt

import pytest
from scipy.stats import t

from simulator import BaselinePolicy, create_schema, generate_world, load_config, run_simulation
from simulator.runner import BASELINE, PolicySpec, aa_test, run_many, summarize

SEEDS = [1001, 1002, 1003]
SPECS = [
    BASELINE,
    PolicySpec("baseline_b"),
    PolicySpec("baseline_buffer_12", settings={"safety_buffer": 0.12}),
]


def _short_config():
    config = load_config()
    config["world"]["day_count"] = 60
    config["world"]["policy_days"] = 50
    return config


@pytest.fixture(scope="module")
def run():
    config = _short_config()
    connection = sqlite3.connect(":memory:")
    results = run_many(
        connection, SEEDS, config, "test", SPECS, event_impact=["baseline"]
    )
    yield config, connection, results
    connection.close()


@pytest.mark.slow
def test_aa_differences_are_exactly_zero_and_pass(run):
    _, connection, results = run
    summary = summarize(connection, results, "test", "baseline_b")
    assert summary["n"] == 3
    assert summary["all_differences_zero"] is True
    assert summary["mean_difference"] == 0.0
    assert summary["ci_lower"] == summary["ci_upper"] == 0.0
    assert aa_test(summary) is True
    assert summary["pass"] is False  # D6 can never pass on a zero difference


@pytest.mark.slow
def test_nearby_variant_gives_a_spread_and_detectable_effect(run):
    _, connection, results = run
    summary = summarize(connection, results, "test", "baseline_buffer_12")
    differences = [
        c["difference"]
        for r in results
        for c in r["comparisons"]
        if c["policy"] == "baseline_buffer_12"
    ]
    assert len(differences) == 3 and len(set(differences)) > 1
    mean = sum(differences) / 3
    sd = sqrt(sum((d - mean) ** 2 for d in differences) / 2)
    assert summary["sample_standard_deviation"] == pytest.approx(sd)
    expected_mde = (t.ppf(0.975, 2) + t.ppf(0.80, 2)) * sd / sqrt(3)
    assert summary["minimum_detectable_effect"] == pytest.approx(expected_mde)
    assert summary["can_detect_threshold"] == (expected_mde <= summary["threshold"])
    assert aa_test(summary) is False
    stored = json.loads(
        connection.execute(
            "SELECT summary FROM paired_summaries WHERE label = 'test' "
            "AND policy = 'baseline_buffer_12'"
        ).fetchone()[0]
    )
    assert stored["seeds"] == SEEDS


@pytest.mark.slow
def test_pairs_share_a_world_and_match_direct_runs(run):
    config, connection, results = run
    rows = connection.execute(
        "SELECT seed, world_id, baseline_run_id, policy_run_id, difference "
        "FROM seed_results ORDER BY seed, policy_run_id"
    ).fetchall()
    assert len(rows) == 6
    for seed, world_id, baseline_run, policy_run, _ in rows:
        worlds = {
            r[0]
            for r in connection.execute(
                "SELECT world_id FROM simulation_runs WHERE run_id IN (?, ?)",
                (baseline_run, policy_run),
            )
        }
        assert worlds == {world_id}
        assert world_id.startswith(f"{seed}-")
    # The stored baseline profit equals a direct, independent run.
    world = generate_world(1002, config)
    direct = sqlite3.connect(":memory:")
    create_schema(direct)
    run_simulation(direct, world, config, "direct", BaselinePolicy(config))
    from simulator import evaluate_run

    profit = evaluate_run(direct, "direct", config)["adjusted_profit"]
    direct.close()
    stored = next(
        c["baseline_profit"] for r in results if r["seed"] == 1002 for c in r["comparisons"]
    )
    assert stored == profit


@pytest.mark.slow
def test_results_database_keeps_scores_not_operational_detail(run):
    _, connection, _ = run
    counts = {
        table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in (
            "world_guests",
            "inventory_lots",
            "purchase_orders",
            "substitutions",
            "simulation_runs",
            "policy_metrics_daily",
            "run_metrics",
        )
    }
    assert counts["world_guests"] == counts["inventory_lots"] == 0
    assert counts["purchase_orders"] == counts["substitutions"] == 0
    # 3 seeds x (3 policies + 1 baseline no-event run).
    assert counts["simulation_runs"] == 12 == counts["run_metrics"]
    assert counts["policy_metrics_daily"] == 12 * 60


@pytest.mark.slow
def test_run_level_event_impact_matches_daily_metrics(run):
    _, connection, _ = run
    for seed in SEEDS:
        row = connection.execute(
            "SELECT with_events, without_events, difference FROM event_run_impact "
            "WHERE seed = ? AND policy = 'baseline' AND event_id = 'valentines_day_2027' "
            "AND metric = 'window_revenue'",
            (seed,),
        ).fetchone()
        revenue = dict(
            connection.execute(
                "SELECT run_id, revenue FROM policy_metrics_daily WHERE day_number = 45 "
                "AND run_id IN (?, ?)",
                (f"test-{seed}-baseline", f"test-{seed}-baseline-noevents"),
            ).fetchall()
        )
        assert row == (
            revenue[f"test-{seed}-baseline"],
            revenue[f"test-{seed}-baseline-noevents"],
            revenue[f"test-{seed}-baseline"] - revenue[f"test-{seed}-baseline-noevents"],
        )
        assert row[1] == 0.0 and row[0] > 0  # closed Sunday without the event
        total = connection.execute(
            "SELECT difference FROM event_run_impact WHERE seed = ? "
            "AND event_id = 'all_events' AND metric = 'adjusted_profit'",
            (seed,),
        ).fetchone()
        assert total is not None
    assert connection.execute(
        "SELECT COUNT(DISTINCT policy) FROM event_run_impact"
    ).fetchone()[0] == 1


@pytest.mark.slow
def test_results_do_not_depend_on_worker_count(run):
    config, _, results = run
    connection = sqlite3.connect(":memory:")
    parallel = run_many(
        connection, SEEDS, config, "test", SPECS, event_impact=["baseline"], workers=2
    )
    connection.close()

    def scores(rs):
        return [
            (r["seed"], [(c["policy"], c["baseline_profit"], c["difference"]) for c in r["comparisons"]],
             [(i["event_id"], i["metric"], i["difference"]) for i in r["event_impacts"]])
            for r in rs
        ]

    assert scores(parallel) == scores(results)


@pytest.mark.parametrize(
    "seeds, message",
    [([999, 1001], "outside the development range"),
     ([1001, 2000], "outside the development range"),
     ([1001, 1001], "unique")],
)
def test_seed_rules(seeds, message):
    connection = sqlite3.connect(":memory:")
    with pytest.raises(ValueError, match=message):
        run_many(connection, seeds, _short_config(), "x", SPECS)


def test_runner_rejects_bad_policy_lists():
    connection = sqlite3.connect(":memory:")
    config = _short_config()
    with pytest.raises(ValueError, match="at least one other"):
        run_many(connection, [1001], config, "x", [BASELINE])
    with pytest.raises(ValueError, match="unique"):
        run_many(connection, [1001], config, "x", [BASELINE, BASELINE])
    with pytest.raises(ValueError, match="unknown policies"):
        run_many(connection, [1001], config, "x", SPECS, event_impact=["lighthouse"])
