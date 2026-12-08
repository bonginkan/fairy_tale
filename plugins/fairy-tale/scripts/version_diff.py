#!/usr/bin/env python3
"""Show what changed between two versions of a deliverable, and run the reviewer's pass/fail checks on the new one.

Weekly review 2026-12-07 (Mech Elon's theme): a fix replaces only the lines it targets, and every re-review request carries
the list of removed and changed lines produced by this script, so a reviewer on another model also sees lines that moved
without being asked to. A blocking finding may carry a one-line check written by the reviewer; the fixer runs those checks
here and does not send a version that fails one.

usage:
  version_diff.py OLD NEW [--must TEXT]... [--must-not TEXT]... [--must-in SECTION::TEXT]... [--must-not-in SECTION::TEXT]...
                  [--max-lines N] [--out PATH] [--old-sha PREFIX] [--new-sha PREFIX] [--declared SECTION]... [--visual]
  formats: .md .txt .csv .html .json (as text), .docx, .pptx, .xlsx, .pdf (pdftotext)
  lines are compared exactly: indentation, spacing, blank lines (text files) and character forms are changes too;
  link targets in docx / pptx / xlsx are compared even when the link text stays the same
  --old-sha / --new-sha: SHA-256 prefix (8+ hex) the file must start with; a mismatch exits 2 before diffing
  --max-lines: lines to show per section on the console (0 = all); --out writes the complete, untruncated report to a file
  SECTION: a heading / slide / sheet / page label that must open the heading as a whole token, after any '#' marks
           ("§3" selects "# §3 Hours", not "# §30 Appendix" or "# Appendix (see §3)"); page ranges as "p.3-p.7"
  --declared: section the fixer claims to have changed. A change counts as declared only when every section it touches,
              in the old and in the new version, is declared; anything else is listed as 宣言外. With --visual, a page whose
              image changed is declared only by its page label (p.N; N枚目 for pptx, counting hidden slides)
  xlsx: every cell's value, link, comment and formatting (fill, font, borders, alignment), row heights, column widths,
        sheet state, merges, print settings, conditional formats and validations are lines; cell lines sit in the section
        "sheet!A1", rows in "sheet!行7", columns in "sheet!列G", so --declared "sheet!F7" or "sheet!E5:F9" declares cells
        (and the heights of their rows and widths of their columns).
        A sheet whose XML changed while none of its lines did is listed as well
  docx: also run formatting (highlight, colour, bold, italic, underline, strike, size, face), paragraph style and
        alignment, tracked insertions and deletions, and page setup. pptx: also every shape's name, position, size,
        rotation and solid fill, and run formatting
  --visual: render both versions and compare page images (pdftoppm; soffice for docx/pptx/xlsx)
exit code: 0 = all checks passed (or none given), 1 = a check failed,
           2 = could not read a file, a SHA prefix did not match, an option was malformed, --visual could not compare,
               or --out could not be written,
           3 = no check failed but there is a change outside the declared sections
"""
import argparse, difflib, hashlib, os, pathlib, re, shutil, subprocess, sys, tempfile, unicodedata


def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


TOP = "(冒頭)"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def short_sha(data):
    return hashlib.sha256(data).hexdigest()[:16]


def label_ok(label):
    """A section label must name something: empty, blank or '#'-only labels would select every heading."""
    return bool(norm(label).strip("#").strip())


def label_re(label):
    """The label must open the heading (after any '#' marks) as a whole token, so "§3" selects "# §3 Hours"
    but neither "# §30 Appendix" nor "# Appendix (see §3)"."""
    return re.compile(r"^[#\s]*%s(?![0-9A-Za-z])" % re.escape(norm(label)))


PAGE_RANGE = re.compile(r"p\.(\d+)\s*[-~〜]\s*(?:p\.)?(\d+)")


CELL_REF = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)")


def column_index(letters):
    """1 for "A", 27 for "AA"."""
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def cell_range(ref):
    """(min_col, min_row, max_col, max_row) of "F7" or "E5:F9", or None."""
    ends = ref.split(":")
    if not 1 <= len(ends) <= 2:
        return None
    pts = [CELL_REF.fullmatch(e.upper()) for e in ends]
    if not all(pts):
        return None
    cols = [column_index(p.group(1)) for p in pts]
    rows = [int(p.group(2)) for p in pts]
    return min(cols), min(rows), max(cols), max(rows)


def covers_ref(lref, sref):
    """A cell reference or range ("E5:F9") selects the cells, rows (行N) and columns (列X) inside it."""
    if norm(lref) == norm(sref):
        return True
    box = cell_range(lref)
    if box is None:
        return False
    c1, r1, c2, r2 = box
    if sref.startswith("行") and sref[1:].isdigit():
        return r1 <= int(sref[1:]) <= r2
    if sref.startswith("列") and all(x.isalpha() for x in sref[1:].split(":")):  # every column of the span
        return all(c1 <= column_index(x) <= c2 for x in sref[1:].split(":"))
    one = cell_range(sref)
    return one is not None and c1 <= one[0] <= c2 and r1 <= one[1] <= r2


EXACT_SHEETS = []  # xlsx: the sheet names exactly as sections print them, longest first
RAW_SHEETS = {}  # xlsx: plain title → printed name, for titles that are printed quoted
SECTION_SHEET = {}  # xlsx: section → (printed sheet name, cell/row/column reference or None for sheet-wide lines)


def sheet_name(title):
    """The sheet name as sections print it: quoted like Excel ('Data!A1') when the title contains "!" or "！", starts
    with a quote or reads like a page label, so a section never means two things."""
    if "!" in norm(title) or norm(title).startswith("'") or re.fullmatch(r"p\.\d+", norm(title)) or PAGE_RANGE.fullmatch(norm(title)):
        return "'%s'" % title.replace("'", "''")
    return title


def is_ref(ref):
    return cell_range(ref) is not None or re.fullmatch(r"行\d+|列[A-Za-z]+(:[A-Za-z]+)?", ref) is not None


def one_sheet(text, names, exact):
    """With exact, the name equal to text; otherwise the only name equal to it once normalized; else None, so titles
    that differ only in spacing or character forms are never taken for one another."""
    if exact:
        if text not in names:
            return None
        return names[text] if isinstance(names, dict) else text
    loose = [k for k in names if norm(k) == norm(text)]
    if len(loose) != 1:
        return None
    return names[loose[0]] if isinstance(names, dict) else loose[0]


