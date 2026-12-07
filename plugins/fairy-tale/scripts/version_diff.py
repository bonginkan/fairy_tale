#!/usr/bin/env python3
"""Show what changed between two versions of a deliverable, and run the reviewer's pass/fail checks on the new one.

Weekly review 2026-12-07 (Mech Elon's theme): a fix replaces only the lines it targets, and every re-review request carries
the list of removed and changed lines produced by this script, so a reviewer on another model also sees lines that moved
without being asked to. A blocking finding may carry a one-line check written by the reviewer; the fixer runs those checks
here and does not send a version that fails one.

usage:
  version_diff.py OLD NEW [--must TEXT]... [--must-not TEXT]... [--max-lines N] [--out PATH]
                  [--old-sha PREFIX] [--new-sha PREFIX] [--declared TEXT]... [--visual]
  formats: .md .txt .csv .html .json (as text), .docx, .pptx, .xlsx, .pdf (pdftotext)
  --old-sha / --new-sha: SHA-256 prefix (8+ hex) the file must start with; a mismatch exits 2 before diffing
  --max-lines: lines to show per section on the console (0 = all); --out writes the complete report to a file
  --declared: section the fixer claims to have changed (substring of the heading / slide / sheet / page label);
              changes outside every declared section are listed as 宣言外
  --visual: render both versions and compare page images (pdftoppm; soffice for docx/pptx/xlsx)
exit code: 0 = all checks passed (or none given), 1 = a check failed, 2 = could not read a file or a SHA prefix did not match,
           3 = no check failed but there is a change outside the declared sections
"""
import argparse, difflib, hashlib, os, re, subprocess, sys, tempfile, unicodedata


def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


TOP = "(冒頭)"


def short_sha(data):
    return hashlib.sha256(data).hexdigest()[:16]


def lines_docx(path):
    """(section, line) pairs. Section = latest Heading paragraph, or the [ヘッダー]-type prefix of the line."""
    import docx, zipfile
    from xml.etree import ElementTree as ET
    d = docx.Document(path)
    out, tables, sec, tn = [], [], TOP, 1
    for el in d.element.body.iterchildren():
        if el.tag.endswith("}p"):
            p = docx.text.paragraph.Paragraph(el, d)
            if (p.style.name or "").startswith(("Heading", "見出し")) and p.text.strip():
                sec = p.text
            out.append((sec, p.text))
        elif el.tag.endswith("}tbl"):
            t = docx.table.Table(el, d)
            for ri, row in enumerate(t.rows, 1):
                cells = []
                for c in row.cells:
                    if not cells or cells[-1] != c.text:  # merged cells repeat their text
                        cells.append(c.text)
                tables.append((sec, "[表%d 行%d] %s" % (tn, ri, " | ".join(cells))))
            tn += 1
    out += tables
    for si, s in enumerate(d.sections, 1):
        for label, parts in (("[ヘッダー]", (s.header, s.first_page_header, s.even_page_header)),
                             ("[フッター]", (s.footer, s.first_page_footer, s.even_page_footer))):
            for part in parts:
                if not part.is_linked_to_previous:
                    out += [(label, "%s %s" % (label, p.text)) for p in part.paragraphs]
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for tx in d.element.body.iter(W + "txbxContent"):
        if any(a.tag.endswith("}Fallback") for a in tx.iterancestors()):  # the same box is stored twice
            continue
        out += [("[テキストボックス]", "[テキストボックス] " + "".join(t.text or "" for t in p.iter(W + "t")))
                for p in tx.iter(W + "p")]
    with zipfile.ZipFile(path) as z:
        if "word/comments.xml" in z.namelist():
            for c in ET.fromstring(z.read("word/comments.xml")).iter(W + "comment"):
                body = " ".join("".join(t.text or "" for t in p.iter(W + "t")) for p in c.iter(W + "p"))
                out.append(("[コメント]", "[コメント] %s: %s" % (c.get(W + "author", ""), body)))
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    for el in d.element.body.iter():
        rid = el.get(R + "embed") or (el.get(R + "id") if el.tag.endswith("}imagedata") else None)
        if rid and rid in d.part.rels and d.part.rels[rid].reltype.endswith("/image"):
            blob = d.part.rels[rid].target_part.blob
            out.append(("[画像]", "[画像] %s %dバイト" % (short_sha(blob), len(blob))))
    return out


