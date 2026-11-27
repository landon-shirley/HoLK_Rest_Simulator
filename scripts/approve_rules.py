"""Review governance changes and record their hashes after Landon's approval."""

import difflib
import hashlib
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GOVERNANCE_FILES = ("AGENTS.md", "Spec.md")
HASHES_PATH = Path("governance") / "approved_hashes.json"


def normalized_bytes(content: bytes) -> bytes:
    return content.replace(b"\r\n", b"\n")


def file_hash(path: Path) -> str:
    return hashlib.sha256(normalized_bytes(path.read_bytes())).hexdigest()


def approved_revision(root: Path) -> str:
    result = subprocess.run(
        ["git", "log", "-1", "--format=%H", "--", HASHES_PATH.as_posix()],
        cwd=root,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    revision = result.stdout.strip()
    if not revision:
        raise RuntimeError(
            "No commit contains governance/approved_hashes.json; "
            "commit the initial approved hashes before approving changes."
        )
    return revision


def show_diffs(root: Path, revision: str, current_files: dict[str, bytes]) -> None:
    for name in GOVERNANCE_FILES:
        previous = subprocess.run(
            ["git", "show", f"{revision}:{name}"],
            cwd=root,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout
        current = current_files[name]
        diff = list(
            difflib.unified_diff(
                normalized_bytes(previous).decode("utf-8").splitlines(keepends=True),
                normalized_bytes(current).decode("utf-8").splitlines(keepends=True),
                fromfile=f"{revision}:{name}",
                tofile=name,
            )
        )
        if not diff:
            print(f"{name}: no changes")
        for line in diff:
            sys.stdout.write(line)
            if not line.endswith("\n"):
                sys.stdout.write("\n\\ No newline at end of file\n")


def main() -> None:
    revision = approved_revision(ROOT)
    current_files = {name: (ROOT / name).read_bytes() for name in GOVERNANCE_FILES}
    show_diffs(ROOT, revision, current_files)
    if input("Approve? (y/n) ").strip().lower() != "y":
        print("Not approved; hashes unchanged.")
        return
    for name in GOVERNANCE_FILES:
        if (ROOT / name).read_bytes() != current_files[name]:
            raise RuntimeError(f"{name} changed during review; approval not recorded.")
    hashes = {
        name: hashlib.sha256(normalized_bytes(current_files[name])).hexdigest()
        for name in GOVERNANCE_FILES
    }
    (ROOT / HASHES_PATH).write_text(
        json.dumps(hashes, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print("Approved hashes updated.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
