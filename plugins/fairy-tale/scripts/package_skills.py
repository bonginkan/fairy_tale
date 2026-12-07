#!/usr/bin/env python3
"""Build a deterministic Fairy Tale skills tarball for GitHub Releases."""

from __future__ import annotations

import argparse
import gzip
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import fairy_tale_residency_check
from skill_markdown_refs import DISTRIBUTED_SKILL_NAMES


ROOT = Path(__file__).resolve().parents[1]
SKILL_DIRS = [
    ROOT / "skills" / name
    for name in DISTRIBUTED_SKILL_NAMES
]
EXTRA_FILES = [
    ROOT / "LICENSE",
    ROOT / "NOTICE",
    ROOT / "README.md",
    ROOT / "README_ja.md",
    ROOT / "install.sh",
    ROOT / "fairy",
]
PACKAGE_REFERENCE_FILES = [
    ROOT / "adapters" / "workflow-scoreboard.adapter.json",
    ROOT / "docs" / "fairy-profile.md",
    ROOT / "docs" / "fairy-fusion-auto-trigger.md",
    ROOT / "docs" / "e3-execution.md",
    ROOT / "docs" / "helix-blocker-triage.md",
    ROOT / "docs" / "implementation-contract-closure.md",
    ROOT / "docs" / "loop-engineering-automation.md",
    ROOT / "docs" / "task-artifacts.md",
    ROOT / "docs" / "workflow-impact-scoreboard.md",
    ROOT / "docs" / "skill-budget" / "routing-eval-20260702.json",
    ROOT / "examples" / "workflow-scoreboard.json",
    ROOT / "examples" / "helix-blocker-triage.json",
    ROOT / "examples" / "helix-run-split.json",
    ROOT / "examples" / "implementation-contract-closure.json",
    ROOT / "examples" / "implementation-contract-closure.inventory.txt",
    ROOT / "examples" / "workflow-scoreboard" / "benchmark-baseline.json",
    ROOT / "examples" / "workflow-scoreboard" / "benchmark-fairy-tale.json",
    ROOT / "examples" / "workflow-scoreboard" / "normal-baseline.json",
    ROOT / "examples" / "workflow-scoreboard" / "normal-fairy-tale.json",
    ROOT / "fixtures" / "e3-execution" / "cases.jsonl",
    ROOT / ".fairy" / "contract-surface.json",
    ROOT / ".fairy" / "contract-closure-lineage.json",
    ROOT / "fixtures" / "implementation-contract-closure" / "surface" / "list.ts",
    ROOT / "fixtures" / "implementation-contract-closure" / "surface" / "remove.ts",
    ROOT / "fixtures" / "implementation-contract-closure" / "surface" / "upload.ts",
    ROOT / "schemas" / "fairy-profile.schema.json",
    ROOT / "schemas" / "fairy-fusion-auto-check-input.schema.json",
    ROOT / "schemas" / "fairy-fusion-trigger-decision.schema.json",
    ROOT / "schemas" / "e3-execution-ledger.schema.json",
    ROOT / "schemas" / "helix-blocker-triage.schema.json",
    ROOT / "schemas" / "helix-run-split.schema.json",
    ROOT / "schemas" / "implementation-contract-closure.schema.json",
    ROOT / "schemas" / "repo-profile-snapshot.schema.json",
    ROOT / "schemas" / "task-card.schema.json",
    ROOT / "schemas" / "validation-ledger.schema.json",
    ROOT / "schemas" / "workflow-impact-scoreboard.schema.json",
    ROOT / "scripts" / "task_artifacts.py",
    ROOT / "scripts" / "e3_execution.py",
    ROOT / "scripts" / "fairy_fusion_review.py",
    ROOT / "scripts" / "helix_blocker_triage.py",
    ROOT / "scripts" / "helix_split_check.py",
    ROOT / "scripts" / "version_diff.py",
    ROOT / "scripts" / "implementation_contract_closure.py",
    ROOT / "scripts" / "workflow_scoreboard.py",
]


def version() -> str:
    manifest = json.loads((ROOT / "plugins" / "fairy-tale" / ".codex-plugin" / "plugin.json").read_text())
    return str(manifest["version"])


def add_file(tar: tarfile.TarFile, source: Path, arcname: Path) -> None:
    info = tar.gettarinfo(str(source), str(arcname))
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = 0
    if source.is_file():
        with source.open("rb") as handle:
            tar.addfile(info, handle)
    else:
        tar.addfile(info)