def xlsx_label(label):
    """(printed sheet name, reference or None) a --declared label names in a workbook, or None. A printed sheet name
    declares the sheet; "sheet!ref" (or "sheet！ref") declares cells, a row or a column; an unquoted title containing
    "!" declares that sheet when it does not read as a reference of another sheet. Exact names are tried before
    normalized ones, so a normalized match never wins over an exact one."""
    page = re.fullmatch(r"p\.\d+", norm(label)) or PAGE_RANGE.fullmatch(norm(label))
    seps = [i for i, ch in enumerate(label) if ch in "!！"][::-1]
    for exact in (True, False):
        t = one_sheet(label, EXACT_SHEETS, exact)
        if t is not None:
            return t, None
        for i in seps:
            ref = norm(label[i + 1:])
            t = one_sheet(label[:i], EXACT_SHEETS, exact) if is_ref(ref) else None
            if t is not None:
                return t, ref
        t = None if page else one_sheet(label, RAW_SHEETS, exact)  # page labels mean pages
        if t is not None:
            return t, None
    return None


def covers(labels, section):
    """True when one of the labels selects the section; "p.3-p.7" selects the pages p.3 to p.7; "sheet!E5:F9" selects
    the cells inside the range; in xlsx a sheet name selects that sheet only, and a label equal to a section
    ("sheet!行7", "sheet!列B:D") selects it."""
    if section in SECTION_SHEET:
        sheet, sref = SECTION_SHEET[section]
        for label in labels:
            got = xlsx_label(label)
            if got and got[0] == sheet and (got[1] is None or (sref is not None and covers_ref(got[1], sref))):
                return True
        return False
    page = re.fullmatch(r"p\.(\d+)", section)
    for label in labels:
        if EXACT_SHEETS and not page:
            if norm(label) == norm(section):
                return True
            continue
        m = PAGE_RANGE.fullmatch(norm(label))
        if m:
            if page and int(m.group(1)) <= int(page.group(1)) <= int(m.group(2)):
                return True
        elif label_re(label).search(section):
            return True
    return False


def docx_links(el, part):
    """'text → target' for each hyperlink and HYPERLINK field inside an element, so a link whose text stays the same
    but whose target changes still shows as a change."""
    out = []
    for h in el.iter(W + "hyperlink"):
        if any(a.tag.endswith("}Fallback") for a in h.iterancestors()):  # the same box is stored twice
            continue
        rid = h.get(R + "id")
        target = part.rels[rid].target_ref if rid and rid in part.rels else ""
        if h.get(W + "anchor"):
            target += "#" + h.get(W + "anchor")
        out.append("%s → %s" % ("".join(t.text or "" for t in h.iter(W + "t")), target))
    field = "".join(t.text or "" for t in el.iter(W + "instrText"))
    field += " ".join(f.get(W + "instr") or "" for f in el.iter(W + "fldSimple"))
    if "HYPERLINK" in field:
        out.append("(フィールド) " + field.strip())
    return out


def run_format(font, highlight=None):
    """Formatting set on a run (docx or pptx font), as short words; empty when the run only inherits."""
    parts = []
    if highlight:
        parts.append("蛍光=%s" % highlight)
    col = getattr(font, "color", None)
    kind = getattr(col, "type", None)
    if kind is not None:
        try:
            value = col.rgb if "RGB" in str(kind) else col.theme_color
        except (AttributeError, ValueError):  # a colour type without the value
            value = kind
        parts.append("字の色=%s" % (str(value),))
    for name, on in (("太字", font.bold), ("斜体", font.italic), ("下線", font.underline),
                     ("取消線", getattr(font, "strike", None))):
        if on is False:  # set off explicitly, against a style that turns it on
            parts.append("%s=なし" % name)
        elif on:
            parts.append(name if on is True else "%s=%s" % (name, on))
    if font.size is not None:
        parts.append("大きさ=%g" % font.size.pt)
    if font.name:
        parts.append("書体=%s" % font.name)
    return parts


def docx_format(p):
    """'[書式] 「text」 …' for runs with their own formatting, and the paragraph's style and alignment when set."""
    out = []
    style = p.style.name if p.style is not None else ""
    if (style and style not in ("Normal", "標準")) or p.alignment is not None:
        out.append("[段落] %s スタイル=%s 配置=%s" % (clip(p.text, 40), style, p.alignment))
    for r in p.runs:
        fmt = run_format(r.font, r.font.highlight_color)
        if fmt and r.text.strip():
            out.append("[書式] 「%s」 %s" % (clip(r.text, 60), " ".join(fmt)))
    return out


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
            out += [(sec, "[リンク] " + l) for l in docx_links(el, d.part)]
            out += [(sec, l) for l in docx_format(p)]
        elif el.tag.endswith("}tbl"):
            t = docx.table.Table(el, d)
            for ri, row in enumerate(t.rows, 1):
                cells = []
                for c in row.cells:
                    if not cells or cells[-1] != c.text:  # merged cells repeat their text
                        cells.append(c.text)
                tables.append((sec, "[表%d 行%d] %s" % (tn, ri, " | ".join(cells))))
                before = row._tr.xpath("./w:trPr/w:gridBefore/@w:val")
                col = int(before[0]) if before else 0  # grid columns the row leaves out at its start
                for tc in row._tr.tc_lst:
                    c = docx.table._Cell(tc, t)
                    tables += [(sec, "[表%d 行%d 列%d %s" % (tn, ri, col + 1, l[1:])) for cp in c.paragraphs
                               for l in docx_format(cp)]
                    col += tc.grid_span
                tables += [(sec, "[表%d 行%d リンク] %s" % (tn, ri, l)) for l in docx_links(row._tr, d.part)]
            tn += 1
    out += tables
    for si, s in enumerate(d.sections, 1):
        for label, parts in (("[ヘッダー]", (s.header, s.first_page_header, s.even_page_header)),
                             ("[フッター]", (s.footer, s.first_page_footer, s.even_page_footer))):
            for part in parts:
                if not part.is_linked_to_previous:
                    for p in part.paragraphs:
                        out.append((label, "%s %s" % (label, p.text)))
                        out += [(label, "%s リンク %s" % (label, l)) for l in docx_links(p._p, part.part)]
    for tx in d.element.body.iter(W + "txbxContent"):
        if any(a.tag.endswith("}Fallback") for a in tx.iterancestors()):  # the same box is stored twice
            continue
        out += [("[テキストボックス]", "[テキストボックス] " + "".join(t.text or "" for t in p.iter(W + "t")))
                for p in tx.iter(W + "p")]
    for kind, tag, text_tag in (("挿入", "ins", "t"), ("削除", "del", "delText")):
        for el in d.element.body.iter(W + tag):
            text = "".join(t.text or "" for t in el.iter(W + text_tag))
            if text:
                out.append(("[変更履歴]", "[変更履歴 %s] %s: %s" % (kind, el.get(W + "author", ""), text)))
    for si, s in enumerate(d.sections, 1):
        out.append(("[ページ設定]", "[ページ設定 %d] 向き=%s 用紙=%sx%s 余白=上%s下%s左%s右%s" % (
            si, s.orientation, s.page_width, s.page_height, s.top_margin, s.bottom_margin, s.left_margin, s.right_margin)))
    with zipfile.ZipFile(path) as z:
        if "word/comments.xml" in z.namelist():
            for c in ET.fromstring(z.read("word/comments.xml")).iter(W + "comment"):
                body = " ".join("".join(t.text or "" for t in p.iter(W + "t")) for p in c.iter(W + "p"))
                out.append(("[コメント]", "[コメント] %s: %s" % (c.get(W + "author", ""), body)))
    for el in d.element.body.iter():
        rid = el.get(R + "embed") or (el.get(R + "id") if el.tag.endswith("}imagedata") else None)
        if rid and rid in d.part.rels and d.part.rels[rid].reltype.endswith("/image"):
            blob = d.part.rels[rid].target_part.blob
            out.append(("[画像]", "[画像] %s %dバイト" % (short_sha(blob), len(blob))))
    return out


