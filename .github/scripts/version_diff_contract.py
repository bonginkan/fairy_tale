#!/usr/bin/env python3
"""Exercise scripts/version_diff.py exit codes.

The markdown, --out and packaging cases need the standard library only. The
Office / PDF cases need python-docx, python-pptx, openpyxl, Pillow, soffice and
poppler (pdftotext, pdfimages, pdftoppm); without them they are skipped, unless
VERSION_DIFF_REQUIRE_RENDERERS=1 (set in CI), which turns a skip into a failure.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import zipfile
import shutil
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
OFFICE_MODULES = ("docx", "pptx", "openpyxl", "PIL")
RENDER_TOOLS = ("pdftotext", "pdfimages", "pdftoppm")

OLD = "# A\nalpha one\n# B\nbeta one\n"
NEW = "# A\nalpha two\n# B\nbeta two\n"


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env
    )


def pair(tmp: str, name: str, old_text: str, new_text: str, ext: str = ".md") -> tuple[str, str]:
    old, new = Path(tmp, f"{name}_old{ext}"), Path(tmp, f"{name}_new{ext}")
    old.write_text(old_text, encoding="utf-8")
    new.write_text(new_text, encoding="utf-8")
    return str(old), str(new)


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

        declared_attribution(tmp)
        full_report(tmp)
        help_text()
        office_and_pdf(tmp)
        xlsx_formatting(tmp)
        office_formatting(tmp)
        xlsx_review_cases(tmp)
        second_review_cases(tmp)
        third_review_cases(tmp)
        fourth_review_cases(tmp)
        fifth_review_cases(tmp)
        sixth_review_cases(tmp)
        seventh_review_cases(tmp)
    package_gate()
    print("version_diff contract: ok")
    return 0


def declared_attribution(tmp: str) -> None:
    """Ledger 1 (R8): a change is declared only when every section it touches, old and new side, is declared."""
    o, n = pair(tmp, "rename", "# Declared\nkept\n# Undeclared\nbody\n", "# Declared\nkept\n# Declared\nbody\n")
    expect("renaming an undeclared heading to a declared name", run(o, n, "--declared", "# Declared").returncode, 3)
    expect("rename declared on both sides", run(o, n, "--declared", "# Declared", "--declared", "# Undeclared").returncode, 0)
    o, n = pair(tmp, "inserted", "# Undeclared\nfoo\nbar\n", "# Undeclared\nfoo\n# Declared\nbar\n")
    expect("a new declared heading takes lines from an undeclared section", run(o, n, "--declared", "# Declared").returncode, 3)
    o, n = pair(tmp, "moved", "# A\nx\n# B\ny\nz\n", "# A\nx\nz\n# B\ny\n")
    expect("a line moved out of an undeclared section", run(o, n, "--declared", "# A").returncode, 3)
    expect("a move between two declared sections", run(o, n, "--declared", "# A", "--declared", "# B").returncode, 0)
    o, n = pair(tmp, "prefix", "# A\nx\n# AB\ny\n", "# A\nx\n# AB\ny2\n")
    expect("declaring # A does not cover # AB", run(o, n, "--declared", "# A").returncode, 3)
    expect("declaring # AB covers # AB", run(o, n, "--declared", "# AB").returncode, 0)
    for blank in ("", "   ", "#", " ## "):
        expect(f"blank declaration {blank!r}", run(o, n, "--declared", blank).returncode, 2)
    o, n = pair(tmp, "indent", "# A\n```\n    code line\n```\n# B\nb\n", "# A\n```\ncode line\n```\n# B\nb\n")
    indent = run(o, n, "--declared", "# B")
    expect("removing code-block indentation is a change", indent.returncode, 3)
    if "変わった 1 行" not in indent.stdout:
        raise SystemExit("version_diff contract: indentation change not listed as a changed line")
    expect("indentation change in a declared section", run(o, n, "--declared", "# A").returncode, 0)
    o, n = pair(tmp, "blankline", "# A\none\n\ntwo\n# B\nb\n", "# A\none\ntwo\n# B\nb\n")
    expect("removing a blank line is a change", run(o, n, "--declared", "# B").returncode, 3)
    o, n = pair(tmp, "retitle", "# §3 Hours\nopen\n# §4 Fees\nfree\n", "# §3 Opening hours\nopen\n# §4 Fees\nfree\n")
    expect("retitling a declared heading", run(o, n, "--declared", "§3").returncode, 0)
    # A '#' line inside a fenced code block is code, not a heading.
    for fence in ("```", "~~~", "````"):
        inner = "```\n" if fence == "````" else ""
        o, n = pair(tmp, "fence" + str(len(fence)) + fence[0].replace("`", "b").replace("~", "t"),
                    f"# A\n{fence}\n{inner}# B\nx\n{fence}\n# C\ny\n",
                    f"# A\n{fence}\n{inner}# B\nx2 rule\n{fence}\n# C\ny\n")
        expect(f"edit under a '#' line in a {fence} fence, fence name declared", run(o, n, "--declared", "# B").returncode, 3)
        expect(f"edit under a '#' line in a {fence} fence, real section declared", run(o, n, "--declared", "# A").returncode, 0)
        expect(f"--must-in cannot be met by a code example ({fence})", run(o, n, "--must-in", "B::rule").returncode, 1)
        expect(f"--must-in finds the text in its real section ({fence})", run(o, n, "--must-in", "A::rule").returncode, 0)
    # The same holds for a fence opened inside a list item or a quote.
    cases = (
        ("list", "- ```\n  # B\n  {x}\n  ```\n"),
        ("list-indented", "- step\n  ```\n  # B\n  {x}\n  ```\n"),
        ("ordered", "1. ```\n   # B\n   {x}\n   ```\n"),
        ("quote", "> ```\n> # B\n> {x}\n> ```\n"),
        # A list or quote marker in front of a fence inside a plain code block is code, not the closing fence.
        ("code-with-list-fence", "```\n- ```\n# B\n{x}\n```\n"),
        ("code-with-quote-fence", "```\n> ```\n# B\n{x}\n```\n"),
        ("quote-with-bare-fence", "> ```\n> - ```\n> # B\n> {x}\n> ```\n"),
    )
    for name, block in cases:
        o, n = pair(tmp, "fence-" + name, "# A\n" + block.format(x="x") + "# C\ny\n",
                    "# A\n" + block.format(x="x2 rule") + "# C\ny\n")
        expect(f"edit after '# B' in a {name} fence, B declared", run(o, n, "--declared", "B").returncode, 3)
        expect(f"edit after '# B' in a {name} fence, A declared", run(o, n, "--declared", "A").returncode, 0)
        expect(f"--must-in cannot be met inside a {name} fence", run(o, n, "--must-in", "B::rule").returncode, 1)
    # A fence opened in a quote inside a list item closes at its "> ```" line; the heading after it is real.
    for name, block in (("list-quote", "- > ```\n  > # X\n  > code\n  > ```\n"),
                        ("ordered-quote", "1. > ```\n   > # X\n   > code\n   > ```\n")):
        o, n = pair(tmp, "fence-" + name, "# A\n" + block + "# B\nbody\n", "# A\n" + block + "# B\nbody rule\n")
        expect(f"edit under the heading after a {name} fence, B declared", run(o, n, "--declared", "B").returncode, 0)
        expect(f"edit under the heading after a {name} fence, A declared", run(o, n, "--declared", "A").returncode, 3)
        expect(f"--must-in finds the text after a {name} fence", run(o, n, "--must-in", "B::rule").returncode, 0)


def full_report(tmp: str) -> None:
    """Ledger 4: --out keeps long lines whole, and a report that cannot be written exits 2, not 1."""
    head, tail = "H" * 30, "y" * 240
    o, n = pair(
        tmp,
        "long",
        f"# A\n{tail}REMOVED-END\nSTART-OLD{tail}CHANGED-END-OLD\n",
        f"# A\nSTART-NEW{tail}CHANGED-END-NEW\n{head}{tail}ADDED-END\n",
    )
    report = Path(tmp, "report.md")
    expect("--out writes", run(o, n, "--out", str(report)).returncode, 0)
    text = report.read_text(encoding="utf-8")
    for whole in (f"{tail}REMOVED-END", f"START-OLD{tail}CHANGED-END-OLD", f"START-NEW{tail}CHANGED-END-NEW",
                  f"{head}{tail}ADDED-END"):
        if whole not in text:
            raise SystemExit(f"version_diff contract: --out report lost part of a long line ({whole[-20:]})")
    unwritable = run(o, n, "--out", tmp)
    expect("--out to a directory", unwritable.returncode, 2)
    if "Traceback" in unwritable.stdout + unwritable.stderr:
        raise SystemExit("version_diff contract: --out failure printed a traceback")
    expect("--out failure outranks a failed check", run(o, n, "--out", tmp, "--must", "absent").returncode, 2)
    # The report is renamed into place, so a link at the --out path (even one swapped in while rendering) is
    # replaced and never written through.
    other = Path(tmp, "elsewhere.md")
    other.write_text("keep me\n", encoding="utf-8")
    link = Path(tmp, "report-link.md")
    os.symlink(other, link)
    expect("--out onto a link to another file", run(o, n, "--out", str(link)).returncode, 0)
    if other.read_text(encoding="utf-8") != "keep me\n" or link.is_symlink():
        raise SystemExit("version_diff contract: --out wrote through a link instead of replacing it")
    # The target becomes a link to OLD while the report is being built: refused at write time, OLD intact.
    spec = importlib.util.spec_from_file_location("version_diff_race", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    swapped, before, real_diff = Path(tmp, "swapped.md"), Path(o).read_bytes(), tool.diff

    def diff_then_swap(*args):
        os.symlink(o, swapped)
        return real_diff(*args)

    tool.diff, argv = diff_then_swap, sys.argv
    sys.argv = ["version_diff.py", o, n, "--out", str(swapped)]
    try:
        code = tool.main()
    finally:
        sys.argv, tool.diff = argv, real_diff
    expect("--out swapped to a link to OLD while rendering", code, 2)
    if Path(o).read_bytes() != before:
        raise SystemExit("version_diff contract: --out swapped mid-run overwrote OLD")
    for side, target in (("OLD", o), ("NEW", n)):
        before = Path(target).read_bytes()
        expect(f"--out onto {side}", run(o, n, "--out", target).returncode, 2)
        if Path(target).read_bytes() != before:
            raise SystemExit(f"version_diff contract: --out overwrote the {side} input")


def help_text() -> None:
    """MISA 3's note: --help describes section labels the way the card does (whole token that opens the heading)."""
    text = run("--help").stdout
    if "contains SECTION" in text or "whole token" not in text:
        raise SystemExit("version_diff contract: --help still describes SECTION as a substring")


