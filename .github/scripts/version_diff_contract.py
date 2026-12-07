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

        # Section-bound checks: the phrase counts only under the named heading.
        sec_old, sec_new = Path(tmp, "sec_old.md"), Path(tmp, "sec_new.md")
        sec_old.write_text("# §3 Hours\nopen nine to five\n# Appendix\nnotes\n", encoding="utf-8")
        sec_new.write_text("# §3 Hours\nopen nine to five\n# Appendix\nafter-hours transfer\n", encoding="utf-8")
        so, sn = str(sec_old), str(sec_new)
        expect("whole-text must sees the appendix", run(so, sn, "--must", "after-hours transfer").returncode, 0)
        expect("must-in fails when the phrase is only in the appendix",
               run(so, sn, "--must-in", "§3::after-hours transfer").returncode, 1)
        expect("must-in passes in the named section", run(so, sn, "--must-in", "§3::nine to five").returncode, 0)
        expect("must-in fails for a missing section", run(so, sn, "--must-in", "§9::nine").returncode, 1)
        expect("must-not-in fails when the phrase stays in the section",
               run(so, sn, "--must-not-in", "Appendix::after-hours").returncode, 1)
        expect("malformed must-in", run(so, sn, "--must-in", "no separator").returncode, 2)
        near = Path(tmp, "near.md")
        near.write_text("# §3 Hours\nopen nine to five\n# §30 Appendix\nafter-hours transfer\n", encoding="utf-8")
        expect("§3 does not select §30 (must-in)",
               run(so, str(near), "--must-in", "§3::after-hours transfer").returncode, 1)
        expect("§3 does not select §30 (must-not-in)",
               run(so, str(near), "--must-not-in", "§3::after-hours transfer").returncode, 0)
        ref = Path(tmp, "ref.md")
        ref.write_text("# §3 Hours\nopen nine to five\n# Appendix (see §3)\nafter-hours transfer\n", encoding="utf-8")
        expect("§3 does not select a heading that only mentions §3 (must-in)",
               run(so, str(ref), "--must-in", "§3::after-hours transfer").returncode, 1)
        expect("§3 does not select a heading that only mentions §3 (must-not-in)",
               run(so, str(ref), "--must-not-in", "§3::after-hours transfer").returncode, 0)

        # A requested visual comparison that cannot run must not pass.
        expect("visual on an unsupported format", run(o, n, "--visual").returncode, 2)
        bad_old, bad_new = Path(tmp, "bad_old.pdf"), Path(tmp, "bad_new.pdf")
        bad_old.write_bytes(b"not a pdf")
        bad_new.write_bytes(b"still not a pdf")
        expect("visual on files that do not render", run(str(bad_old), str(bad_new), "--visual").returncode, 2)
    print("version_diff contract: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