def pptx_links(sh):
    """'text → address' for the shape's click link and the links on its text runs (table cells included)."""
    out = []
    try:
        address = sh.click_action.hyperlink.address
    except Exception:  # shapes without a click action
        address = None
    if address:
        out.append("(図形) → %s" % address)
    frames = [sh.text_frame] if sh.has_text_frame else []
    if getattr(sh, "has_table", False) and sh.has_table:
        frames += [c.text_frame for row in sh.table.rows for c in row.cells]
    for tf in frames:
        out += ["%s → %s" % (r.text, r.hyperlink.address) for p in tf.paragraphs for r in p.runs if r.hyperlink.address]
    return out


def pptx_shapes(shapes, si, out):
    for sh in shapes:
        if sh.shape_type == 6:  # group: its own position, then the members in the group's coordinates
            out.append(("%d枚目" % si, "[%d枚目 図形] %s 位置=%s,%s,%s,%s 回転=%s グループ" % (
                si, sh.name, sh.left, sh.top, sh.width, sh.height, getattr(sh, "rotation", 0))))
            pptx_shapes(sh.shapes, si, out)
            continue
        if sh.has_text_frame:
            out += [("%d枚目" % si, "[%d枚目] %s" % (si, p)) for p in sh.text_frame.text.splitlines()]
        out += [("%d枚目" % si, "[%d枚目 リンク] %s" % (si, l)) for l in pptx_links(sh)]
        pos = "%s,%s,%s,%s" % (sh.left, sh.top, sh.width, sh.height)
        fill = ""
        try:
            if sh.fill.type == 1:  # solid
                fill = " 塗り=%s" % (str(sh.fill.fore_color.rgb if sh.fill.fore_color.type == 1 else sh.fill.fore_color.theme_color),)
        except Exception:  # noqa: BLE001  (shapes without a fill: pictures, connectors, graphic frames)
            pass
        out.append(("%d枚目" % si, "[%d枚目 図形] %s 位置=%s 回転=%s%s" % (si, sh.name, pos, getattr(sh, "rotation", 0), fill)))
        frames = [("%d枚目 書式" % si, sh.text_frame)] if sh.has_text_frame else []
        if getattr(sh, "has_table", False) and sh.has_table:
            for row in sh.table.rows:
                out.append(("%d枚目" % si, "[%d枚目 表] %s" % (si, " | ".join(c.text for c in row.cells))))
            frames += [("%d枚目 %s 行%d 列%d 書式" % (si, sh.name, ri, ci), c.text_frame)
                       for ri, row in enumerate(sh.table.rows, 1) for ci, c in enumerate(row.cells, 1)]
        for tag, tf in frames:
            for para in tf.paragraphs:
                for r in para.runs:
                    fmt = run_format(r.font)
                    if fmt and r.text.strip():
                        out.append(("%d枚目" % si, "[%s] 「%s」 %s" % (tag, clip(r.text, 60), " ".join(fmt))))
        if sh.shape_type == 13 or sh.__class__.__name__ in ("Picture", "PlaceholderPicture"):
            try:
                out.append(("%d枚目" % si, "[%d枚目 画像] %s %s" % (si, sh.name, short_sha(sh.image.blob))))
            except Exception:  # linked picture without embedded bytes
                out.append(("%d枚目" % si, "[%d枚目 画像] %s (埋め込みなし)" % (si, sh.name)))


def lines_pptx(path):
    import pptx
    out = []
    for si, slide in enumerate(pptx.Presentation(path).slides, 1):
        pptx_shapes(slide.shapes, si, out)
        if slide.has_notes_slide:
            out += [("%d枚目" % si, "[%d枚目 ノート] %s" % (si, p)) for p in slide.notes_slide.notes_text_frame.text.splitlines()]
    return out


def xlsx_color(c):
    """A colour as text, or None for the default (no colour, automatic, system index 64)."""
    if c is None:
        return None
    t = getattr(c, "type", None)
    if t == "rgb":
        v = c.rgb if isinstance(c.rgb, str) else None
        return None if not v or v in ("00000000", "FF000000") else v[-6:]
    if t == "theme":
        return "theme%d%s" % (c.theme, "%+.2f" % c.tint if c.tint else "")
    if t == "indexed":
        return None if c.indexed in (64, None) else "idx%d" % c.indexed
    return None


def gradient_text(f):
    """A gradient fill: kind, angle or focus box, and each stop's position and colour."""
    shape = "角度=%g" % float(f.degree or 0) if (f.type or "linear") == "linear" else "中心=%g,%g,%g,%g" % (
        float(f.left or 0), float(f.right or 0), float(f.top or 0), float(f.bottom or 0))
    stops = ",".join("%g:%s" % (float(st.position or 0), xlsx_color(st.color) or "既定") for st in f.stop)
    return "グラデーション:%s %s %s" % (f.type or "linear", shape, stops)