def renderers_missing() -> list[str]:
    missing = [m for m in OFFICE_MODULES if importlib.util.find_spec(m) is None]
    missing += [t for t in RENDER_TOOLS if shutil.which(t) is None]
    soffice = (shutil.which("soffice") or shutil.which("libreoffice")
               or (os.path.isfile("/Applications/LibreOffice.app/Contents/MacOS/soffice") and "app"))
    return missing + ([] if soffice else ["soffice"])


def docx_file(path: Path, body: str, url: str) -> str:
    import docx
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    d = docx.Document()
    d.add_heading("Links", level=1)
    p = d.add_paragraph("See ")
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), d.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run_el, text_el = OxmlElement("w:r"), OxmlElement("w:t")
    text_el.text = "the guide"
    run_el.append(text_el)
    link.append(run_el)
    p._p.append(link)
    d.add_heading("Body", level=1)
    d.add_paragraph(body)
    d.save(path)
    return str(path)


def pptx_file(path: Path, body: str, url: str) -> str:
    import pptx
    from pptx.util import Inches

    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1)).text_frame.text = body
    r = slide.shapes.add_textbox(Inches(1), Inches(3), Inches(6), Inches(1)).text_frame.paragraphs[0].add_run()
    r.text = "the guide"
    r.hyperlink.address = url
    deck.save(path)
    return str(path)


