#!/usr/bin/env python3
"""Exercise scripts/version_diff.py exit codes on a markdown pair (stdlib only)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "VERSION_DIFF_CONTRACT_ROOT",
        Path(__file__).resolve().parents[2],
    )
).resolve()
TOOL = ROOT / "scripts" / "version_diff.py"

OLD = "# A\nalpha one\n# B\nbeta one\n"
NEW = "# A\nalpha two\n# B\nbeta two\n"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True
    )


def expect(label: str, got: int, want: int) -> None:
    if got != want:
        raise SystemExit(f"version_diff contract: {label}: exit {got}, want {want}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        old, new = Path(tmp, "old.md"), Path(tmp, "new.md")
        old.write_text(OLD, encoding="utf-8")
        new.write_text(NEW, encoding="utf-8")
        old_sha = hashlib.sha256(OLD.encode("utf-8")).hexdigest()
        o, n = str(old), str(new)

        expect("identical pair", run(o, o).returncode, 0)
        expect("passing checks", run(o, n, "--must", "beta two", "--must-not", "beta one").returncode, 0)
        expect("must fails", run(o, n, "--must", "gamma").returncode, 1)
        expect("must-not fails", run(o, n, "--must-not", "alpha two").returncode, 1)
        expect("old-sha match", run(o, n, "--old-sha", old_sha[:12]).returncode, 0)
        mismatch = run(o, n, "--old-sha", "0" * 12)
        expect("old-sha mismatch", mismatch.returncode, 2)
        expect("declared covers all changes", run(o, n, "--declared", "# A", "--declared", "# B").returncode, 0)
        outside = run(o, n, "--declared", "# A")
        expect("change outside declared sections", outside.returncode, 3)
        if "beta" not in outside.stdout:
            raise SystemExit("version_diff contract: outside change not listed")
        expect("failed check outranks outside change", run(o, n, "--declared", "# A", "--must", "gamma").returncode, 1)
        expect("unreadable file", run(o, str(Path(tmp, "missing.md"))).returncode, 2)
    print("version_diff contract: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