def xlsx_style(c, base_font):
    """The cell's formatting that differs from an untouched cell: fill, font, borders, alignment, number format."""
    parts = []
    f = c.fill
    if f is not None and hasattr(f, "stop"):  # GradientFill
        if f.stop:
            parts.append("塗り=" + gradient_text(f))
    elif f is not None and f.fill_type:
        col = xlsx_color(f.fgColor) or xlsx_color(f.start_color)
        parts.append("塗り=%s%s" % ("" if f.fill_type == "solid" else f.fill_type + ":", col or "既定"))
    ft = c.font
    if ft is not None:
        col = xlsx_color(ft.color)
        if col and col not in ("theme1",):
            parts.append("字の色=%s" % col)
        parts += [n for n, on in (("太字", ft.b), ("斜体", ft.i), ("取消線", ft.strike)) if on]
        if ft.u:
            parts.append("下線=%s" % ft.u)
        if ft.vertAlign in ("superscript", "subscript"):
            parts.append("上付き" if ft.vertAlign == "superscript" else "下付き")
        if ft.sz is not None and base_font[1] is not None and float(ft.sz) != float(base_font[1]):
            parts.append("字の大きさ=%g" % float(ft.sz))
        if ft.name and base_font[0] and ft.name != base_font[0]:
            parts.append("書体=%s" % ft.name)
    b = c.border
    if b is not None:
        sides = ["%s:%s%s" % (n, getattr(b, k).style, "(%s)" % xlsx_color(getattr(b, k).color)
                                if xlsx_color(getattr(b, k).color) else "")
                 for n, k in (("左", "left"), ("右", "right"), ("上", "top"), ("下", "bottom"), ("斜め", "diagonal"))
                 if getattr(b, k, None) is not None and getattr(b, k).style]
        if sides:
            parts.append("罫線=" + ",".join(sides))
        if b.diagonal is not None and b.diagonal.style:
            parts.append("斜めの向き=%s" % ("+".join(n for n, on in (("右上がり", b.diagonalUp), ("右下がり", b.diagonalDown))
                                              if on) or "なし"))
    al = c.alignment
    if al is not None:
        if al.wrap_text:
            parts.append("折り返し")
        if al.horizontal and al.horizontal != "general":
            parts.append("横=%s" % al.horizontal)
        if al.vertical and al.vertical != "bottom":
            parts.append("縦=%s" % al.vertical)
        if al.indent:
            parts.append("字下げ=%g" % al.indent)
        if al.textRotation:
            parts.append("回転=%s" % al.textRotation)
        if al.shrink_to_fit:
            parts.append("縮小")
    if (c.value is None or not str(c.value).strip()) and c.number_format != "General":
        parts.append("fmt=%s" % c.number_format)
    return parts


def xlsx_cf_rule(r):
    """A conditional-format rule with its condition and the format it applies, so a changed threshold is a change."""
    bits = [str(r.type)]
    if r.operator:
        bits.append("op=%s" % r.operator)
    if r.formula:
        bits.append("式=%s" % ";".join(str(x) for x in r.formula))
    if r.text:
        bits.append("文字=%s" % r.text)
    for name in ("colorScale", "dataBar", "iconSet"):
        part = getattr(r, name, None)
        if part is not None:
            vals = ",".join("%s:%s" % (v.type, v.val) for v in (part.cfvo or []))
            cols = ",".join(xlsx_color(c) or "既定" for c in (getattr(part, "color", None) or []))
            bits.append("%s=%s%s" % (name, vals, " 色=" + cols if cols else ""))
    dxf = r.dxf
    if dxf is not None:
        if dxf.fill is not None and hasattr(dxf.fill, "stop"):  # GradientFill
            bits.append("塗り=" + gradient_text(dxf.fill))
        elif dxf.fill is not None:
            bits.append("塗り=%s" % (xlsx_color(dxf.fill.bgColor) or xlsx_color(dxf.fill.fgColor) or "既定"))
        if dxf.font is not None and xlsx_color(dxf.font.color):
            bits.append("字の色=%s" % xlsx_color(dxf.font.color))
    if r.stopIfTrue:
        bits.append("ここで止める")
    return " ".join(bits)


# Worksheet XML elements whose content the lines above compare. A change in any other element (drawings, tables,
# protection, filters, extensions) is not visible in the lines.
XLSX_COMPARED = {"sheetPr", "dimension", "sheetViews", "cols", "sheetData", "mergeCells", "conditionalFormatting",
                 "dataValidations", "hyperlinks", "printOptions", "pageMargins", "pageSetup", "headerFooter",
                 "rowBreaks", "colBreaks"}


def xlsx_element_lines(sheet, element, text):
    """True when the line text is one the reader builds from this worksheet XML element."""
    m = re.match(r"\[%s!([^\]]*)\]" % re.escape(sheet), text)
    if not m:
        return False
    tag = m.group(1)
    cell = CELL_REF.match(tag)
    kind = tag.split(" ")[1] if cell and " " in tag else ("値" if cell else tag.split(" ")[0])
    if element.startswith("sheetData:行"):
        return tag == element[len("sheetData:"):]
    if element.startswith("sheetData:"):
        return bool(cell) and tag.split(" ")[0] == element[len("sheetData:"):] and kind in ("値", "書式", "リンク", "コメント")
    if element in ("sheetData", "dimension"):
        return bool(cell) and kind in ("値", "書式") or tag.startswith("行")
    return {"cols": tag.startswith("列"), "mergeCells": tag == "結合", "conditionalFormatting": tag == "条件付き書式",
            "dataValidations": tag == "入力規則", "hyperlinks": bool(cell) and kind == "リンク",
            "printOptions": tag == "印刷", "pageSetup": tag == "印刷", "sheetPr": tag == "印刷",
            "pageMargins": tag == "余白", "headerFooter": tag.startswith("ヘッダー・フッター"),
            "rowBreaks": tag == "改ページ", "colBreaks": tag == "改ページ", "sheetViews": tag == "枠の固定"}.get(element, False)


def xlsx_titles(path):
    """The sheet titles listed in the workbook."""
    import zipfile
    from xml.etree import ElementTree as ET
    with zipfile.ZipFile(path) as z:
        try:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
        except KeyError:
            return []
    return [el.get("name") for el in wb.iter() if el.tag.endswith("}sheet") and el.get("name")]


def xlsx_style_table(z):
    """For each cell style index, the serialized cell format with its font, fill, border and number format inlined,
    so a renumbered style compares equal and a changed one does not."""
    from xml.etree import ElementTree as ET
    try:
        st = ET.fromstring(z.read("xl/styles.xml"))
    except KeyError:
        return []
    def kids(name):
        el = next((e for e in st if e.tag.endswith("}" + name)), None)
        return list(el) if el is not None else []
    fonts, fills, borders = kids("fonts"), kids("fills"), kids("borders")
    fmts = {e.get("numFmtId"): e.get("formatCode") for e in kids("numFmts")}
    out = []
    for xf in kids("cellXfs"):
        own = ET.fromstring(ET.tostring(xf))
        for key in ("fontId", "fillId", "borderId", "numFmtId"):  # inlined below by what they point to
            own.attrib.pop(key, None)
        parts = [ET.tostring(own)]
        for lst, key in ((fonts, "fontId"), (fills, "fillId"), (borders, "borderId")):
            i = int(xf.get(key) or 0)
            parts.append(ET.tostring(lst[i]) if i < len(lst) else b"")
        parts.append((fmts.get(xf.get("numFmtId")) or xf.get("numFmtId") or "").encode())
        out.append(b"|".join(parts))
    return out