def hidden_deck(path: Path, body: str) -> str:
    """Two slides; slide 1 is hidden and only slide 2's picture differs, so only --visual sees the change."""
    import pptx
    from pptx.util import Inches
    from PIL import Image

    png = path.with_suffix(".png")
    Image.new("RGB", (60, 60), "white" if body == "before" else "black").save(png)
    deck = pptx.Presentation()
    for _ in range(2):
        deck.slides.add_slide(deck.slide_layouts[6])
    deck.slides[0]._element.set("show", "0")
    deck.slides[1].shapes.add_picture(str(png), Inches(1), Inches(1))
    deck.save(path)
    return str(path)


def xlsx_file(path: Path, body: str, url: str) -> str:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws["A1"] = body
    ws["A2"] = "the guide"
    ws["A2"].hyperlink = url
    wb.save(path)
    return str(path)


def pdf_file(path: Path, color: str) -> str:
    from PIL import Image

    Image.new("RGB", (300, 300), color).save(path, "PDF")
    return str(path)


def xlsx_formatting(tmp: str) -> None:
    """A fill, a row height or an extra sheet part changed with no cell text changed is still a change, and a cell
    or range declaration covers it only when the cell lies inside."""
    try:
        import openpyxl
        from openpyxl.styles import PatternFill
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: xlsx formatting cases required but openpyxl is missing")
        print("version_diff contract: xlsx formatting cases skipped (missing: openpyxl)")
        return

    def book(path: Path, fill: bool, height: float | None) -> str:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["A1"], ws["B2"] = "title", "answer"
        if fill:
            ws["B2"].fill = PatternFill("solid", fgColor="FFFF00")
        if height:
            ws.row_dimensions[2].height = height
        wb.save(path)
        return str(path)

    old = book(Path(tmp, "fmt_old.xlsx"), False, None)
    filled = book(Path(tmp, "fmt_fill.xlsx"), True, None)
    listed = run(old, filled)
    if "Data!B2 書式" not in listed.stdout or "FFFF00" not in listed.stdout:
        raise SystemExit("version_diff contract: xlsx fill change not listed")
    expect("xlsx fill on an undeclared cell", run(old, filled, "--declared", "Data!A1").returncode, 3)
    expect("xlsx fill on the declared cell", run(old, filled, "--declared", "Data!B2").returncode, 0)
    expect("xlsx fill inside a declared range", run(old, filled, "--declared", "Data!A1:C3").returncode, 0)
    expect("xlsx fill outside a declared range", run(old, filled, "--declared", "Data!C3:D9").returncode, 3)
    expect("xlsx cell label does not select a longer cell name", run(old, filled, "--declared", "Data!B").returncode, 3)
    taller = book(Path(tmp, "fmt_tall.xlsx"), False, 60)
    expect("xlsx row height outside the declaration", run(old, taller, "--declared", "Data!A5").returncode, 3)
    expect("xlsx row height of a declared cell's row", run(old, taller, "--declared", "Data!B2").returncode, 0)
    expect("xlsx row height declared by sheet", run(old, taller, "--declared", "Data").returncode, 0)