def pptx_shapes(shapes, si, out):
    for sh in shapes:
        if sh.shape_type == 6:  # group: recurse
            pptx_shapes(sh.shapes, si, out)
            continue
        if sh.has_text_frame:
            out += [("%d枚目" % si, "[%d枚目] %s" % (si, p)) for p in sh.text_frame.text.splitlines()]
        pos = "%s,%s,%s,%s" % (sh.left, sh.top, sh.width, sh.height)
        if getattr(sh, "has_table", False) and sh.has_table:
            out.append(("%d枚目" % si, "[%d枚目 表位置] %s" % (si, pos)))
            for row in sh.table.rows:
                out.append(("%d枚目" % si, "[%d枚目 表] %s" % (si, " | ".join(c.text for c in row.cells))))
        if sh.shape_type == 13 or sh.__class__.__name__ in ("Picture", "PlaceholderPicture"):
            try:
                out.append(("%d枚目" % si, "[%d枚目 画像] %s %s" % (si, short_sha(sh.image.blob), pos)))
            except Exception:  # linked picture without embedded bytes
                out.append(("%d枚目" % si, "[%d枚目 画像] (埋め込みなし) %s" % (si, pos)))


def lines_pptx(path):
    import pptx
    out = []
    for si, slide in enumerate(pptx.Presentation(path).slides, 1):
        pptx_shapes(slide.shapes, si, out)
        if slide.has_notes_slide:
            out += [("%d枚目" % si, "[%d枚目 ノート] %s" % (si, p)) for p in slide.notes_slide.notes_text_frame.text.splitlines()]
    return out


def lines_xlsx(path):
    import openpyxl
    out = []
    for ws in openpyxl.load_workbook(path, data_only=False).worksheets:
        out.append((ws.title, "[シート] %s state=%s" % (ws.title, "visible" if ws.sheet_state == "visible" else ws.sheet_state)))
        out += [(ws.title, "[%s!結合] %s" % (ws.title, r)) for r in sorted(str(r) for r in ws.merged_cells.ranges)]
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None and str(c.value).strip():
                    fmt = "" if c.number_format == "General" else " fmt=%s" % c.number_format
                    out.append((ws.title, "[%s!%s] %s%s" % (ws.title, c.coordinate, c.value, fmt)))
    return out


def pdf_image_counts(path):
    """Images per page from pdfimages -list; empty when pdfimages is missing or fails."""
    try:
        r = subprocess.run(["pdfimages", "-list", path], capture_output=True, text=True)
    except OSError:
        return {}
    counts = {}
    if r.returncode == 0:
        for l in r.stdout.splitlines()[2:]:
            f = l.split()
            if f and f[0].isdigit():
                counts[int(f[0])] = counts.get(int(f[0]), 0) + 1
    return counts


def lines_pdf(path):
    r = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "pdftotext failed")
    counts = pdf_image_counts(path)
    out = []
    for pn, page in enumerate(r.stdout.split("\f"), 1):
        out += [("p.%d" % pn, l) for l in page.splitlines()]
        if counts.get(pn):
            out.append(("p.%d" % pn, "[p.%d 画像] %d 枚" % (pn, counts[pn])))
    return out


def lines_text(path):
    """(section, line) pairs; section = latest line that starts with '#'."""
    out, sec = [], TOP
    for l in open(path, encoding="utf-8", errors="replace").read().splitlines():
        if l.lstrip().startswith("#"):
            sec = l
        out.append((sec, l))
    return out


def read_items(path):
    """Non-empty normalised (section, line) pairs of a file."""
    ext = os.path.splitext(path)[1].lower()
    raw = {".docx": lines_docx, ".pptx": lines_pptx, ".xlsx": lines_xlsx, ".pdf": lines_pdf}.get(ext, lines_text)
    return [(norm(s), n) for s, n in ((s, norm(l)) for s, l in raw(path)) if n]


def read_lines(path):
    return [l for _, l in read_items(path)]