def xml_children(data, styles=()):
    """{local element name: SHA-256 of its serialized occurrences} for the root's children. sheetData also gets one
    key per cell ("sheetData:A1", its style index replaced by the format it points to) and per row that carries
    settings of its own ("sheetData:行7"), so a change in one cell is not explained by a changed line of another."""
    from xml.etree import ElementTree as ET
    groups = {}
    for ch in ET.fromstring(data):
        name = ch.tag.rpartition("}")[2]
        if name != "sheetData":  # sheetData is compared per cell and per row below
            groups.setdefault(name, []).append(ET.tostring(ch))
            continue
        def style(i):
            i = int(i or 0)
            return styles[i] if i < len(styles) else str(i).encode()
        for row in ch:
            attrs = sorted((k, style(v) if k == "s" else v) for k, v in row.attrib.items()
                           if k not in ("r", "spans") and not k.endswith("}dyDescent"))
            if attrs:
                groups.setdefault("sheetData:行%s" % row.get("r"), []).append(repr(attrs).encode())
            for c in row:
                c = ET.fromstring(ET.tostring(c))
                s = c.attrib.pop("s", None)
                groups.setdefault("sheetData:%s" % c.get("r"), []).append(ET.tostring(c) + b"|" + style(s))
    return {k: hashlib.sha256(b"".join(v)).hexdigest() for k, v in groups.items()}


def xlsx_sheet_parts(path):
    """{sheet title: SHA-256 of its worksheet XML}, plus the other parts under their own names. The cell lines cover
    what openpyxl reads; a sheet whose XML changed while none of its lines did shows something openpyxl does not
    model (a drawing anchor, a rewritten file), so it is listed instead of passing unseen."""
    import zipfile
    from xml.etree import ElementTree as ET
    out = {}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                tgt = r.get("Target") or ""
                rels[r.get("Id")] = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
        styles = xlsx_style_table(z)
        sheet_of = {}
        if "xl/workbook.xml" in names:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            for el in wb.iter():
                if el.tag.endswith("}sheet"):
                    rid = next((v for k, v in el.attrib.items() if k.endswith("}id")), None)
                    if rid in rels:
                        sheet_of[rels[rid]] = el.get("name")
        for n in sorted(names):
            if n.endswith("/") or n.startswith("docProps/") or n in ("xl/sharedStrings.xml", "xl/calcChain.xml"):
                continue
            data = z.read(n)
            if n in sheet_of:
                try:
                    out[sheet_of[n]] = xml_children(data, styles)
                    continue
                except Exception:  # noqa: BLE001  (unparsable XML: compare the whole part)
                    pass
            out[sheet_of.get(n, n)] = {"": hashlib.sha256(data).hexdigest()}
    return out