def office_formatting(tmp: str) -> None:
    """A highlight in docx and a moved or recoloured shape in pptx are changes even with the text unchanged."""
    try:
        import docx
        import pptx
        from docx.enum.text import WD_COLOR_INDEX
        from pptx.dml.color import RGBColor
        from pptx.util import Inches
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: docx/pptx formatting cases required but python-docx/pptx missing")
        print("version_diff contract: docx/pptx formatting cases skipped (missing: python-docx or python-pptx)")
        return

    def doc(path: Path, mark: bool) -> str:
        d = docx.Document()
        d.add_heading("Alpha", 1)
        run = d.add_paragraph().add_run("the answer")
        if mark:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        d.add_heading("Beta", 1)
        d.add_paragraph("other text")
        d.save(path)
        return str(path)

    old, new = doc(Path(tmp, "hl_old.docx"), False), doc(Path(tmp, "hl_new.docx"), True)
    if "蛍光=" not in run(old, new).stdout:
        raise SystemExit("version_diff contract: docx highlight not listed")
    expect("docx highlight outside the declaration", run(old, new, "--declared", "Beta").returncode, 3)
    expect("docx highlight inside the declaration", run(old, new, "--declared", "Alpha").returncode, 0)

    def deck(path: Path, shift: int, red: bool) -> str:
        p = pptx.Presentation()
        slide = p.slides.add_slide(p.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1 + shift), Inches(1), Inches(3), Inches(1))
        r = box.text_frame.paragraphs[0].add_run()
        r.text = "title"
        if red:
            r.font.color.rgb = RGBColor(255, 0, 0)
        p.save(path)
        return str(path)

    base = deck(Path(tmp, "mv_old.pptx"), 0, False)
    moved, red = deck(Path(tmp, "mv_new.pptx"), 1, False), deck(Path(tmp, "red_new.pptx"), 0, True)
    expect("pptx shape moved, other slide declared", run(base, moved, "--declared", "2枚目").returncode, 3)
    expect("pptx shape moved, its slide declared", run(base, moved, "--declared", "1枚目").returncode, 0)
    if "字の色=FF0000" not in run(base, red).stdout:
        raise SystemExit("version_diff contract: pptx run colour not listed")


def xlsx_review_cases(tmp: str) -> None:
    """Each cell keeps its own line; a changed conditional-format threshold is a change; gradient fills read."""
    try:
        import openpyxl
        from openpyxl.formatting.rule import CellIsRule
        from openpyxl.styles import GradientFill, PatternFill
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: xlsx review cases required but openpyxl missing")
        print("version_diff contract: xlsx review cases skipped (missing: openpyxl)")
        return

    def book(path: Path, fill_a1: bool, b1: str, threshold: str) -> str:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "S"
        ws["B1"] = b1
        ws["D4"] = 5
        ws["C3"].fill = GradientFill(stop=("FF0000", "0000FF"))
        if fill_a1:
            ws["A1"].fill = PatternFill("solid", fgColor="FFFF00")
        ws.conditional_formatting.add("D4", CellIsRule(operator="greaterThan", formula=[threshold],
                                                       fill=PatternFill("solid", bgColor="FF0000")))
        wb.save(path)
        return str(path)

    base = book(Path(tmp, "rv_base.xlsx"), False, "old", "10")
    both = book(Path(tmp, "rv_both.xlsx"), True, "new", "10")
    cf = book(Path(tmp, "rv_cf.xlsx"), True, "old", "20")
    expect("gradient fill in an unchanged cell", run(base, base).returncode, 0)
    report = run(base, both).stdout
    if "[S!B1] old\n  → [S!B1] new" not in report or "- [S!A1 書式] 塗り=FFFF00" not in report:
        raise SystemExit("version_diff contract: A1 formatting and B1 value not shown as their own lines")
    expect("conditional-format threshold outside the declaration", run(base, cf, "--declared", "S!A1").returncode, 3)
    expect("conditional-format threshold declared", run(base, cf, "--declared", "S!A1", "--declared", "S").returncode, 0)