def validate_residency() -> None:
    args = argparse.Namespace(check_installed=False, strict_installed=False, json=False, inject=False)
    checks = fairy_tale_residency_check.collect_checks(args)
    failures = [check for check in checks if check.failed]
    if failures:
        detail = "; ".join(f"{check.name}: {check.detail}" for check in failures[:5])
        raise SystemExit(f"residency check failed before packaging: {detail}")


#: Assets whose absence would ship a process card with no consumer — the
#: failure mode that made the card advisory in the first place.
REQUIRED_CONSUMER_ASSETS = (
    "fairy",
    "scripts/implementation_contract_closure.py",
    "schemas/implementation-contract-closure.schema.json",
    "examples/implementation-contract-closure.json",
    "examples/implementation-contract-closure.inventory.txt",
    "docs/implementation-contract-closure.md",
    "fixtures/implementation-contract-closure/surface/upload.ts",
    ".fairy/contract-surface.json",
    ".fairy/contract-closure-lineage.json",
    "scripts/helix_blocker_triage.py",
    "schemas/helix-blocker-triage.schema.json",
    "scripts/helix_split_check.py",
    "schemas/helix-run-split.schema.json",
    "examples/helix-run-split.json",
    "scripts/version_diff.py",
)

#: Commands the process cards tell a package consumer to run, executed from
#: the extracted tarball. Listing an asset proves it shipped; running the
#: command proves the card's instruction works where the reader is.
PACKAGED_CONSUMER_COMMANDS = (
    (
        "helix run split record",
        ("scripts/helix_split_check.py", "validate", "--record", "examples/helix-run-split.json"),
        "VERDICT ",
    ),
    (
        "review diff of two versions",
        (
            "scripts/version_diff.py",
            "skills/fairy-tale/references/cards/helix-speedrun-rta-harness.md",
            "skills/fairy-tale/references/cards/helix-speedrun-rta-harness.md",
            "--must",
            "scripts/version_diff.py",
        ),
        "全部通った",
    ),
)


def smoke_packaged_consumers(output: Path, root_name: Path) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        with tarfile.open(output, "r:gz") as tar:
            try:
                tar.extractall(scratch, filter="data")
            except TypeError:  # Python < 3.12 has no extraction filter
                tar.extractall(scratch)
        package_root = Path(scratch) / root_name
        for label, argv, expected_stdout in PACKAGED_CONSUMER_COMMANDS:
            completed = subprocess.run(
                (sys.executable, *argv),
                cwd=package_root,
                capture_output=True,
                text=True,
                check=False,
            )
            if completed.returncode != 0 or expected_stdout not in completed.stdout:
                raise SystemExit(
                    f"packaged consumer does not run from the tarball ({label}): "
                    f"rc={completed.returncode} stdout={completed.stdout.strip()[-200:]!r} "
                    f"stderr={completed.stderr.strip()[-200:]!r}"
                )


def validate_package(output: Path, root_name: Path) -> None:
    expected = {
        str(root_name / path.relative_to(ROOT))
        for path in PACKAGE_REFERENCE_FILES
        if path.exists()
    }
    with tarfile.open(output, "r:gz") as tar:
        names = set(tar.getnames())
        absent = [
            asset
            for asset in REQUIRED_CONSUMER_ASSETS
            if str(root_name / asset) not in names
        ]
        if absent:
            raise SystemExit(
                "package ships a process card without its consumer: " + ", ".join(absent)
            )
    missing = sorted(expected - names)
    if missing:
        raise SystemExit(
            "package missing required reference files: " + ", ".join(missing)
        )


def build(output: Path) -> Path:
    validate_residency()
    package_version = version()
    root_name = Path(f"fairy-tale-skills-{package_version}")
    output = output or (ROOT / "dist" / f"{root_name}.tar.gz")
    output.parent.mkdir(parents=True, exist_ok=True)

    with output.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                for source in sorted(EXTRA_FILES):
                    if source.exists():
                        add_file(tar, source, root_name / source.name)
                for source in sorted(PACKAGE_REFERENCE_FILES):
                    if source.exists():
                        add_file(tar, source, root_name / source.relative_to(ROOT))
                for skill_dir in sorted(SKILL_DIRS):
                    for path in sorted(skill_dir.rglob("*")):
                        if path.is_file():
                            add_file(tar, path, root_name / path.relative_to(ROOT))
    validate_package(output, root_name)
    smoke_packaged_consumers(output, root_name)
    return output


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = build(args.output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