def lines_xlsx(path):
    """(section, line) pairs. Cell lines use the section "sheet!A1", so --declared "sheet!F7" or "sheet!E5:F9"
    selects cells; row and column lines use "sheet!行7" / "sheet!列G"; sheet-wide lines use the sheet title."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=False)
    try:
        f0 = wb._fonts[0]
        base_font = (f0.name, f0.sz)
    except Exception:  # noqa: BLE001  (no default font recorded)
        base_font = (None, None)
    out = []
    for ws in wb.worksheets:
        t = sheet_name(ws.title)
        first = len(out)
        out.append((t, "[シート] %s state=%s" % (t, "visible" if ws.sheet_state == "visible" else ws.sheet_state)))
        out += [(t, "[%s!結合] %s" % (t, r)) for r in sorted(str(r) for r in ws.merged_cells.ranges)]
        ps = ws.page_setup
        fit = getattr(ws.sheet_properties.pageSetUpPr, "fitToPage", None) if ws.sheet_properties.pageSetUpPr else None
        out.append((t, "[%s!印刷] 範囲=%s 見出し行=%s 見出し列=%s 向き=%s 用紙=%s 倍率=%s ページに合わせる=%s 横%s×縦%s" % (
            t, ws.print_area, ws.print_title_rows, ws.print_title_cols, ps.orientation, ps.paperSize, ps.scale, fit,
            ps.fitToWidth, ps.fitToHeight)))
        if ws.row_breaks.brk or ws.col_breaks.brk:
            out.append((t, "[%s!改ページ] 行=%s 列=%s" % (t, [b.id for b in ws.row_breaks.brk], [b.id for b in ws.col_breaks.brk])))
        if ws.freeze_panes:
            out.append((t, "[%s!枠の固定] %s" % (t, ws.freeze_panes)))
        for cf in ws.conditional_formatting:
            out += [(t, "[%s!条件付き書式] %s %s" % (t, cf.sqref, xlsx_cf_rule(r))) for r in cf.rules]
        pm = ws.page_margins
        out.append((t, "[%s!余白] 上%s 下%s 左%s 右%s ヘッダー%s フッター%s" % (
            t, pm.top, pm.bottom, pm.left, pm.right, pm.header, pm.footer)))
        hf = ws.HeaderFooter
        for name in ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"):
            part = getattr(hf, name, None)
            text = " | ".join(x for x in (getattr(getattr(part, k, None), "text", None) for k in ("left", "center", "right"))
                              if x) if part is not None else ""
            if text:
                out.append((t, "[%s!ヘッダー・フッター %s] %s" % (t, name, text)))
        for dv in ws.data_validations.dataValidation:
            out.append((t, "[%s!入力規則] %s %s op=%s 値=%s～%s 空欄可=%s 一覧=%s エラー=%s:%s" % (
                t, dv.sqref, dv.type, dv.operator, dv.formula1, dv.formula2, dv.allow_blank,
                not dv.showDropDown, dv.errorTitle, dv.error)))
        for idx in sorted(ws.row_dimensions):
            rd = ws.row_dimensions[idx]
            if rd.height is not None or rd.hidden:
                out.append(("%s!行%d" % (t, idx), "[%s!行%d] 高さ=%s%s" % (t, idx, rd.height, " 非表示" if rd.hidden else "")))
        for key in sorted(ws.column_dimensions, key=lambda k: (len(k), k)):
            cd = ws.column_dimensions[key]
            if cd.customWidth or cd.hidden:
                span = "%s-%s" % (openpyxl.utils.get_column_letter(cd.min), openpyxl.utils.get_column_letter(cd.max)) \
                    if cd.min and cd.max and cd.min != cd.max else key
                out.append(("%s!列%s" % (t, span.replace("-", ":")), "[%s!列%s] 幅=%s%s" % (
                    t, span, cd.width, " 非表示" if cd.hidden else "")))
        for row in ws.iter_rows():
            for c in row:
                sec = "%s!%s" % (t, c.coordinate)
                if c.value is not None and str(c.value).strip():
                    fmt = "" if c.number_format == "General" else " fmt=%s" % c.number_format
                    out.append((sec, "[%s!%s] %s%s" % (t, c.coordinate, c.value, fmt)))
                style = xlsx_style(c, base_font)
                if style:
                    out.append((sec, "[%s!%s 書式] %s" % (t, c.coordinate, " ".join(style))))
                if getattr(c, "comment", None) is not None and c.comment.text:
                    out.append((sec, "[%s!%s コメント] %s" % (t, c.coordinate, c.comment.text)))
                link = getattr(c, "hyperlink", None)
                if link is not None:
                    target = (link.target or "") + ("#" + link.location if link.location else "")
                    out.append((sec, "[%s!%s リンク] %s" % (t, c.coordinate, target)))
        for sec, _ in out[first:]:
            SECTION_SHEET[sec] = (t, None if sec == t else sec[len(t) + 1:])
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


CONTAINER = re.compile(r"^(?:[ \t]*(?:>|(?:[-*+]|\d{1,9}[.)])(?=[ \t]|$)))*[ \t]*")  # quote and list-item markers
QUOTES = re.compile(r"^(?:[ \t]*>)*")
FENCE = re.compile(r"(`{3,}|~{3,})")
CLOSE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")
HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")


def lines_text(path):
    """(section, line) pairs; section = latest heading line ('#' to '######' followed by a space). Lines inside a
    fenced code block (``` or ~~~, also one opened inside a list item or a quote) are never headings, so a '#'
    comment in a code example cannot open a section."""
    out, sec, fence, depth = [], TOP, None, 0
    for l in open(path, encoding="utf-8", errors="replace").read().splitlines():
        if fence:  # only a bare fence at the opener's quote depth closes it; "- ```" or "> ```" inside is code
            q = QUOTES.match(l)
            m = CLOSE.match(l[q.end():])
            if q.group().count(">") == depth and m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            out.append((sec, l))
            continue
        c = CONTAINER.match(l)
        m = FENCE.match(l[c.end():])
        if m:  # the quote depth counts every '>' in front of the opener, also after a list marker ("- > ```")
            fence, depth = m.group(1), c.group().count(">")
        elif HEADING.match(l):
            sec = l
        out.append((sec, l))
    return out


def read_items(path):
    """(section, line) pairs of a file. Sections are normalised for matching labels; lines keep their exact text, so
    indentation, spacing and character forms count as changes. Text files keep their blank lines (they end paragraphs
    and lists); in the other formats a blank line carries nothing the page images do not show."""
    ext = os.path.splitext(path)[1].lower()
    raw = {".docx": lines_docx, ".pptx": lines_pptx, ".xlsx": lines_xlsx, ".pdf": lines_pdf}.get(ext)
    if raw is None:
        return [(norm(s), l) for s, l in lines_text(path)]
    if ext == ".xlsx":  # sheet names are kept as written: two titles may differ only in spacing
        return [(s, l) for s, l in raw(path) if l.strip()]
    return [(norm(s), l) for s, l in raw(path) if l.strip()]


def read_lines(path):
    return [l for _, l in read_items(path)]


def diff(old, new):
    """Removed, changed (old -> new), added and section-shifted items, in document order. Items are (section, line)
    pairs; changed items pair the old item with the new one, so a change is attributed to its sections on both sides.
    Shifted items are (old section, new section, line) for an unchanged line that now sits under another heading, as
    after a heading is renamed, inserted or removed."""
    removed, changed, added, shifted = [], [], [], []
    sm = difflib.SequenceMatcher(None, [t for _, t in old], [t for _, t in new], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            shifted += [(s, ns, t) for (s, t), (ns, _) in zip(old[i1:i2], new[j1:j2]) if s != ns]
            continue
        a, b = old[i1:i2], new[j1:j2]
        free = list(range(len(b)))
        pair = {}
        for k, (_, t) in enumerate(a):  # a labelled line ("[sheet!A1 書式] …") pairs only with the same label
            key = line_key(t)
            hit = next((j for j in free if line_key(b[j][1]) == key), None)
            if hit is not None:
                pair[k] = hit
                free.remove(hit)
        for k, j in pair.items():
            changed.append((a[k], b[j]))
        removed += [a[k] for k in range(len(a)) if k not in pair]
        added += [b[j] for j in free]
    for item in list(removed):  # the matcher may split one labelled change into a delete and an insert
        key = line_key(item[1])
        hit = next((x for x in added if key is not None and line_key(x[1]) == key), None)
        if hit is not None:
            removed.remove(item)
            added.remove(hit)
            changed.append((item, hit))
    return removed, changed, added, shifted


LINE_KEY = re.compile(r"^\[([^\]]+)\](?=\s)")


def line_key(text):
    """The label a reader gives its line ("sheet!A1 書式", "3枚目 図形 Title 1"), or None for plain text lines."""
    m = LINE_KEY.match(text)
    if not m:
        return None
    key = m.group(1)
    rest = text[m.end():].lstrip()
    if "!" not in key and (key.endswith(("図形", "書式")) or key == "段落"):  # docx/pptx: one line per shape or run
        key += " " + rest.split(" 位置=")[0].split("」")[0]
    return key


def clip(s, n=160):
    return s if len(s) <= n else s[:n - 1] + "…"


def show_line(s, full):
    """A line for the report: the whole of it in the full report, clipped on the console."""
    return "（空行）" if not s.strip() else s if full else clip(s)


def show_pair(a, b, full):
    """A changed line, old -> new. A change that only touches spacing or character forms is quoted so it can be seen."""
    if norm(a) == norm(b):
        return "- 「%s」\n  → 「%s」（空白・字下げ・字形だけの変更）" % (a, b)
    return "- %s\n  → %s" % ((a, b) if full else around(a, b))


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


def find_soffice():
    """LibreOffice's converter: on PATH, or in its default install location on macOS / Windows."""
    for c in (shutil.which("soffice"), shutil.which("libreoffice"),
              "/Applications/LibreOffice.app/Contents/MacOS/soffice",
              os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "LibreOffice", "program", "soffice.exe")):
        if c and os.path.isfile(c):
            return c
    raise RuntimeError("soffice（LibreOffice）が見つからない")


def render_pages(path, tmp, tag):
    """PNG page images (50 dpi) of a file, in page order. Office files go through soffice first."""
    d = os.path.join(tmp, tag)
    os.makedirs(d)
    pdf = path
    if os.path.splitext(path)[1].lower() != ".pdf":
        r = subprocess.run([find_soffice(), "-env:UserInstallation=" + pathlib.Path(tmp, "lo").resolve().as_uri(),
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
    """True when any pixel differs by more than 16 in any channel. Rendering is deterministic, so the same content gives
    the same pixels; a share-of-the-page threshold would hide a one-word or one-icon change."""
    from PIL import Image, ImageChops
    a, b = Image.open(pa).convert("RGB"), Image.open(pb).convert("RGB")
    if a.size != b.size:
        return True
    r, g, bl = ImageChops.difference(a, b).split()
    hist = ImageChops.lighter(ImageChops.lighter(r, g), bl).histogram()
    return sum(hist[17:]) > 0


def page_labels(path, count):
    """The label of each rendered page: "p.N", or "N枚目" for slides. soffice does not export hidden slides, so
    page i of a deck is the i-th visible slide, whose number is what the deck and the declaration use."""
    if os.path.splitext(path)[1].lower() != ".pptx":
        return ["p.%d" % (i + 1) for i in range(count)]
    import pptx
    shown = [n for n, sl in enumerate(pptx.Presentation(path).slides, 1) if sl._element.get("show") not in ("0", "false")]
    if len(shown) != count:
        raise RuntimeError("表示するスライド %d 枚と描いたページ %d 枚が合わない" % (len(shown), count))
    return ["%d枚目" % n for n in shown]


def visual_report(old_path, new_path):
    """(lines, ok, pages): which pages look different; ok is False when the comparison could not run; pages are
    (kind, page number) for each changed, added and removed page. Never raises."""
    ok = (".pdf", ".docx", ".pptx", ".xlsx")
    if not all(os.path.splitext(x)[1].lower() in ok for x in (old_path, new_path)):
        return ["見た目の比較は pdf・docx・pptx・xlsx だけ対応（比較できなかった）"], False, []
    try:
        with tempfile.TemporaryDirectory(prefix="vdiff-") as tmp:
            po, pn = render_pages(old_path, tmp, "old"), render_pages(new_path, tmp, "new")
            diffs = [i for i in range(min(len(po), len(pn))) if page_changed(po[i], pn[i])]
            so, sn = page_labels(old_path, len(po)), page_labels(new_path, len(pn))
    except Exception as e:  # soffice, pdftoppm or Pillow missing, or the file does not render
        return ["見た目の比較に失敗：%s（soffice・pdftoppm・Pillow が要る）" % e], False, []
    pages = [("見た目が変わった", sorted({so[i], sn[i]})) for i in diffs]
    pages += [("増えたページ", [sn[i]]) for i in range(len(po), len(pn))]
    pages += [("消えたページ", [so[i]]) for i in range(len(pn), len(po))]
    titles = (("見た目が変わった", "見た目が変わったページ"), ("増えたページ", "増えたページ"), ("消えたページ", "消えたページ"))
    out = ["%s：%s" % (t, "、".join(" / ".join(l) for kk, l in pages if kk == k))
           for k, t in titles if any(kk == k for kk, _ in pages)]
    return (out or ["見た目の変化なし（%d ページ）" % len(pn)]), True, pages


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
                    help="TEXT must appear in a section whose heading SECTION opens as a whole token "
                         "(§3 selects '§3 Hours', not '§30' or 'Appendix (see §3)')")
    ap.add_argument("--must-not-in", action="append", default=[], metavar="SECTION::TEXT",
                    help="TEXT must not appear in any section whose heading SECTION opens as a whole token")
    ap.add_argument("--max-lines", type=int, default=0, help="lines to show per section on the console (0 = all)")
    ap.add_argument("--out", help="write the complete, untruncated report to this file")
    ap.add_argument("--old-sha", type=sha_prefix, help="SHA-256 prefix OLD must start with")
    ap.add_argument("--new-sha", type=sha_prefix, help="SHA-256 prefix NEW must start with")
    ap.add_argument("--declared", action="append", default=[], metavar="SECTION",
                    help="section the fixer claims to have changed; the label opens the heading as a whole token "
                         "(p.N or a range p.N-p.M for pages)")
    ap.add_argument("--visual", action="store_true", help="compare rendered page images")
    a = ap.parse_args()
    blank = [d for d in a.declared if not label_ok(d)]
    if blank:
        print("--declared に節の名前が無い：%s（空・空白・'#' だけの宣言は全部の節を覆うので受け付けない）"
              % "、".join(repr(d) for d in blank))
        return 2
    out_path = os.path.join(os.path.realpath(os.path.dirname(a.out) or "."), os.path.basename(a.out)) if a.out else None
    if a.out and os.path.exists(a.out):
        same = [n for n, p in (("OLD", a.old), ("NEW", a.new)) if os.path.exists(p) and os.path.samefile(a.out, p)]
        if same:
            print("--out が %s と同じファイルを指している：%s（書き出すと比べる版が消えるので止める）" % ("・".join(same), a.out))
            return 2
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
    removed, changed, added, shifted = diff(old, new)
    if all(os.path.splitext(x)[1].lower() == ".xlsx" for x in (a.old, a.new)):
        titles = {t for x in (a.old, a.new) for t in xlsx_titles(x)}
        EXACT_SHEETS[:] = sorted({sheet_name(t) for t in titles}, key=len, reverse=True)
        RAW_SHEETS.update({t: sheet_name(t) for t in titles if sheet_name(t) != t})
    body = norm("\n".join(t for _, t in new))
    fails = ["「%s」が無い" % t for t in a.must if norm(t) not in body]
    fails += ["「%s」が残っている" % t for t in a.must_not if norm(t) in body]
    for spec, want in [(x, True) for x in a.must_in] + [(x, False) for x in a.must_not_in]:
        sec, sep, text = spec.partition("::")
        if not sep or not label_ok(sec) or not text.strip():
            print("--must-in / --must-not-in は「節::文言」の形で：%s" % spec)
            return 2
        lines = [t for s, t in new if covers([sec], s)]
        if not lines:
            fails.append("節「%s」が無い" % sec)
            continue
        hit = norm(text) in norm("\n".join(lines))
        if want and not hit:
            fails.append("節「%s」に「%s」が無い" % (sec, text))
        if not want and hit:
            fails.append("節「%s」に「%s」が残っている" % (sec, text))
    visual, visual_ok, pages = visual_report(a.old, a.new) if a.visual else ([], True, [])
    declared = a.declared
    outside = []  # (kind, undeclared sections, line); a change is declared only when every section it touches is declared

    def flag(kind, sections, text):
        bad = [s for s in dict.fromkeys(sections) if not covers(declared, s)]
        if bad:
            outside.append((kind, "、".join(bad), text))

    if declared:
        for s, t in removed:
            flag("消えた", (s,), t)
        for (sa, ta), (sb, tb) in changed:
            flag("変わった", (sa, sb), "%s → %s" % (ta, tb))
        for s, t in added:
            flag("増えた", (s,), t)
        for s, ns, t in shifted:
            flag("節が変わった", (s, ns), "%s（%s → %s）" % (t, s, ns))
        for kind, labels in pages:  # a page image is declared only by its page label, in the old and the new version
            flag("見た目", labels, kind)
    xml_parts = []  # (sheet or part name, explained by a changed line)
    if all(os.path.splitext(x)[1].lower() == ".xlsx" for x in (a.old, a.new)):
        po, pn = xlsx_sheet_parts(a.old), xlsx_sheet_parts(a.new)
        sheets = {SECTION_SHEET[s][0] for s, _ in old + new if s in SECTION_SHEET}
        changed_texts = [t for _, t in removed + added] + [t for pr in changed for _, t in pr]
        for name in sorted(set(po) | set(pn)):
            eo, en = po.get(name, {}), pn.get(name, {})
            if eo == en:
                continue
            elems = sorted(k for k in set(eo) | set(en) if eo.get(k) != en.get(k))
            sheet = sheet_name(name) in sheets
            unread = [k for k in elems if k.partition(":")[0] not in XLSX_COMPARED]
            read_only_xml = [k for k in elems if k.partition(":")[0] in XLSX_COMPARED
                             and not any(xlsx_element_lines(sheet_name(name), k, t) for t in changed_texts)]
            xml_parts.append((name, sheet, elems, unread, read_only_xml))
            if sheet and declared and unread:
                outside.append(("XML だけ変わった", name, "行では比べない要素が変わった：%s" % ", ".join(unread)))
            if sheet and declared and read_only_xml:
                outside.append(("XML だけ変わった", name, "比べている要素の XML が変わったが、その要素の行には差が無い：%s"
                                % ", ".join(read_only_xml)))

    def render(limit, full):
        out = ["OLD: %s  sha256=%s  %d バイト" % (os.path.basename(a.old), old_sha[:16], old_size),
               "NEW: %s  sha256=%s  %d バイト" % (os.path.basename(a.new), new_sha[:16], new_size),
               "**%s → %s の差分**（消えた %d 行・変わった %d 行・増えた %d 行。全 %d 行 → %d 行）" % (
                   os.path.basename(a.old), os.path.basename(a.new), len(removed), len(changed), len(added), len(old), len(new))]
        for title, items, fmt in (("消えた行", [t for _, t in removed], lambda x: "- " + show_line(x, full)),
                                  ("変わった行", [(x, y) for (_, x), (_, y) in changed], lambda x: show_pair(*x, full=full)),
                                  ("増えた行", [t for _, t in added], lambda x: "- " + show_line(x, full))):
            if items:
                out.append("\n" + title)
                out += [fmt(x) for x in (items[:limit] if limit else items)]
                if limit and len(items) > limit:
                    out.append("（ほか %d 行は表示を省略。全文は --out で）" % (len(items) - limit))
        if visual:
            out += ["\n見た目の比較（--visual）"] + visual
        if xml_parts:
            out.append("\nxlsx の中の部品（XML）で変わったもの")
            book = [x for x in xml_parts if not x[1]]
            for name, sheet, elems, unread, read_only_xml in xml_parts:
                if not sheet:
                    continue
                if unread:
                    out.append("- シート「%s」：**行では比べない要素が変わった**（%s）。図・表・保護・フィルターなど。"
                               "--visual で見た目を確かめる" % (name, ", ".join(unread)))
                if read_only_xml:
                    out.append("- シート「%s」：**比べている要素の XML が変わったが、その要素の行には差が無い**（%s）。この道具が読まない"
                               "属性の変更か、保存し直し" % (name, ", ".join(read_only_xml)))
                if not unread and not read_only_xml:
                    out.append("- シート「%s」：変わったのは行で比べている要素だけ（%s）。その中身の差は上の行の通り"
                               % (name, ", ".join(elems)))
            if book and full:
                out += ["- %s（ブック全体の部品。書式の一覧・名前・図などの変更で変わる）" % name for name, *_ in book]
            elif book:
                out.append("- ブック全体の部品 %d 個（書式の一覧など。名前は --out の全文に）" % len(book))
        if declared:
            out.append("\n宣言外の変更（%d 件）" % len(outside))
            out += ["- [%s] %s：%s" % (k, s, t if full else clip(t, 200)) for k, s, t in outside]
        checks = len(a.must) + len(a.must_not) + len(a.must_in) + len(a.must_not_in)
        if checks:
            out.append("\n合否の確かめ（reviewer の物差し）：%d 件中 %s" % (
                checks, "全部通った" if not fails else "%d 件落ちた" % len(fails)))
            out += ["- 落ちた：" + f for f in fails]
        return out

    print("\n".join(render(a.max_lines, False)))
    if a.out:
        tmp = None
        if os.path.exists(out_path) and any(os.path.samefile(out_path, p) for p in (a.old, a.new) if os.path.exists(p)):
            print("\n--out が比べる版と同じファイルを指すように変わった：%s（書き出すと比べる版が消えるので止める）" % a.out)
            return 2
        try:  # a rename replaces the directory entry and never writes through a link swapped in while rendering
            fd, tmp = tempfile.mkstemp(prefix=".vdiff-", dir=os.path.dirname(out_path))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(render(0, True)) + "\n")
            os.replace(tmp, out_path)
            tmp = None
        except OSError as e:
            if tmp:
                os.unlink(tmp)
            print("\n全文を書き出せなかった：%s（%s）。添付する全文が無いので止める" % (a.out, e.strerror or e))
            return 2
        print("\n全文を書き出した：%s" % out_path)
    if not visual_ok:
        print("見た目の比較ができなかったので止める（--visual を求められた版は、比較できるまで通さない）")
        return 2
    return 1 if fails else 3 if outside else 0


if __name__ == "__main__":
    sys.exit(main())