def second_review_cases(tmp: str) -> None:
    """Round-two findings: validation bounds, border colour, column spans, exact sheet titles, gradient rule fills,
    and formatting inside Word and PowerPoint tables and groups."""
    try:
        import docx
        import openpyxl
        import pptx
        from docx.enum.text import WD_COLOR_INDEX
        from openpyxl.formatting.rule import Rule
        from openpyxl.styles import Border, GradientFill, PatternFill, Side
        from openpyxl.styles.differential import DifferentialStyle
        from openpyxl.worksheet.datavalidation import DataValidation
        from pptx.dml.color import RGBColor
        from pptx.util import Inches
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: second review cases required but a reader library is missing")
        print("version_diff contract: second review cases skipped (missing: openpyxl, python-docx or python-pptx)")
        return

    def book(name: str, fill=False, upper="10", border="000000", width=None, appendix=0) -> str:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["B1"] = 1
        if fill:
            ws["A1"].fill = PatternFill("solid", fgColor="FFFF00")
        ws["C2"].border = Border(left=Side(style="thin", color=border))
        dv = DataValidation(type="whole", operator="between", formula1="1", formula2=upper)
        ws.add_data_validation(dv)
        dv.add("D4")
        if width:
            ws.column_dimensions.group("B", "D")
            ws.column_dimensions["B"].width = width
        ws.conditional_formatting.add("B1", Rule(type="cellIs", operator="greaterThan", formula=["1"], dxf=DifferentialStyle(
            fill=GradientFill(stop=("FF0000", "00FF00")))))
        wb.create_sheet("Data Appendix")["A1"] = appendix
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    base = book("r2_base.xlsx")
    expect("gradient fill in a conditional format", run(base, base).returncode, 0)
    expect("validation upper bound with a declared cell", run(base, book("r2_dv.xlsx", fill=True, upper="20"),
                                                               "--declared", "Data!A1").returncode, 3)
    expect("border colour of an undeclared cell", run(base, book("r2_border.xlsx", border="FF0000"),
                                                      "--declared", "Data!B1").returncode, 3)
    widths = book("r2_cols.xlsx", width=30)
    expect("column span B:D with one cell declared", run(base, widths, "--declared", "Data!B1").returncode, 3)
    expect("column span B:D with the span declared", run(base, widths, "--declared", "Data!B1:D1").returncode, 0)
    other = book("r2_app.xlsx", appendix=5)
    expect("sheet title is not a prefix of another sheet", run(base, other, "--declared", "Data").returncode, 3)
    expect("the other sheet declared", run(base, other, "--declared", "Data Appendix").returncode, 0)

    def doc(name: str, mark=False, bold_off=False) -> str:
        d = docx.Document()
        run_ = d.add_heading("", 1).add_run("Alpha")
        if bold_off:
            run_.font.bold = False
        cell_run = d.add_table(rows=1, cols=2).cell(0, 0).paragraphs[0].add_run("cell text")
        if mark:
            cell_run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        d.add_heading("Beta", 1)
        path = Path(tmp, name)
        d.save(path)
        return str(path)

    plain = doc("r2_plain.docx")
    expect("docx table cell highlight", run(plain, doc("r2_mark.docx", mark=True), "--declared", "Beta").returncode, 3)
    expect("docx bold turned off", run(plain, doc("r2_bold.docx", bold_off=True), "--declared", "Beta").returncode, 3)

    def deck(name: str, red=False, group_shift=0, table_shift=0) -> str:
        p = pptx.Presentation()
        slide = p.slides.add_slide(p.slide_layouts[6])
        group = slide.shapes.add_group_shape()
        group.shapes.add_textbox(Inches(1), Inches(1), Inches(1), Inches(1)).text_frame.text = "g"
        group.left = Inches(1 + group_shift)
        frame = slide.shapes.add_table(1, 2, Inches(1 + table_shift), Inches(3), Inches(4), Inches(1))
        r = frame.table.cell(0, 0).text_frame.paragraphs[0].add_run()
        r.text = "tc"
        if red:
            r.font.color.rgb = RGBColor(255, 0, 0)
        p.slides.add_slide(p.slide_layouts[6])
        path = Path(tmp, name)
        p.save(path)
        return str(path)

    still = deck("r2_base.pptx")
    expect("pptx table cell colour", run(still, deck("r2_red.pptx", red=True), "--declared", "2枚目").returncode, 3)
    expect("pptx group moved", run(still, deck("r2_group.pptx", group_shift=1), "--declared", "2枚目").returncode, 3)
    moved = run(still, deck("r2_table.pptx", table_shift=1), "--declared", "2枚目")
    if moved.returncode != 3 or "宣言外の変更（1 件）" not in moved.stdout:
        raise SystemExit("version_diff contract: a moved table must be one undeclared change")


