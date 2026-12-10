import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from scripts import run_benchmark_aa, run_h1
from simulator import create_schema, load_config
from simulator.baseline import BaselinePolicy
from simulator.inventory import run_simulation
from simulator.runner import BASELINE, PolicySpec, run_many, summarize
from simulator.world import generate_world


ROOT = Path(__file__).resolve().parents[1]


def test_v1_is_the_default_benchmark(monkeypatch):
    observed = []

    def stop_after_tag(tag):
        observed.append(tag)
        raise RuntimeError("stop before running")

    monkeypatch.setattr(run_benchmark_aa, "_frozen_code_matches", stop_after_tag)
    monkeypatch.setattr(sys, "argv", ["run_benchmark_aa.py"])
    with pytest.raises(RuntimeError, match="stop before running"):
        run_benchmark_aa.main()
    assert observed == ["benchmark-v1"]

    monkeypatch.setattr(sys, "argv", ["run_h1.py"])
    monkeypatch.setattr(Path, "exists", lambda self: False)
    with pytest.raises(SystemExit, match="Benchmark v1 A/A"):
        run_h1.main()


@pytest.mark.parametrize(
    ("script_module", "checker"),
    [
        (run_benchmark_aa, "_frozen_code_matches"),
        (run_h1, "_frozen_commit"),
    ],
)
def test_sm1_refuses_missing_freeze_tag_in_process(monkeypatch, script_module, checker):
    observed = []

    def stop_after_tag(tag):
        observed.append(tag)
        raise RuntimeError("stop before running")

    monkeypatch.setattr(script_module, checker, stop_after_tag)
    monkeypatch.setattr(
        sys, "argv", [f"{script_module.__name__.split('.')[-1]}.py", "--benchmark", "sm1"]
    )
    with pytest.raises(RuntimeError, match="stop before running"):
        script_module.main()
    assert observed == ["sm1-v1"]


@pytest.mark.parametrize("script", ["run_benchmark_aa.py", "run_h1.py"])
def test_v2_refuses_missing_freeze_tag(script):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), "--benchmark", "v2"],
        cwd=ROOT, text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "benchmark-v2" in result.stderr
    assert "does not exist" in result.stderr


@pytest.mark.parametrize("profile", [None, "moors_v2"])
def test_benchmark_check_uses_selected_profile(profile):
    config = load_config(menu_profile=profile)
    config["world"]["day_count"] = 3
    config["world"]["policy_days"] = 2
    config["benchmark_v1"] = {"version": "v1", "seeds": [1001]}
    config["benchmark_v2"] = {"version": "v2", "seeds": [1002]}
    wrong = 1002 if profile is None else 1001
    world = replace(generate_world(1001, config, events=()), seed=wrong, seed_set="benchmark")
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    with pytest.raises(ValueError, match="not in the frozen"):
        run_simulation(connection, world, config, "wrong", BaselinePolicy(config))
    connection.close()


@pytest.mark.parametrize(("profile", "version"), [(None, "v1"), ("moors_v2", "v2")])
def test_selected_benchmark_version_is_recorded_with_development_seed_fixture(profile, version):
    config = load_config(menu_profile=profile)
    config["world"]["day_count"] = 3
    config["world"]["policy_days"] = 2
    config[f"benchmark_{version}"] = {"version": version, "seeds": [1001]}
    world = replace(generate_world(1001, config, events=()), seed_set="benchmark")
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "selected", BaselinePolicy(config))
    assert connection.execute(
        "SELECT benchmark_version FROM simulation_runs WHERE run_id = 'selected'"
    ).fetchone() == (version,)
    connection.close()


def _benchmark_fixture():
    config = load_config(menu_profile="moors_v2")
    config["world"]["day_count"] = 3
    config["world"]["policy_days"] = 2
    config["seed_policy"]["benchmark"] = {"minimum": 1000, "maximum": 1999}
    config["benchmark_v1"] = {"version": "v1", "seeds": [1001]}
    config["benchmark_v2"] = {"version": "v2", "seeds": [1002]}
    config["benchmark_sm1"] = {"version": "sm1", "seeds": [1003]}
    return config


@pytest.mark.parametrize("world_mode", ["sm1a", "drift-off", "sm1c"])
def test_sm1_records_selected_benchmark_in_every_world_mode(world_mode):
    config = _benchmark_fixture()
    connection = sqlite3.connect(":memory:")
    run_many(
        connection,
        [1003],
        config,
        "sm1-selected",
        [BASELINE, PolicySpec("baseline_b")],
        seed_set="benchmark",
        events=(),
        world_mode=world_mode,
        selected_benchmark="sm1",
    )
    assert connection.execute(
        "SELECT DISTINCT benchmark_version FROM simulation_runs"
    ).fetchall() == [("sm1",)]
    connection.close()


@pytest.mark.parametrize("world_mode", ["sm1a", "drift-off", "sm1c"])
def test_sm1_refuses_seed_from_another_benchmark_fixture(world_mode):
    config = _benchmark_fixture()
    connection = sqlite3.connect(":memory:")
    with pytest.raises(ValueError, match="frozen Benchmark30_sm1"):
        run_many(
            connection,
            [1002],
            config,
            "sm1-other-benchmark",
            [BASELINE, PolicySpec("baseline_b")],
            seed_set="benchmark",
            events=(),
            world_mode=world_mode,
            selected_benchmark="sm1",
        )
    connection.close()


def test_sm1_refuses_seed_outside_selected_list_fixture():
    config = _benchmark_fixture()
    connection = sqlite3.connect(":memory:")
    with pytest.raises(ValueError, match="frozen Benchmark30_sm1"):
        run_many(
            connection,
            [1004],
            config,
            "sm1-unlisted",
            [BASELINE, PolicySpec("baseline_b")],
            seed_set="benchmark",
            events=(),
            world_mode="drift-off",
            selected_benchmark="sm1",
        )
    connection.close()


def test_primary_h1_summary_ignores_ablation():
    config = load_config(menu_profile="moors_v2")
    config["world"]["day_count"] = 8
    config["world"]["policy_days"] = 6
    primary = PolicySpec("lighthouse_v2", factory="simulator.lighthouse:LighthousePolicy")
    ablation = PolicySpec(
        "no_hedge", factory="simulator.lighthouse:LighthousePolicy",
        settings={"late_hedge": False},
    )
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    without = run_many(connection, [1001, 1002], config, "without", [BASELINE, primary], events=())
    with_ablation = run_many(
        connection, [1001, 1002], config, "with", [BASELINE, primary, ablation], events=()
    )
    assert summarize(connection, without, "test", "lighthouse_v2") == summarize(
        connection, with_ablation, "test", "lighthouse_v2"
    )
    connection.close()
