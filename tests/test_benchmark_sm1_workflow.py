from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "benchmark-sm1.yml"
REFERENCE_WORKFLOW = ROOT / ".github" / "workflows" / "benchmark-v2.yml"
PHASES = ("dev", "aa", "h1", "descriptive")


def _load(path):
    with path.open(encoding="utf-8") as source:
        return yaml.safe_load(source)


def _trigger(workflow):
    return workflow.get("on", workflow.get(True))


def _steps(workflow):
    return workflow["jobs"]["benchmark"]["steps"]


def _step(workflow, name):
    return next(step for step in _steps(workflow) if step.get("name") == name)


def test_workflow_dispatch_has_all_phases_and_required_ids():
    trigger = _trigger(_load(WORKFLOW))
    assert set(trigger) == {"workflow_dispatch"}
    inputs = trigger["workflow_dispatch"]["inputs"]
    assert tuple(inputs["run"]["options"]) == PHASES
    assert inputs["aa_run_id"]["required"] is False
    assert inputs["h1_run_id"]["required"] is False

    workflow = _load(WORKFLOW)
    steps = _steps(workflow)
    commands = {
        phase: next(
            step
            for step in steps
            if step.get("if") == f"inputs.run == '{phase}'" and "run" in step
            and "python scripts/" in step["run"]
        )
        for phase in PHASES
    }
    assert "--workers 4" in commands["dev"]["run"]
    assert "--workers 4" in commands["aa"]["run"]
    assert "--workers 4" in commands["h1"]["run"]
    assert "--workers 4" in commands["descriptive"]["run"]
    assert "--benchmark sm1" in commands["aa"]["run"]
    assert "--benchmark sm1" in commands["h1"]["run"]
    assert "--benchmark sm1" in commands["descriptive"]["run"]

    aa_guard = _step(workflow, "Require A/A run ID for H1")
    h1_guard = _step(workflow, "Require H-SM1 run ID for descriptive")
    assert "^[0-9]+$" in aa_guard["run"]
    assert "^[0-9]+$" in h1_guard["run"]
    assert aa_guard["if"] == "inputs.run == 'h1'"
    assert h1_guard["if"] == "inputs.run == 'descriptive'"


def test_checkout_uses_freeze_only_for_official_phases():
    workflow = _load(WORKFLOW)
    development = _step(workflow, "Checkout development commit")
    official = _step(workflow, "Checkout frozen SM-1")
    assert development["if"] == "inputs.run == 'dev'"
    assert "ref" not in development["with"]
    assert development["with"]["fetch-depth"] == 0
    assert official["if"] == "inputs.run != 'dev'"
    assert official["with"]["ref"] == "sm1-v1"
    assert official["with"]["fetch-depth"] == 0


def test_runner_and_pinned_environment_match_benchmark_v2():
    workflow = _load(WORKFLOW)
    reference = _load(REFERENCE_WORKFLOW)
    job = workflow["jobs"]["benchmark"]
    reference_job = reference["jobs"]["benchmark"]
    assert job["runs-on"] == reference_job["runs-on"] == "ubuntu-26.04"
    assert job["timeout-minutes"] == reference_job["timeout-minutes"] == 350
    setup = next(
        step for step in _steps(workflow)
        if step.get("uses") == "actions/setup-python@v5"
    )
    reference_setup = next(
        step for step in _steps(reference)
        if step.get("uses") == "actions/setup-python@v5"
    )
    assert setup["with"]["python-version"] == reference_setup["with"][
        "python-version"
    ] == "3.13.18"
    assert workflow["permissions"] == reference["permissions"]


def test_artifacts_environment_and_disk_check_cover_every_phase():
    workflow = _load(WORKFLOW)
    steps = _steps(workflow)
    uploads = {
        phase: next(
            step
            for step in steps
            if step.get("name") == f"Upload {phase.replace('_', ' ')} outputs"
            and step.get("uses") == "actions/upload-artifact@v4"
        )
        for phase in ("development", "A/A", "H-SM1", "descriptive")
    }
    phases = {
        "development": "dev",
        "A/A": "aa",
        "H-SM1": "h1",
        "descriptive": "descriptive",
    }
    for label, phase in phases.items():
        upload = uploads[label]
        assert upload["if"] == (
            "${{ always() && inputs.run == '" + phase + "' }}"
        )
        assert upload["with"]["name"] == (
            "benchmark-sm1-" + phase + "-${{ github.run_id }}"
        )
        assert upload["with"]["if-no-files-found"] == "error"

    environment = _step(workflow, "Record environment")
    assert "nproc" in environment["run"]
    disk = steps[-1]
    assert disk["name"] == "Check disk usage"
    assert disk["if"] == "${{ always() }}"
    assert "df -h ." in disk["run"]
    assert "results" in disk["run"]
    assert "reports" in disk["run"]