def third_review_cases(tmp: str) -> None:
    """Round-three findings: diagonal direction, gradient angle, sheet titles containing "!", row and column labels
    declared as printed, page ranges in xlsx, and the cell of a table run in Word and PowerPoint."""
    try:
        import docx
        import openpyxl
        import pptx
        from docx.enum.text import WD_COLOR_INDEX
        from openpyxl.formatting.rule import Rule
        from openpyxl.styles import Border, GradientFill, Side
        from openpyxl.styles.differential import DifferentialStyle
        from pptx.dml.color import RGBColor
        from pptx.util import Inches
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: third review cases required but a reader library is missing")
        print("version_diff contract: third review cases skipped (missing: openpyxl, python-docx or python-pptx)")
        return

    def book(name: str, a1=1, diag="up", degree=0, appendix=0, row7=None) -> str:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["A1"] = a1
        ws["C1"].border = Border(diagonal=Side(style="thin"), diagonalUp=diag == "up", diagonalDown=diag == "down")
        ws.conditional_formatting.add("C1", Rule(type="cellIs", operator="greaterThan", formula=["1"], dxf=DifferentialStyle(
            fill=GradientFill(degree=degree, stop=("FF0000", "00FF00")))))
        if row7:
            ws.row_dimensions[7].height = row7
        wb.create_sheet("Data!Appendix")["A1"] = appendix
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    base = book("r3_base.xlsx")
    expect("declared cell only", run(base, book("r3_a1.xlsx", a1=2), "--declared", "Data!A1").returncode, 0)
    expect("diagonal direction of an undeclared cell", run(base, book("r3_diag.xlsx", a1=2, diag="down"),
                                                           "--declared", "Data!A1").returncode, 3)
    expect("gradient angle in a conditional format", run(base, book("r3_deg.xlsx", a1=2, degree=90),
                                                         "--declared", "Data!A1").returncode, 3)
    other = book("r3_app.xlsx", appendix=5)
    expect("sheet title with ! is another sheet", run(base, other, "--declared", "Data").returncode, 3)
    expect("sheet title with ! declared", run(base, other, "--declared", "Data!Appendix").returncode, 0)
    expect("row label declared as printed", run(base, book("r3_row.xlsx", row7=30), "--declared", "Data!行7").returncode, 0)
    spec = importlib.util.spec_from_file_location("version_diff_under_test", TOOL)
    vd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vd)
    vd.EXACT_SHEETS[:] = ["data!appendix", "data"]
    if not (vd.covers(["p.1-p.2"], "p.1") and vd.covers(["Data!列B:D"], "Data!列B:D")):
        raise SystemExit("version_diff contract: page ranges and printed column labels must be declarable in xlsx")

    def doc(name: str, mark=None) -> str:
        d = docx.Document()
        table = d.add_table(rows=1, cols=2)
        for ci in range(2):
            r = table.cell(0, ci).paragraphs[0].add_run("same")
            if mark == ci:
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
        path = Path(tmp, name)
        d.save(path)
        return str(path)

    out = run(doc("r3_d0.docx"), doc("r3_d1.docx", mark=1)).stdout
    if "[表1 行1 列2 書式]" not in out:
        raise SystemExit("version_diff contract: a Word table run must name its cell")

    def deck(name: str, red=None) -> str:
        p = pptx.Presentation()
        table = p.slides.add_slide(p.slide_layouts[6]).shapes.add_table(1, 2, Inches(1), Inches(1), Inches(4), Inches(1))
        for ci in range(2):
            r = table.table.cell(0, ci).text_frame.paragraphs[0].add_run()
            r.text = "same"
            if red == ci:
                r.font.color.rgb = RGBColor(255, 0, 0)
        path = Path(tmp, name)
        p.save(path)
        return str(path)

    out = run(deck("r3_p0.pptx"), deck("r3_p1.pptx", red=1)).stdout
    if "行1 列2 書式]" not in out:
        raise SystemExit("version_diff contract: a PowerPoint table run must name its cell")


def fourth_review_cases(tmp: str) -> None:
    """Round-four findings: a sheet titled like another sheet's cell, a sheet titled like a page, a cell format the
    lines do not show, rows gaining or losing their only cell, and Word rows that start after the first column."""
    try:
        import docx
        import openpyxl
        from docx.enum.text import WD_COLOR_INDEX
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        from openpyxl.styles import Font
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: fourth review cases required but a reader library is missing")
        print("version_diff contract: fourth review cases skipped (missing: openpyxl or python-docx)")
        return

    def book(name: str, a1=1, other=0, sup=False, b7=None, c9=True, rule=False) -> str:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["A1"] = a1
        ws["B1"] = "x"
        if sup:
            ws["B1"].font = Font(vertAlign="superscript")
        if b7 is not None:
            ws["B7"] = b7
        if c9:
            ws["C9"] = "only"
        wb.create_sheet("Data!A1")["A1"] = other
        page = wb.create_sheet("p.1")
        page["A1"] = "pg"
        if rule:
            dv = DataValidation(type="whole", operator="between", formula1="1", formula2="9")
            dv.add("A1")
            page.add_data_validation(dv)
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    base = book("r4_base.xlsx")
    a1 = book("r4_a1.xlsx", a1=2)
    expect("cell of Data with a sheet titled Data!A1, sheet declared", run(base, a1, "--declared", "Data").returncode, 0)
    expect("cell of Data with a sheet titled Data!A1, cell declared", run(base, a1, "--declared", "Data!A1").returncode, 0)
    other = book("r4_other.xlsx", other=5)
    expect("sheet titled Data!A1 is not the cell", run(base, other, "--declared", "Data!A1").returncode, 3)
    expect("sheet titled Data!A1 declared quoted", run(base, other, "--declared", "'Data!A1'").returncode, 0)
    expect("cell format the lines do not show", run(base, book("r4_sup.xlsx", a1=2, sup=True),
                                                     "--declared", "Data!A1").returncode, 3)
    added = book("r4_b7.xlsx", b7="new")
    expect("cell added to an empty row", run(base, added, "--declared", "Data!B7").returncode, 0)
    expect("cell added to an empty row, sheet declared", run(base, added, "--declared", "Data").returncode, 0)
    expect("only cell of a row removed", run(base, book("r4_c9.xlsx", c9=False), "--declared", "Data!C9").returncode, 0)
    rule = book("r4_rule.xlsx", rule=True)
    expect("sheet titled like a page is not the page", run(base, rule, "--declared", "p.1-p.2").returncode, 3)
    expect("sheet titled like a page declared quoted", run(base, rule, "--declared", "'p.1'").returncode, 0)

    def doc(name: str, mark: bool) -> str:
        d = docx.Document()
        table = d.add_table(rows=1, cols=2)
        tr = table.rows[0]._tr
        tr.remove(tr.tc_lst[0])
        before = OxmlElement("w:gridBefore")
        before.set(qn("w:val"), "1")
        tr.get_or_add_trPr().append(before)
        r = Paragraph(tr.tc_lst[0].xpath("./w:p")[0], table).add_run("same")
        if mark:
            r.font.highlight_color = WD_COLOR_INDEX.YELLOW
        path = Path(tmp, name)
        d.save(path)
        return str(path)

    if "[表1 行1 列2 書式]" not in run(doc("r4_g0.docx", False), doc("r4_g1.docx", True)).stdout:
        raise SystemExit("version_diff contract: a Word cell after gridBefore must name its grid column")