def diff(old, new):
    """Removed, changed (old -> new) and added items, in document order. Items are (section, line) pairs."""
    removed, changed, added = [], [], []
    sm = difflib.SequenceMatcher(None, [t for _, t in old], [t for _, t in new], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "delete":
            removed += old[i1:i2]
        elif op == "insert":
            added += new[j1:j2]
        elif op == "replace":
            a, b = old[i1:i2], new[j1:j2]
            for k in range(max(len(a), len(b))):
                if k < len(a) and k < len(b):
                    changed.append((a[k], b[k]))
                elif k < len(a):
                    removed.append(a[k])
                else:
                    added.append(b[k])
    return removed, changed, added


def clip(s, n=160):
    return s if len(s) <= n else s[:n - 1] + "…"


def around(a, b, ctx=40):
    """The part of a long changed line that differs, with some context on each side."""
    if len(a) <= 160 and len(b) <= 160:
        return a, b
    p = 0
    while p < min(len(a), len(b)) and a[p] == b[p]:
        p += 1
    q = 0
    while q < min(len(a), len(b)) - p and a[-1 - q] == b[-1 - q]:
        q += 1
    s = max(0, p - ctx)
    cut = lambda x: ("…" if s else "") + clip(x[s:len(x) - q + ctx], 200) + ("…" if len(x) - q + ctx < len(x) else "")
    return cut(a), cut(b)


def file_id(path):
    data = open(path, "rb").read()
    return hashlib.sha256(data).hexdigest(), len(data)


def render_pages(path, tmp, tag):
    """PNG page images (50 dpi) of a file, in page order. Office files go through soffice first."""
    d = os.path.join(tmp, tag)
    os.makedirs(d)
    pdf = path
    if os.path.splitext(path)[1].lower() != ".pdf":
        soffice = shutil.which("soffice") or "/opt/homebrew/bin/soffice"
        r = subprocess.run([soffice, "-env:UserInstallation=file://" + os.path.join(tmp, "lo"),
                            "--headless", "--convert-to", "pdf", "--outdir", d, path],
                           capture_output=True, text=True, timeout=300)
        pdf = os.path.join(d, os.path.splitext(os.path.basename(path))[0] + ".pdf")
        if r.returncode != 0 or not os.path.exists(pdf):
            raise RuntimeError("PDF への変換に失敗（%s）" % (r.stderr.strip() or r.stdout.strip() or "soffice"))
    r = subprocess.run(["pdftoppm", "-r", "50", "-png", pdf, os.path.join(d, "pg")], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("pdftoppm に失敗（%s）" % r.stderr.strip())
    pngs = [f for f in os.listdir(d) if f.startswith("pg-") and f.endswith(".png")]
    return [os.path.join(d, f) for f in sorted(pngs, key=lambda f: int(re.findall(r"\d+", f)[-1]))]


def page_changed(pa, pb):
    """True when more than 0.1% of pixels differ by more than 16 in any channel."""
    from PIL import Image, ImageChops
    a, b = Image.open(pa).convert("RGB"), Image.open(pb).convert("RGB")
    if a.size != b.size:
        return True
    r, g, bl = ImageChops.difference(a, b).split()
    hist = ImageChops.lighter(ImageChops.lighter(r, g), bl).histogram()
    return sum(hist[17:]) > a.size[0] * a.size[1] * 0.001


def visual_report(old_path, new_path):
    """(lines, ok) describing which pages look different; ok is False when the comparison could not run. Never raises."""
    ok = (".pdf", ".docx", ".pptx", ".xlsx")
    if not all(os.path.splitext(x)[1].lower() in ok for x in (old_path, new_path)):
        return ["見た目の比較は pdf・docx・pptx・xlsx だけ対応（比較できなかった）"], False
    try:
        with tempfile.TemporaryDirectory(prefix="vdiff-") as tmp:
            po, pn = render_pages(old_path, tmp, "old"), render_pages(new_path, tmp, "new")
            diffs = ["p.%d" % (i + 1) for i in range(min(len(po), len(pn))) if page_changed(po[i], pn[i])]
    except Exception as e:  # soffice, pdftoppm or Pillow missing, or the file does not render
        return ["見た目の比較に失敗：%s（soffice・pdftoppm・Pillow が要る）" % e], False
    out = ["見た目が変わったページ：" + "、".join(diffs)] if diffs else []
    if len(pn) > len(po):
        out.append("増えたページ：p.%d〜p.%d" % (len(po) + 1, len(pn)))
    if len(po) > len(pn):
        out.append("消えたページ：p.%d〜p.%d" % (len(pn) + 1, len(po)))
    return (out or ["見た目の変化なし（%d ページ）" % len(pn)]), True


def sha_prefix(v):
    if not re.fullmatch(r"[0-9a-fA-F]{8,}", v):
        raise argparse.ArgumentTypeError("16 進で 8 文字以上の prefix が要る：%s" % v)
    return v.lower()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--must", action="append", default=[], help="text the new version must contain")
    ap.add_argument("--must-not", action="append", default=[], help="text the new version must not contain")
    ap.add_argument("--must-in", action="append", default=[], metavar="SECTION::TEXT",
                    help="TEXT must appear in a section whose heading contains SECTION")
    ap.add_argument("--must-not-in", action="append", default=[], metavar="SECTION::TEXT",
                    help="TEXT must not appear in any section whose heading contains SECTION")
    ap.add_argument("--max-lines", type=int, default=0, help="lines to show per section on the console (0 = all)")
    ap.add_argument("--out", help="write the complete report to this file")
    ap.add_argument("--old-sha", type=sha_prefix, help="SHA-256 prefix OLD must start with")
    ap.add_argument("--new-sha", type=sha_prefix, help="SHA-256 prefix NEW must start with")
    ap.add_argument("--declared", action="append", default=[], help="section the fixer claims to have changed")
    ap.add_argument("--visual", action="store_true", help="compare rendered page images")
    a = ap.parse_args()
    try:
        (old_sha, old_size), (new_sha, new_size) = file_id(a.old), file_id(a.new)
    except Exception as e:
        print("読めなかった：%s" % e)
        return 2
    bad = [(n, p, s) for n, p, s in (("OLD", a.old_sha, old_sha), ("NEW", a.new_sha, new_sha)) if p and not s.startswith(p)]
    for n, p, s in bad:
        print("%s の SHA-256 が合わない：指定 %s ／ 実際 %s…（署名した版と別のファイル）" % (n, p, s[:16]))
    if bad:
        return 2
    try:
        old, new = read_items(a.old), read_items(a.new)
    except Exception as e:  # unreadable or unsupported file
        print("読めなかった：%s" % e)
        return 2
    removed, changed, added = diff(old, new)
    body = norm("\n".join(t for _, t in new))
    fails = ["「%s」が無い" % t for t in a.must if norm(t) not in body]
    fails += ["「%s」が残っている" % t for t in a.must_not if norm(t) in body]
    for spec, want in [(x, True) for x in a.must_in] + [(x, False) for x in a.must_not_in]:
        sec, sep, text = spec.partition("::")
        if not sep or not sec.strip() or not text.strip():
            print("--must-in / --must-not-in は「節::文言」の形で：%s" % spec)
            return 2
        # The name must open the heading (after any '#' marks) as a whole token, so "§3" selects
        # "# §3 Hours" but neither "# §30 Appendix" nor "# Appendix (see §3)".
        sec_re = re.compile(r"^[#\s]*%s(?![0-9A-Za-z])" % re.escape(norm(sec)))
        lines = [t for s, t in new if sec_re.search(s)]
        if not lines:
            fails.append("節「%s」が無い" % sec)
            continue
        hit = norm(text) in norm("\n".join(lines))
        if want and not hit:
            fails.append("節「%s」に「%s」が無い" % (sec, text))
        if not want and hit:
            fails.append("節「%s」に「%s」が残っている" % (sec, text))
    declared = [norm(t) for t in a.declared]
    outside = []  # (kind, section, line) not covered by --declared
    if declared:
        for kind, items in (("消えた", removed),
                            ("変わった", [(sb, "%s → %s" % (ta, tb)) for (_, ta), (sb, tb) in changed]),
                            ("増えた", added)):
            outside += [(kind, s, t) for s, t in items if not any(d in s for d in declared)]
    visual, visual_ok = visual_report(a.old, a.new) if a.visual else ([], True)

    def render(limit):
        out = ["OLD: %s  sha256=%s  %d バイト" % (os.path.basename(a.old), old_sha[:16], old_size),
               "NEW: %s  sha256=%s  %d バイト" % (os.path.basename(a.new), new_sha[:16], new_size),
               "**%s → %s の差分**（消えた %d 行・変わった %d 行・増えた %d 行。全 %d 行 → %d 行）" % (
                   os.path.basename(a.old), os.path.basename(a.new), len(removed), len(changed), len(added), len(old), len(new))]
        for title, items, fmt in (("消えた行", [t for _, t in removed], lambda x: "- " + clip(x)),
                                  ("変わった行", [(x, y) for (_, x), (_, y) in changed], lambda x: "- %s\n  → %s" % around(*x)),
                                  ("増えた行", [t for _, t in added], lambda x: "- " + clip(x))):
            if items:
                out.append("\n" + title)
                out += [fmt(x) for x in (items[:limit] if limit else items)]
                if limit and len(items) > limit:
                    out.append("（ほか %d 行は表示を省略。全文は --out で）" % (len(items) - limit))
        if visual:
            out += ["\n見た目の比較（--visual）"] + visual
        if declared:
            out.append("\n宣言外の変更（%d 件）" % len(outside))
            out += ["- [%s] %s：%s" % (k, s, clip(t, 200)) for k, s, t in outside]
        checks = len(a.must) + len(a.must_not) + len(a.must_in) + len(a.must_not_in)
        if checks:
            out.append("\n合否の確かめ（reviewer の物差し）：%d 件中 %s" % (
                checks, "全部通った" if not fails else "%d 件落ちた" % len(fails)))
            out += ["- 落ちた：" + f for f in fails]
        return out

    print("\n".join(render(a.max_lines)))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write("\n".join(render(0)) + "\n")
        print("\n全文を書き出した：%s" % os.path.abspath(a.out))
    if not visual_ok:
        print("見た目の比較ができなかったので止める（--visual を求められた版は、比較できるまで通さない）")
        return 2
    return 1 if fails else 3 if outside else 0


if __name__ == "__main__":
    sys.exit(main())
