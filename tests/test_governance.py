"""Ensure governance changes have been approved by Landon."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import approve_rules
from scripts.approve_rules import GOVERNANCE_FILES, HASHES_PATH, ROOT, file_hash


def check_governance(root: Path) -> None:
    approved = json.loads((root / HASHES_PATH).read_text(encoding="utf-8"))
    for name in GOVERNANCE_FILES:
        if file_hash(root / name) != approved[name]:
            raise AssertionError(
                f"{name} changed without recorded approval. Agents: revert your change "
                "and describe the rule conflict instead. Landon: if you approve this "
                "change, run python scripts/approve_rules.py and commit it yourself."
            )


def test_governance_files_match_approved_hashes():
    check_governance(ROOT)


def copy_governance_files(root: Path) -> None:
    (root / HASHES_PATH.parent).mkdir()
    shutil.copyfile(ROOT / HASHES_PATH, root / HASHES_PATH)
    for name in GOVERNANCE_FILES:
        shutil.copyfile(ROOT / name, root / name)


@pytest.mark.parametrize("name", GOVERNANCE_FILES)
def test_extra_line_fails_in_temporary_copy(tmp_path, name):
    copy_governance_files(tmp_path)
    with (tmp_path / name).open("ab") as file:
        file.write(b"\nAn extra line.\n")

    with pytest.raises(AssertionError) as error:
        check_governance(tmp_path)
    assert str(error.value) == (
        f"{name} changed without recorded approval. Agents: revert your change "
        "and describe the rule conflict instead. Landon: if you approve this "
        "change, run python scripts/approve_rules.py and commit it yourself."
    )


def test_crlf_line_endings_match(tmp_path):
    copy_governance_files(tmp_path)
    for name in GOVERNANCE_FILES:
        path = tmp_path / name
        content = path.read_bytes().replace(b"\r\n", b"\n")
        path.write_bytes(content.replace(b"\n", b"\r\n"))
        assert file_hash(path) == hashlib.sha256(content).hexdigest()
    check_governance(tmp_path)


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def approval_repo(tmp_path):
    copy_governance_files(tmp_path)
    (tmp_path / "scripts").mkdir()
    shutil.copyfile(
        ROOT / "scripts" / "approve_rules.py",
        tmp_path / "scripts" / "approve_rules.py",
    )
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Governance test")
    git(tmp_path, "config", "user.email", "governance-test@example.invalid")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "Record initial approved hashes")
    return tmp_path


@pytest.mark.parametrize("answer", ["n", "y"])
def test_approval_displays_changes_and_only_writes_on_yes(approval_repo, answer):
    root = approval_repo
    original_hashes = (root / HASHES_PATH).read_bytes()
    for name in GOVERNANCE_FILES:
        with (root / name).open("ab") as file:
            file.write("\nA proposed rule — review it.\n".encode("utf-8"))
    git(root, "add", "AGENTS.md", "Spec.md")
    git(root, "commit", "-m", "Propose rule changes")

    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "approve_rules.py")],
        cwd=root,
        input=answer + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )

    for name in GOVERNANCE_FILES:
        assert f":{name}" in result.stdout
        assert f"+++ {name}" in result.stdout
    assert result.stdout.count("+A proposed rule — review it.") == 2
    assert "Approve? (y/n)" in result.stdout
    if answer == "y":
        check_governance(root)
        assert (root / HASHES_PATH).read_bytes() != original_hashes
    else:
        assert (root / HASHES_PATH).read_bytes() == original_hashes


def test_approval_rejects_changes_during_review(approval_repo, monkeypatch):
    root = approval_repo
    original_hashes = (root / HASHES_PATH).read_bytes()
    monkeypatch.setattr(approve_rules, "ROOT", root)

    def change_file_while_prompted(_prompt):
        with (root / "AGENTS.md").open("ab") as file:
            file.write(b"\nChanged after review.\n")
        return "y"

    monkeypatch.setattr("builtins.input", change_file_while_prompted)
    with pytest.raises(RuntimeError, match="changed during review"):
        approve_rules.main()
    assert (root / HASHES_PATH).read_bytes() == original_hashes


def test_approval_requires_committed_hashes(tmp_path):
    copy_governance_files(tmp_path)
    (tmp_path / "scripts").mkdir()
    shutil.copyfile(
        ROOT / "scripts" / "approve_rules.py",
        tmp_path / "scripts" / "approve_rules.py",
    )
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Governance test")
    git(tmp_path, "config", "user.email", "governance-test@example.invalid")
    git(tmp_path, "add", "AGENTS.md", "Spec.md")
    git(tmp_path, "commit", "-m", "Commit governance files without hashes")

    result = subprocess.run(
        [sys.executable, str(tmp_path / "scripts" / "approve_rules.py")],
        cwd=tmp_path,
        input="y\n",
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "commit the initial approved hashes" in result.stderr
    assert "Approve? (y/n)" not in result.stdout