def fifth_review_cases(tmp: str) -> None:
    """Round-five findings: page labels against sheets titled like pages, titles with doubled spaces, and workbooks
    that differ only in style or font numbering or in row spans."""
    try:
        import openpyxl
        from openpyxl.styles import Font
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: fifth review cases required but openpyxl is missing")
        print("version_diff contract: fifth review cases skipped (missing: openpyxl)")
        return

    def book(name: str, title: str, rule=False, a1=1) -> str:
        wb = openpyxl.Workbook()
        wb.active.title = "Data"
        wb.active["A1"] = "x"
        ws = wb.create_sheet(title)
        ws["A1"] = a1
        if rule:
            dv = DataValidation(type="whole", operator="between", formula1="1", formula2="9")
            dv.add("A1")
            ws.add_data_validation(dv)
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    for title in ("p.1", "p.1-p.2"):
        base, rule = book("r5_%s_a.xlsx" % title, title), book("r5_%s_b.xlsx" % title, title, rule=True)
        expect("page label %s does not declare the sheet %s" % (title, title),
               run(base, rule, "--declared", title).returncode, 3)
        expect("quoted sheet '%s' declared" % title, run(base, rule, "--declared", "'%s'" % title).returncode, 0)
    expect("sheet title with doubled spaces declared", run(book("r5_sp_a.xlsx", "Data  Q"),
                                                           book("r5_sp_b.xlsx", "Data  Q", a1=2),
                                                           "--declared", "Data  Q").returncode, 0)

    def fonts(name: str, flip: bool) -> str:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        cells = [("A1", "a", Font(name="Arial", bold=True)), ("B1", "b", Font(name="Courier"))]
        for ref, value, font in (reversed(cells) if flip else cells):
            ws[ref] = value
            ws[ref].font = font
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    first = fonts("r5_f1.xlsx", False)
    expect("font numbering only", run(first, fonts("r5_f2.xlsx", True), "--declared", "Data").returncode, 0)
    spans = Path(tmp, "r5_spans.xlsx")
    with zipfile.ZipFile(first) as zin, zipfile.ZipFile(spans, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b'<row r="1"', b'<row r="1" spans="1:9"', 1)
            zout.writestr(item, data)
    expect("row spans only", run(first, str(spans), "--declared", "Data").returncode, 0)


def sixth_review_cases(tmp: str) -> None:
    """Round-six finding: sheet titles that differ only in spacing stay separate sheets."""
    try:
        import openpyxl
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: sixth review cases required but openpyxl is missing")
        print("version_diff contract: sixth review cases skipped (missing: openpyxl)")
        return

    def book(name: str, two=1, three=1) -> str:
        wb = openpyxl.Workbook()
        wb.active.title = "Data"
        wb.active["A1"] = "x"
        wb.create_sheet("Data  Q")["A1"] = two
        wb.create_sheet("Data   Q")["A1"] = three
        wb.create_sheet("Data Q")["A1"] = 0
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    base, two, three = book("r6_base.xlsx"), book("r6_two.xlsx", two=2), book("r6_three.xlsx", three=2)
    expect("three-space sheet edited, two-space declared", run(base, three, "--declared", "Data  Q").returncode, 3)
    expect("two-space sheet edited, three-space declared", run(base, two, "--declared", "Data   Q").returncode, 3)
    expect("two-space sheet edited, one-space cell declared", run(base, two, "--declared", "Data Q!A1").returncode, 3)
    expect("two-space sheet edited and declared", run(base, two, "--declared", "Data  Q").returncode, 0)
    expect("two-space cell edited and declared", run(base, two, "--declared", "Data  Q!A1").returncode, 0)



def seventh_review_cases(tmp: str) -> None:
    """Round-seven findings: an exact sheet and reference win over a normalized title, and "！" still separates a
    sheet from its reference."""
    try:
        import openpyxl
    except ImportError:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: seventh review cases required but openpyxl is missing")
        print("version_diff contract: seventh review cases skipped (missing: openpyxl)")
        return

    def book(name: str, data=1, wide=1) -> str:
        wb = openpyxl.Workbook()
        wb.active.title = "Data"
        wb.active["A1"] = data
        wb.create_sheet("Data！A1")["A1"] = wide
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    base, data, wide = book("r7_base.xlsx"), book("r7_data.xlsx", data=2), book("r7_wide.xlsx", wide=2)
    expect("Data A1 edited, Data!A1 declared", run(base, data, "--declared", "Data!A1").returncode, 0)
    expect("full-width sheet edited, Data!A1 declared", run(base, wide, "--declared", "Data!A1").returncode, 3)
    expect("full-width sheet edited and declared by its printed name",
           run(base, wide, "--declared", "'Data！A1'").returncode, 0)
    expect("Data A1 edited, full-width sheet declared", run(base, data, "--declared", "'Data！A1'").returncode, 3)

    def plain(name: str, value) -> str:
        wb = openpyxl.Workbook()
        wb.active.title = "Data"
        wb.active["A1"] = value
        path = Path(tmp, name)
        wb.save(path)
        return str(path)

    old, new = plain("r7_plain_old.xlsx", 1), plain("r7_plain_new.xlsx", 2)
    expect("Data A1 edited, Data！Ａ１ declared", run(old, new, "--declared", "Data！Ａ１").returncode, 0)
    expect("Data A1 edited, Data!Ａ１ declared", run(old, new, "--declared", "Data!Ａ１").returncode, 0)
    expect("Data A1 edited, Data！B1 declared", run(old, new, "--declared", "Data！B1").returncode, 3)

def office_and_pdf(tmp: str) -> None:
    """Ledger 3: link targets, visual changes on undeclared pages, and Office --visual that actually renders."""
    missing = renderers_missing()
    if missing:
        if os.environ.get("VERSION_DIFF_REQUIRE_RENDERERS") == "1":
            raise SystemExit("version_diff contract: Office/PDF cases required but missing: " + ", ".join(missing))
        print("version_diff contract: Office/PDF cases skipped (missing: " + ", ".join(missing) + ")")
        return
    a, b = "https://example.com/a", "https://example.com/b"
    makers = (("docx", docx_file, "Body", "p.1"), ("pptx", pptx_file, "1枚目", "1枚目"), ("xlsx", xlsx_file, "Data", "p.1"))
    for ext, make, section, page in makers:
        old = make(Path(tmp, f"link_old.{ext}"), "same body", a)
        new = make(Path(tmp, f"link_new.{ext}"), "same body", b)
        moved = run(old, new)
        if b not in moved.stdout:
            raise SystemExit(f"version_diff contract: {ext} link target change not listed")
        expect(f"{ext} link target change outside the declaration", run(old, new, "--declared", "Elsewhere").returncode, 3)
        # Positive control: a normal Office pair renders, and a change declared by section and page passes.
        edited = make(Path(tmp, f"edit_new.{ext}"), "edited body", a)
        visual = run(old, edited, "--visual", "--declared", section, "--declared", page)
        expect(f"{ext} --visual with the change declared", visual.returncode, 0)
        if f"見た目が変わったページ：{page}" not in visual.stdout:
            raise SystemExit(f"version_diff contract: {ext} --visual did not see the edited page")
        if ext == "docx":
            expect(f"{ext} --visual with the page left undeclared",
                   run(old, edited, "--visual", "--declared", section).returncode, 3)
    # A hidden slide is not rendered: the page that changed is the deck's slide 2, and is declared as such.
    old, new = hidden_deck(Path(tmp, "hidden_old.pptx"), "before"), hidden_deck(Path(tmp, "hidden_new.pptx"), "after")
    expect("pptx change on slide 2 behind a hidden slide 1, declared 2枚目",
           run(old, new, "--visual", "--declared", "2枚目").returncode, 0)
    expect("pptx change on slide 2 behind a hidden slide 1, declared 1枚目",
           run(old, new, "--visual", "--declared", "1枚目").returncode, 3)
    white, black = pdf_file(Path(tmp, "white.pdf"), "white"), pdf_file(Path(tmp, "black.pdf"), "black")
    expect("pdf image-only change on an undeclared page", run(white, black, "--visual", "--declared", "p.9").returncode, 3)
    expect("pdf image-only change on a declared page", run(white, black, "--visual", "--declared", "p.1").returncode, 0)
    expect("pdf image-only change inside a declared range",
           run(white, black, "--visual", "--declared", "p.1-p.3").returncode, 0)
    # Extraction works but rendering does not: pdftoppm is missing from PATH.
    bin_dir = Path(tmp, "bin-no-pdftoppm")
    bin_dir.mkdir()
    for tool in ("pdftotext", "pdfimages"):
        os.symlink(shutil.which(tool), bin_dir / tool)
    env = dict(os.environ, PATH=str(bin_dir))
    expect("render failure after extraction", run(white, black, "--visual", env=env).returncode, 2)
    expect("render failure outranks a failed check",
           run(white, black, "--visual", "--must", "absent", env=env).returncode, 2)


def package_gate() -> None:
    """Ledger 5: the release package must refuse to build without the CLI the card tells readers to run."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import package_skills

    with tempfile.TemporaryDirectory() as out:
        package_skills.build(Path(out, "full.tar.gz"))  # runs the card's command from the extracted tarball
        kept = package_skills.PACKAGE_REFERENCE_FILES
        package_skills.PACKAGE_REFERENCE_FILES = [p for p in kept if p.name != "version_diff.py"]
        try:
            package_skills.build(Path(out, "without-cli.tar.gz"))
        except SystemExit as stop:
            if "scripts/version_diff.py" not in str(stop):
                raise SystemExit(f"version_diff contract: package gate failed for another reason: {stop}")
        else:
            raise SystemExit("version_diff contract: a package without scripts/version_diff.py was built")
        finally:
            package_skills.PACKAGE_REFERENCE_FILES = kept


if __name__ == "__main__":
    raise SystemExit(main())
