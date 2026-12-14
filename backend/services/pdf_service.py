"""
Renders an approved note as a PDF laid out like the hospital's paper form:
boxed sections, a patient block at the top, tick boxes for yes/no answers and
the senior doctor's signature along the bottom.

It is still driven by the template the form was built from. The sections the
neurology form lays out in a special way (vitals, allergy, cardiac history with
the clinical notes beside it, investigations, medications) are matched by
`section_id`, and the Orthopedics form reuses them; any other section is drawn
as a plain box, field by field, so a new template still prints.
"""

import io
import logging
import re
from datetime import datetime
from pathlib import Path

from services import clock

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from services import signature_service

logger = logging.getLogger(__name__)

PAGE_W, PAGE_H = A4
MARGIN = 10 * mm
WIDTH = PAGE_W - 2 * MARGIN
GAP = 1.6 * mm              # between boxes
PAD = 2.4 * mm              # inside a box
ROW = 5.2 * mm
TITLE_H = 5.6 * mm
BODY = 8.5
SMALL = 7.5
LEAD = 1.38                 # line height as a multiple of the font size
TOP = PAGE_H - MARGIN
BOTTOM = MARGIN + 6 * mm    # room under the last box for the page footer
INK = 0.12
HOSPITAL = "KG Hospital, Coimbatore"

# Notes are written in English, but a transcript quote can carry Tamil through
# into a free-text field. Nirmala UI ships with Windows and covers it; without
# it those glyphs would render as black boxes, so fall back to Helvetica and
# accept the loss rather than fail the download.
FONT, FONT_BOLD = "Helvetica", "Helvetica-Bold"
for regular, bold, name in (
    ("nirmala.ttf", "nirmalab.ttf", "Nirmala"),
    ("arial.ttf", "arialbd.ttf", "Arial"),
):
    src = Path("C:/Windows/Fonts")
    if (src / regular).exists() and (src / bold).exists():
        try:
            pdfmetrics.registerFont(TTFont(name, str(src / regular)))
            pdfmetrics.registerFont(TTFont(f"{name}-Bold", str(src / bold)))
            FONT, FONT_BOLD = name, f"{name}-Bold"
            break
        except Exception as e:                      # a broken font file is not fatal
            logger.warning(f"Could not register {name}: {e}")


def _format(field: dict, value) -> list[str]:
    """One field's value as display lines. Empty list = nothing was recorded."""
    if value in (None, "", [], {}):
        return []

    field_type = field.get("type")

    if field_type == "list":
        subs = field.get("item_fields")
        if subs:
            rows = []
            for item in value:
                if not isinstance(item, dict):
                    continue
                parts = [str(item.get(s["key"], "")).strip() for s in subs]
                row = "  —  ".join(p for p in parts if p)
                if row:
                    rows.append(row)
            return rows
        return [str(v) for v in value if str(v).strip()]

    if field_type == "checkbox_group":
        return [", ".join(str(v) for v in value)] if value else []

    if isinstance(value, dict):                     # boolean_with_date / _text
        answer, extra = _answer(value)
        if not answer and not extra:
            return []
        return [f"{answer.title() if answer else '—'}" + (f" ({extra})" if extra else "")]

    if field_type == "textarea":
        return _entries(value)

    return [str(value)]


_LEADING_MARK = re.compile(r"^\s*(?:[-*\u2022\u25cf]|\d+[.)])\s+")


def _entries(text) -> list[str]:
    """A free-text field as display lines: one entry per line, bulleted when
    there is more than one (problem lists), plain when it is a single line
    (e.g. a one-line diagnosis). Marks the doctor typed are not doubled."""
    rows = [_LEADING_MARK.sub("", line).strip() for line in str(text).split("\n")]
    rows = [r for r in rows if r]
    if len(rows) < 2:
        return rows
    return [f"\u2022  {r}" for r in rows]


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Greedy wrap; long unbroken tokens are left to overflow rather than cut."""
    words, lines, current = text.split(), [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if pdfmetrics.stringWidth(candidate, font, size) <= width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _signed_when(stamp: str) -> str:
    """2026-08-31T15:42:07+05:30 -> 31 Aug 2026, 3:42 PM."""
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return str(stamp)
    return when.strftime("%d %b %Y, %I:%M %p").replace(" 0", " ")


def _no_image_reason(status: str) -> str:
    return {
        "no_signature": "No signature image on file",
        "no_clinician": "Clinician not found in the registry",
        "ambiguous": "Name matches more than one clinician",
        "image_unreachable": "Signature image could not be read",
    }.get(status, "No signature image")


# --------------------------------------------------------------- drawing helpers

def _lines(text, font, size, width) -> list[str]:
    """Wrapped lines, keeping the line breaks the doctor typed."""
    out = []
    bullet = "\u2022  "
    hang = " " * 4                                  # wrapped bullet text sits under its first word
    for para in str(text).split("\n"):
        if para.startswith(bullet):
            body = _wrap(para[len(bullet):], font, size, width - pdfmetrics.stringWidth(bullet, font, size))
            out.extend([bullet + body[0]] + [hang + b for b in body[1:]])
        else:
            out.extend(_wrap(para, font, size, width) if para.strip() else [""])
    return out


def _frame(pdf, x, top, w, h):
    pdf.setLineWidth(0.7)
    pdf.setStrokeGray(INK + 0.1)
    pdf.rect(x, top - h, w, h, stroke=1, fill=0)


def _hline(pdf, x1, x2, y, gray=0.6):
    pdf.setLineWidth(0.4)
    pdf.setStrokeGray(gray)
    pdf.line(x1, y, x2, y)


def _vline(pdf, x, y1, y2, gray=0.6):
    pdf.setLineWidth(0.4)
    pdf.setStrokeGray(gray)
    pdf.line(x, y1, x, y2)


def _text(pdf, x, baseline, value, font=FONT, size=BODY, gray=INK):
    pdf.setFont(font, size)
    pdf.setFillGray(gray)
    pdf.drawString(x, baseline, value)
    pdf.setFillGray(0)


def _paragraph(pdf, lines, x, top, font=FONT, size=BODY, gray=INK) -> float:
    """Draw pre-wrapped lines downward from `top`; returns the height used."""
    lead = size * LEAD
    for i, line in enumerate(lines):
        _text(pdf, x, top - size - i * lead + size * 0.15, line, font, size, gray)
    return len(lines) * lead


def _checkbox(pdf, x, baseline, checked, size=3 * mm):
    y = baseline - size * 0.2
    pdf.setLineWidth(0.7)
    pdf.setStrokeGray(INK + 0.2)
    pdf.rect(x, y, size, size, stroke=1, fill=0)
    if checked:
        pdf.setLineWidth(1.3)
        pdf.setStrokeGray(0.05)
        p = pdf.beginPath()
        p.moveTo(x + size * 0.18, y + size * 0.52)
        p.lineTo(x + size * 0.42, y + size * 0.2)
        p.lineTo(x + size * 0.86, y + size * 0.82)
        pdf.drawPath(p, stroke=1, fill=0)
    return x + size


def _answer(value) -> tuple[str | None, str]:
    """A boolean field's stored value as (YES | NO | None, the date or text beside it).
    The form and the live draft store true/false and {answer, details}; older
    notes used "YES"/"NO" and "text". All of them read the same here."""
    if isinstance(value, dict):
        answer = value.get("answer")
        extra = value.get("date") or value.get("details") or value.get("text") or ""
    else:
        answer, extra = value, ""
    if answer is True:
        answer = "YES"
    elif answer is False:
        answer = "NO"
    answer = str(answer).strip().upper() if answer else None
    return (answer if answer in ("YES", "NO") else None), str(extra).strip()


def _name_unit(label: str) -> tuple[str, str]:
    """'Temp (°F)' -> ('Temp', '°F')."""
    found = re.match(r"^(.*?)\s*\((.*)\)\s*$", label)
    return (found.group(1), found.group(2)) if found else (label, "")


# A block is (height, draw) with draw(pdf, x, top, width, height).

def _titled(title: str, body_h: float, body_draw, min_body: float = 0.0):
    body_h = max(body_h, min_body)
    total = TITLE_H + body_h + PAD * 0.6

    def draw(pdf, x, top, w, h):
        _frame(pdf, x, top, w, h)
        _text(pdf, x + PAD, top - TITLE_H * 0.72, title.upper(), FONT_BOLD, SMALL, 0.2)
        body_draw(pdf, x + PAD, top - TITLE_H, w - 2 * PAD)

    return total, draw


def _yes_no_row(label, answer, extra, w, at=0.45):
    def draw(pdf, x, top, _w=None, _h=None):
        base = top - ROW * 0.7
        _text(pdf, x, base, label, FONT_BOLD, SMALL, 0.25)
        cx = x + w * at
        _text(pdf, cx, base, "Yes", FONT, BODY)
        bx = _checkbox(pdf, cx + 6.5 * mm, base, answer == "YES")
        _text(pdf, bx + 3 * mm, base, "No", FONT, BODY)
        bx = _checkbox(pdf, bx + 3 * mm + 5 * mm, base, answer == "NO")
        if extra:
            _text(pdf, bx + 4 * mm, base, extra, FONT, BODY)
    return ROW, draw


def _options_row(label, options, selected, w, at=0.45):
    """`label   [ ] Ward  [ ] ICU ...`, flowing onto more lines when it must."""
    start = w * at
    room = w - start
    placed, line, used = [], [], 0.0
    for opt in options:
        need = 3 * mm + 1.5 * mm + pdfmetrics.stringWidth(str(opt), FONT, BODY) + 5 * mm
        if line and used + need > room:
            placed.append(line)
            line, used = [], 0.0
        line.append((opt, used))
        used += need
    if line:
        placed.append(line)
    placed = placed or [[]]

    def draw(pdf, x, top, _w=None, _h=None):
        _text(pdf, x, top - ROW * 0.7, label, FONT_BOLD, SMALL, 0.25)
        for r, items in enumerate(placed):
            base = top - ROW * (r + 0.7)
            for opt, off in items:
                bx = _checkbox(pdf, x + start + off, base, str(opt).casefold() in selected)
                _text(pdf, bx + 1.5 * mm, base, str(opt), FONT, BODY)
    return ROW * len(placed), draw


def _field_row(field: dict, value, w: float, skip_label: bool = False):
    """One field of a plain section, by type. Returns (height, draw)."""
    kind = field.get("type")
    label = field.get("label", field["key"])

    if kind in ("boolean", "boolean_with_date", "boolean_with_text"):
        answer, extra = _answer(value)
        return _yes_no_row(label, answer, extra, w)

    if kind in ("radio_group", "checkbox_group"):
        chosen = value if isinstance(value, list) else [value] if value else []
        return _options_row(label, field.get("options", []), {str(v).casefold() for v in chosen}, w)

    shown = _format(field, value)
    if kind == "list":
        shown = [f"•  {row}" for row in shown]
    lines = _lines("\n".join(shown), FONT, BODY, w) if shown else []
    head_h = 0 if skip_label else SMALL * LEAD + 0.6 * mm
    min_lines = 2 if kind == "textarea" else 1
    h = head_h + max(len(lines), min_lines) * BODY * LEAD + 1.2 * mm

    def draw(pdf, x, top, _w=None, _h=None):
        used = 0
        if not skip_label:
            _text(pdf, x, top - SMALL, label, FONT_BOLD, SMALL, 0.25)
            used = head_h
        _paragraph(pdf, lines, x, top - used)
    return h, draw


def _stack(rows):
    """Rows (height, draw) one under another, as a block body."""
    height = sum(h for h, _ in rows)

    def draw(pdf, x, top, w):
        y = top
        for h, d in rows:
            d(pdf, x, y, w, h)
            y -= h
    return height, draw


# ------------------------------------------------------------------- the blocks

def _header_block(title, note, name, age, sex, consultant=None):
    stamp = note.created_at
    date_text = (note.visit_date or clock.today()).strftime("%d %b %Y")
    sexes = {"M": "Male", "F": "Female"}
    rows = [
        ("Name", name or "—"),
        ("Age", f"{age} years" if age else "—"),
        ("Sex", sexes.get(str(sex or "").upper(), sex or "—")),
        ("UHID No", note.uhid),
        ("Date", date_text),
        ("Time", stamp.strftime("%H:%M") if stamp else "—"),
    ]
    if consultant:
        rows.append(("Consultant", consultant))
    height = (28 if len(rows) <= 6 else 32) * mm
    logo_w, info_w = 26 * mm, 66 * mm

    def draw(pdf, x, top, w, h):
        _frame(pdf, x, top, w, h)
        _vline(pdf, x + logo_w, top, top - h, 0.25)
        info_x = x + w - info_w
        _vline(pdf, info_x, top, top - h, 0.25)

        pdf.setDash(2, 2)
        _frame(pdf, x + 3 * mm, top - 6 * mm, logo_w - 6 * mm, h - 12 * mm)
        pdf.setDash()
        _text(pdf, x + logo_w / 2 - pdfmetrics.stringWidth("Logo", FONT, SMALL) / 2,
              top - h / 2 - 1, "Logo", FONT, SMALL, 0.5)

        mid_x = x + logo_w + PAD
        _text(pdf, mid_x, top - 9 * mm, HOSPITAL, FONT_BOLD, 12)
        for i, line in enumerate(_lines(title, FONT_BOLD, 9.5, w - logo_w - info_w - 2 * PAD)):
            _text(pdf, mid_x, top - 15 * mm - i * 12, line, FONT_BOLD, 9.5, 0.2)

        row_h = h / len(rows)
        for i, (label, value) in enumerate(rows):
            base = top - row_h * (i + 0.68)
            _text(pdf, info_x + PAD, base, label, FONT_BOLD, SMALL, 0.25)
            _text(pdf, info_x + 19 * mm, base, str(value), FONT_BOLD if label == "UHID No" else FONT, BODY)
            if i:
                _hline(pdf, info_x, x + w, top - row_h * i, 0.8)
        _vline(pdf, info_x + 17 * mm, top, top - h, 0.8)

    return height, draw


def _vitals_block(section, values):
    # Height / weight / BMI print as the nutritional screening box beside the
    # vitals; a form without a BMI field (ENT) keeps weight among the vitals.
    has_bmi = any(f["key"] == "bmi" for f in section.get("fields", []))
    nutrition_keys = ("height", "weight", "bmi") if has_bmi else ()
    vitals, nutrition = [], {}
    for f in section.get("fields", []):
        value = str(values.get(f["key"]) or "").strip()
        if f["key"] in nutrition_keys:
            nutrition[f["key"]] = (f, value)
        elif value:
            vitals.append((*_name_unit(f.get("label", f["key"])), value))

    has_nutrition = bool(nutrition)
    vitals_w = WIDTH * 0.52 if has_nutrition else WIDTH
    bmi_field = nutrition.get("bmi", ({}, ""))[0] or {}
    bmi_options = [str(o) for o in bmi_field.get("options") or ["<18", ">24.5"]]
    low = next((o for o in bmi_options if o.strip().startswith("<")), None)
    high = next((o for o in bmi_options if o.strip().startswith(">")), None)

    def _limit(option):
        return float(re.sub(r"[<>\s]", "", option))

    def vitals_body(pdf, x, top, w):
        if not vitals:
            _text(pdf, x, top - ROW * 0.7, "Not recorded", FONT, BODY, 0.55)
            return
        col = w / (2 if has_nutrition else 3)
        for i, (name, unit, value) in enumerate(vitals):
            per = 2 if has_nutrition else 3
            cx, base = x + (i % per) * col, top - ROW * (i // per + 0.7)
            _text(pdf, cx, base, f"{name}:", FONT, BODY, 0.35)
            _text(pdf, cx + pdfmetrics.stringWidth(f"{name}: ", FONT, BODY), base,
                  f"{value} {unit}".strip(), FONT_BOLD, BODY)

    v_rows = max(2, (len(vitals) + 1) // 2) if has_nutrition else max(1, -(-len(vitals) // 3))
    left = _titled("Vitals", v_rows * ROW, vitals_body)
    if not has_nutrition:
        return left

    def part(key):
        f, value = nutrition.get(key, (None, ""))
        if not f:
            return None
        name, unit = _name_unit(f.get("label", key))
        return name, value, unit

    h_, w_ = part("height"), part("weight")
    bmi_val = str(values.get("bmi") or "").strip()
    if not bmi_val:
        try:
            h_num = float(values.get("height") or 0)
            w_num = float(values.get("weight") or 0)
            if h_num > 0 and w_num > 0:
                h_m = h_num / 100.0 if h_num > 30 else h_num
                calc_bmi = w_num / (h_m * h_m)
                if low and calc_bmi < _limit(low):
                    bmi_val = low
                elif high and calc_bmi > _limit(high):
                    bmi_val = high
        except (ValueError, TypeError):
            pass

    def nutrition_body(pdf, x, top, w):
        base1 = top - ROW * 0.7
        col = w / 2
        if h_ and h_[1]:
            _text(pdf, x, base1, f"{h_[0]}:", FONT, BODY, 0.35)
            _text(pdf, x + pdfmetrics.stringWidth(f"{h_[0]}: ", FONT, BODY), base1,
                  f"{h_[1]} {h_[2]}".strip(), FONT_BOLD, BODY)
        if w_ and w_[1]:
            _text(pdf, x + col, base1, f"{w_[0]}:", FONT, BODY, 0.35)
            _text(pdf, x + col + pdfmetrics.stringWidth(f"{w_[0]}: ", FONT, BODY), base1,
                  f"{w_[1]} {w_[2]}".strip(), FONT_BOLD, BODY)

        base2 = top - ROW * 1.7
        _text(pdf, x, base2, "BMI:", FONT_BOLD, SMALL, 0.25)
        bx = x + 9 * mm
        for option in (low, high):
            if not option:
                continue
            bx = _checkbox(pdf, bx, base2, bmi_val == option)
            _text(pdf, bx + 1.5 * mm, base2, option, FONT, BODY)
            bx += 1.5 * mm + pdfmetrics.stringWidth(option, FONT, BODY) + 5 * mm

    right = _titled("Nutritional screening", v_rows * ROW, nutrition_body)
    height = max(left[0], right[0])

    def draw(pdf, x, top, w, h):
        left[1](pdf, x, top, vitals_w, h)
        right[1](pdf, x + vitals_w, top, w - vitals_w, h)
    return height, draw


def _allergy_block(section, values):
    field = section["fields"][0]
    answer, extra = _answer(values.get(field["key"]))
    if answer == "YES":
        result = f"Yes — {extra}" if extra else "Yes"
    elif answer == "NO":
        result = "No known allergy (NKA)"
    else:
        result = extra or "Not discussed"

    def draw(pdf, x, top, w, h):
        _frame(pdf, x, top, w, h)
        label = "History of drug allergy:"
        base = top - h / 2 - 2.5
        _text(pdf, x + PAD, base, label, FONT_BOLD, SMALL, 0.25)
        _text(pdf, x + PAD + pdfmetrics.stringWidth(label + " ", FONT_BOLD, SMALL), base, result, FONT, BODY)
    return 8 * mm, draw


def _history_block(section, notes_section, values):
    """Past history as a Yes / No table, with the clinical notes in a column beside it.

    The rows are the section's Yes / No fields, in template order (Neurology:
    DM, HT, Thyroid ...; Orthopedics and Diabetology: Metabolic, Heart, Renal ...
    diseases; Cardiology: DM / HT / DLP with "since", Previous MI ...)."""
    rows = []
    for f in section.get("fields", []):
        if f.get("type") == "boolean":
            answer, _ = _answer(values.get(f["key"]))
            rows.append((f.get("label", f["key"]), answer))
        elif f.get("type") in ("boolean_with_text", "boolean_with_date"):
            # Cardiology: DM / HT / DLP with "Since ..." beside the answer.
            answer, extra = _answer(values.get(f["key"]))
            label = f.get("label", f["key"])
            if extra:
                label = f"{label}  ({str(f.get('detail_label') or 'since').lower()} {extra})"
            rows.append((label, answer))

    other_text = str(values.get("other_history_specify") or "").strip()

    left_w = WIDTH * (0.46 if notes_section else 1.0)
    right_w = WIDTH - left_w
    yes_w, no_w = 12 * mm, 12 * mm
    left_h = ROW * (len(rows) + 2)

    cells = []
    for f in (notes_section or {}).get("fields", []):
        shown = _format(f, values.get(f["key"]))
        lines = _lines("\n".join(shown), FONT, BODY, right_w - 2 * PAD) if shown else []
        cells.append((f.get("label", f["key"]), lines, TITLE_H * 0.9 + len(lines) * BODY * LEAD + PAD))
    right_h = sum(c[2] for c in cells)
    height = max(left_h, right_h)

    def draw(pdf, x, top, w, h):
        _frame(pdf, x, top, w, h)

        c_no = x + left_w - no_w
        c_yes = c_no - yes_w
        header_base = top - ROW * 0.7
        _text(pdf, x + PAD, header_base, str(section.get("title") or "Past history").upper(), FONT_BOLD, SMALL, 0.2)
        _text(pdf, c_yes + 2 * mm, header_base, "Yes", FONT_BOLD, SMALL, 0.2)
        _text(pdf, c_no + 2 * mm, header_base, "No", FONT_BOLD, SMALL, 0.2)

        for i, (label, answer) in enumerate(rows):
            base = top - ROW * (i + 1.7)
            _hline(pdf, x, x + left_w, top - ROW * (i + 1))
            _text(pdf, x + PAD, base, label, FONT, BODY)
            _checkbox(pdf, c_yes + 4 * mm, base, answer == "YES")
            _checkbox(pdf, c_no + 4 * mm, base, answer == "NO")

        # Row 9: Any other specify
        other_base = top - ROW * (len(rows) + 1.7)
        _hline(pdf, x, x + left_w, top - ROW * (len(rows) + 1))
        lbl_other = "Any other specify:"
        _text(pdf, x + PAD, other_base, lbl_other, FONT_BOLD, SMALL, 0.25)
        lbl_w = pdfmetrics.stringWidth(lbl_other + " ", FONT_BOLD, SMALL)
        fill_x = x + PAD + lbl_w
        fill_w = left_w - PAD * 2 - lbl_w
        if other_text:
            _text(pdf, fill_x, other_base, other_text, FONT, BODY)
        else:
            _hline(pdf, fill_x, fill_x + fill_w, other_base - 0.5, 0.4)

        for cx in (c_yes, c_no):
            _vline(pdf, cx, top, top - ROW * (len(rows) + 1))
        _hline(pdf, x, x + left_w, top - ROW * (len(rows) + 2))

        if cells:
            rx = x + left_w
            _vline(pdf, rx, top, top - h, 0.25)
            spare = (h - right_h) / len(cells)
            y = top
            for i, (title, lines, need) in enumerate(cells):
                _text(pdf, rx + PAD, y - TITLE_H * 0.72, title.upper(), FONT_BOLD, SMALL, 0.2)
                _paragraph(pdf, lines, rx + PAD, y - TITLE_H * 0.9)
                y -= need + spare
                if i < len(cells) - 1:
                    _hline(pdf, rx, x + w, y, 0.25)

    return height, draw


def _reassessment_block(section, values):
    """Clinical reassessment block for regular OPD follow-up patients."""
    ans, _ = _answer(values.get("patient_improved"))
    improved_field = next((f for f in section.get("fields", []) if f.get("key") == "patient_improved"), {})
    lbl_improved = improved_field.get("label") or "Has the Patients improved?"

    new_comp = "\n".join(_entries(values.get("new_complaints_diagnosis") or ""))
    lines_comp = _lines(new_comp, FONT, BODY, WIDTH - 2 * PAD) if new_comp else ["None"]

    signs = "\n".join(_entries(values.get("signs_and_symptoms") or ""))
    lines_signs = _lines(signs, FONT, BODY, WIDTH - 2 * PAD) if signs else ["Not recorded"]

    h_row1 = ROW
    h_comp = TITLE_H * 0.8 + max(len(lines_comp), 1) * BODY * LEAD + 1 * mm
    h_signs = TITLE_H * 0.8 + max(len(lines_signs), 1) * BODY * LEAD + 1 * mm
    body_h = h_row1 + h_comp + h_signs + 2 * mm

    def draw_body(pdf, x, top, w):
        # Row 1: Has the Patients improved? Yes [ ] No [ ]
        base1 = top - ROW * 0.7
        _text(pdf, x, base1, lbl_improved, FONT_BOLD, SMALL, 0.2)
        c_yes = x + w * 0.45
        bx1 = _checkbox(pdf, c_yes, base1, ans == "YES")
        _text(pdf, bx1 + 1.5 * mm, base1, "Yes", FONT, BODY)
        bx2 = _checkbox(pdf, bx1 + 12 * mm, base1, ans == "NO")
        _text(pdf, bx2 + 1.5 * mm, base1, "No", FONT, BODY)
        _hline(pdf, x, x + w, top - ROW, 0.4)

        # Row 2: Any new complaints/diagnosis
        y2 = top - ROW
        _text(pdf, x, y2 - TITLE_H * 0.6, "ANY NEW COMPLAINTS / DIAGNOSIS", FONT_BOLD, SMALL, 0.25)
        _paragraph(pdf, lines_comp, x, y2 - TITLE_H * 0.8)
        y3 = y2 - h_comp
        _hline(pdf, x, x + w, y3, 0.4)

        # Row 3: Signs and symptoms
        _text(pdf, x, y3 - TITLE_H * 0.6, "SIGNS AND SYMPTOMS", FONT_BOLD, SMALL, 0.25)
        _paragraph(pdf, lines_signs, x, y3 - TITLE_H * 0.8)

    return _titled(section.get("title", "Reassessment Notes"), body_h, draw_body)


def _parallel_nutritional_assessment_block(values):
    """Two parallel fields between past history and suggested investigation:
    1. Is full nutritional assessment needed? [ ] yes [ ] no
    2. If patient willing [ ] yes [ ] no
    """
    height = 8 * mm
    ans1, _ = _answer(values.get("nutritional_assessment_needed"))
    ans2, _ = _answer(values.get("patient_willing"))

    def draw(pdf, x, top, w, h):
        _frame(pdf, x, top, w, h)
        mid = x + w / 2
        _vline(pdf, mid, top, top - h, 0.25)
        base = top - h / 2 - 2

        # 1. Is full nutritional assessment needed?
        lbl1 = "Is full nutritional assessment needed?"
        _text(pdf, x + PAD, base, lbl1, FONT_BOLD, SMALL, 0.2)
        c1_yes = mid - 26 * mm
        bx1 = _checkbox(pdf, c1_yes, base, ans1 == "YES")
        _text(pdf, bx1 + 1.5 * mm, base, "Yes", FONT, BODY)
        bx2 = _checkbox(pdf, bx1 + 11 * mm, base, ans1 == "NO")
        _text(pdf, bx2 + 1.5 * mm, base, "No", FONT, BODY)

        # 2. If patient willing
        lbl2 = "If patient willing"
        _text(pdf, mid + PAD, base, lbl2, FONT_BOLD, SMALL, 0.2)
        c2_yes = x + w - 26 * mm
        bx3 = _checkbox(pdf, c2_yes, base, ans2 == "YES")
        _text(pdf, bx3 + 1.5 * mm, base, "Yes", FONT, BODY)
        bx4 = _checkbox(pdf, bx3 + 11 * mm, base, ans2 == "NO")
        _text(pdf, bx4 + 1.5 * mm, base, "No", FONT, BODY)

    return height, draw


def _investigation_block(section, tests_field, values):
    field = section["fields"][0]
    options = field.get("options", [])
    ticked = {str(v).casefold() for v in values.get(field["key"]) or []}
    known = {str(o).casefold() for o in options}
    others = [t for t in (_format(tests_field, values.get(tests_field["key"])) if tests_field else [])
              if t.casefold() not in known]

    inner = WIDTH - 2 * PAD
    other_lines = _lines("Other tests: " + ", ".join(others), FONT, BODY, inner) if others else []
    per_row = 4
    grid_rows = max(1, -(-len(options) // per_row))
    gap = 1.5 * mm if other_lines else 0
    body_h = len(other_lines) * BODY * LEAD + gap + grid_rows * ROW

    def body(pdf, x, top, w):
        used = _paragraph(pdf, other_lines, x, top, FONT, BODY) + gap
        col = w / per_row
        for i, opt in enumerate(options):
            base = top - used - ROW * (i // per_row + 0.7)
            bx = _checkbox(pdf, x + (i % per_row) * col, base, str(opt).casefold() in ticked)
            _text(pdf, bx + 1.8 * mm, base, str(opt), FONT, BODY)

    return _titled(section.get("title", "Suggested investigation"), body_h, body)


def _medications_block(section, values):
    field = section["fields"][0]
    med_items = values.get(field["key"]) or []
    if not med_items:
        return None

    parsed_rows = []
    for item in med_items:
        if isinstance(item, dict):
            drug = str(item.get("drug") or item.get("name") or "").strip()
            freq = str(item.get("frequency") or "").upper()
            m = item.get("morning") in (True, "true", "True", "1", 1) or any(k in freq for k in ("OD", "BD", "TID", "QID", "M"))
            a = item.get("afternoon") in (True, "true", "True", "1", 1) or any(k in freq for k in ("TID", "QID", "A"))
            e = item.get("evening") in (True, "true", "True", "1", 1) or any(k in freq for k in ("E",))
            n = item.get("night") in (True, "true", "True", "1", 1) or any(k in freq for k in ("BD", "TID", "QID", "HS", "N"))
            duration = str(item.get("duration") or "").strip()
        else:
            drug = str(item).strip()
            m = a = e = n = False
            duration = ""

        if drug or duration or any((m, a, e, n)):
            parsed_rows.append({
                "drug": drug,
                "morning": m,
                "afternoon": a,
                "evening": e,
                "night": n,
                "duration": duration,
            })

    if not parsed_rows:
        return None

    inner = WIDTH - 2 * PAD
    # Columns: Drug with dosage (46%), Morning (10%), Afternoon (10%), Evening (10%), Night (10%), Duration (14%)
    col_headers = [
        ("Drug and Dose", inner * 0.46),
        ("Morning", inner * 0.10),
        ("Afternoon", inner * 0.10),
        ("Evening", inner * 0.10),
        ("Night", inner * 0.10),
        ("Duration", inner * 0.14),
    ]
    widths = [w for _, w in col_headers]

    laid = []
    for row in parsed_rows:
        w_drug = _lines(row["drug"], FONT, BODY, widths[0] - 2 * mm)
        w_dur = _lines(row["duration"], FONT, BODY, widths[5] - 2 * mm) if row["duration"] else [""]
        lines_count = max(len(w_drug), len(w_dur), 1)
        row_h = max(lines_count * BODY * LEAD + 2 * mm, ROW)
        laid.append((row, w_drug, w_dur, row_h))

    body_h = ROW + sum(h for _, _, _, h in laid)

    def body(pdf, x, top, w):
        xs = [x]
        for cw in widths[:-1]:
            xs.append(xs[-1] + cw)

        # Header titles
        for cx, (lbl, _) in zip(xs, col_headers):
            _text(pdf, cx + 1 * mm, top - ROW * 0.7, lbl, FONT_BOLD, SMALL, 0.25)

        y = top - ROW
        _hline(pdf, x, x + w, y)

        for row, w_drug, w_dur, row_h in laid:
            row_mid_y = y - row_h / 2

            # Drug column
            _paragraph(pdf, w_drug, xs[0] + 1 * mm, y - 1 * mm)

            # Time checkboxes: Morning, Afternoon, Evening, Night
            cb_size = 2.8 * mm
            times = [row["morning"], row["afternoon"], row["evening"], row["night"]]
            for cx, cw, checked in zip(xs[1:5], widths[1:5], times):
                cb_x = cx + (cw - cb_size) / 2
                cb_base = row_mid_y - 0.3 * cb_size
                _checkbox(pdf, cb_x, cb_base, checked, cb_size)

            # Duration column
            if row["duration"]:
                _paragraph(pdf, w_dur, xs[5] + 1 * mm, y - 1 * mm)

            y -= row_h
            _hline(pdf, x, x + w, y, 0.8)

        for cx in xs[1:]:
            _vline(pdf, cx, top - ROW, y, 0.8)

    return _titled(section.get("title", "Medications (Rx)"), body_h, body)


def _symptom_table_block(section, values):
    """Symptom | Yes | No | Duration, split into two tables side by side, as on
    the Nephrology paper form."""
    fields = section.get("fields", [])
    half = -(-len(fields) // 2)
    columns = [fields[:half], fields[half:]]
    row_h = ROW * 0.92
    body_h = row_h * (half + 1)

    def body(pdf, x, top, w):
        gap = 3 * mm
        tw = (w - gap) / 2
        for c, col_fields in enumerate(columns):
            tx = x + c * (tw + gap)
            xs = (tx, tx + tw * 0.38, tx + tw * 0.50, tx + tw * 0.62)
            base = top - row_h * 0.7
            for cx, head in zip(xs, ("Symptom", "Yes", "No", "Duration")):
                _text(pdf, cx, base, head, FONT_BOLD, SMALL, 0.25)
            _hline(pdf, tx, tx + tw, top - row_h, 0.6)
            for r, f in enumerate(col_fields):
                answer, extra = _answer(values.get(f["key"]))
                base = top - row_h * (r + 1.7)
                _text(pdf, xs[0], base, f.get("label", f["key"]), FONT, BODY)
                _checkbox(pdf, xs[1] + 1 * mm, base, answer == "YES")
                _checkbox(pdf, xs[2] + 1 * mm, base, answer == "NO")
                if extra:
                    width = tx + tw - xs[3]
                    _text(pdf, xs[3], base, (_lines(extra, FONT, BODY, width) or [""])[0], FONT, BODY)
                _hline(pdf, tx, tx + tw, top - row_h * (r + 2), 0.85)

    return _titled(section.get("title", "Symptoms"), body_h, body)


def _plain_block(section, values, extra_rows=()):
    """Any other section: a titled box, its fields one under another."""
    inner = WIDTH - 2 * PAD
    title = (section.get("title") or "").strip().casefold()
    rows = list(extra_rows)
    for f in section.get("fields", []):
        same_as_title = f.get("label", f["key"]).strip().casefold() == title
        rows.append(_field_row(f, values.get(f["key"]), inner, skip_label=same_as_title))
    if not rows:
        return None
    body_h, body = _stack(rows)
    return _titled(section.get("title", ""), body_h, body, min_body=ROW * 1.5)


# Only the senior doctor's approval is a signature. The nurse and the junior
# doctor appear as "Prepared by" -- their approval is a workflow step, not an
# attestation of the record.
SIGNING_ROLES = {"SENIOR_DOCTOR"}


def _signoff_block(approvals: dict):
    """Doctor's name, signature, time -- one block along the bottom, so it is
    never split across two sheets."""
    signed = [(r, d) for r, d in approvals.items() if d.get("at") and r.upper() in SIGNING_ROLES]
    role, data = signed[0] if signed else (None, None)
    role_label = {"NURSE": "Nurse", "JUNIOR_DOCTOR": "Jr. Doctor", "SENIOR_DOCTOR": "Sr. Doctor"}
    prepared = [f"{d.get('by')} ({role_label.get(r.upper(), r.replace('_', ' ').title())})"
                for r, d in approvals.items() if r != role and d.get("by")]

    widths = [WIDTH * p for p in (0.40, 0.28, 0.20, 0.12)]
    labels = ("DOCTOR'S NAME", "SIGNATURE AND SEAL", "TIME", "REVIEW ON")
    body_h = 21 * mm

    def draw(pdf, x, top, w, h):
        _frame(pdf, x, top, w, h)
        xs = [x]
        for cw in widths[:-1]:
            xs.append(xs[-1] + cw)
        for cx, label in zip(xs, labels):
            _text(pdf, cx + PAD, top - TITLE_H * 0.72, label, FONT_BOLD, SMALL, 0.2)
        _hline(pdf, x, x + w, top - TITLE_H, 0.25)
        for cx in xs[1:]:
            _vline(pdf, cx, top, top - h, 0.25)

        body_top = top - TITLE_H - 1.5 * mm
        if not data:
            _text(pdf, xs[0] + PAD, body_top - BODY, "Not signed yet", FONT, BODY, 0.5)
            return

        used = _paragraph(pdf, [data.get("by") or "—"], xs[0] + PAD, body_top, FONT_BOLD, 10)
        designation = data.get("designation") or role.replace("_", " ").title()
        used += _paragraph(pdf, _lines(designation, FONT, SMALL, widths[0] - 2 * PAD),
                           xs[0] + PAD, body_top - used, FONT, SMALL, 0.35)
        if prepared:
            _paragraph(pdf, _lines("Prepared by: " + "; ".join(prepared), FONT, SMALL, widths[0] - 2 * PAD),
                       xs[0] + PAD, body_top - used - 1 * mm, FONT, SMALL, 0.5)

        # Resolved here rather than read from the note: a filesystem path has no
        # place in a clinical record, and the store is the authority on where
        # the image currently lives.
        resolved = signature_service.resolve(data.get("by") or "")
        image_path = resolved.get("image_path")
        drawn = False
        if image_path and Path(image_path).is_file():
            try:
                pdf.drawImage(image_path, xs[1] + PAD, top - h + 2 * mm,
                              width=widths[1] - 2 * PAD, height=body_h - 4 * mm,
                              preserveAspectRatio=True, anchor="c", mask="auto")
                drawn = True
            except Exception as e:      # a bad image is not worth failing a note over
                logger.warning(f"Could not draw signature {image_path}: {e}")
        if not drawn:
            _paragraph(pdf, _lines(_no_image_reason(resolved.get("image_status")), FONT, SMALL, widths[1] - 2 * PAD),
                       xs[1] + PAD, body_top, FONT, SMALL, 0.5)

        _paragraph(pdf, _lines(_signed_when(data["at"]), FONT, BODY, widths[2] - 2 * PAD),
                   xs[2] + PAD, body_top)

    return TITLE_H + body_h, draw


class _NumberedCanvas(canvas.Canvas):
    """Draws "Page n of N" on every sheet; N is only known once all are done."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._states = []

    def showPage(self):
        self._states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._states)
        for state in self._states:
            self.__dict__.update(state)
            self.setFont(FONT, 7)
            self.setFillGray(0.45)
            self.drawString(MARGIN, MARGIN - 1 * mm, "Generated by CareEcho from the signed note.")
            self.drawRightString(PAGE_W - MARGIN, MARGIN - 1 * mm, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def build_note_pdf(template: dict, note, patient_name: str | None = None,
                   patient_age=None, patient_sex: str | None = None,
                   amended_on: str | None = None) -> bytes:
    """The note as it stands, laid out like the paper form. Returns PDF bytes.

    amended_on: set when the note was signed more than once (re-signed); the
    title then says "Amended" with that date ("" when the date is unknown)."""
    buffer = io.BytesIO()
    pdf = _NumberedCanvas(buffer, pagesize=A4)
    title = template.get("display_name", template.get("template_id", "Note"))
    if amended_on is not None:
        title = f"{title} (Amended{' ' + amended_on if amended_on else ''})"
    pdf.setTitle(f"{title} — {note.uhid}")

    values = note.field_values or {}
    sections = template.get("sections", [])
    by_id = {s.get("section_id"): s for s in sections}

    # The consultant who signed; before sign-off, the department's consultant.
    signed_by = ((note.approvals or {}).get("SENIOR_DOCTOR") or {}).get("by")
    consultant = signed_by or template.get("consultant")
    blocks = [_header_block(title, note, patient_name, patient_age, patient_sex, consultant)]
    consumed = set()

    for section in sections:
        sid = section.get("section_id")
        if sid in consumed or not section.get("fields"):
            continue

        if sid == "vitals":
            block = _vitals_block(section, values)
        elif sid == "allergy" and len(section["fields"]) == 1:
            block = _allergy_block(section, values)
        elif sid in ("cardiac_history", "past_history"):
            consumed.add("clinical_notes")
            hist_block = _history_block(section, by_id.get("clinical_notes"), values)
            if hist_block:
                blocks.append(hist_block)
            consumed.add("nutritional_assessment_need")
            nutr_block = _parallel_nutritional_assessment_block(values)
            if nutr_block:
                blocks.append(nutr_block)
            continue
        elif sid == "reassessment_findings":
            block = _reassessment_block(section, values)
        elif section.get("layout") == "symptom_table":
            block = _symptom_table_block(section, values)
        elif (sid == "investigations" and len(section["fields"]) == 1
              and section["fields"][0].get("type") == "checkbox_group"):
            tests = by_id.get("tests")
            consumed.add("tests")
            block = _investigation_block(section, tests["fields"][0] if tests else None, values)
        elif sid == "medications" and section["fields"][0].get("type") == "list":
            block = _medications_block(section, values)
        elif sid == "treatment_plan" and "medications" in by_id:
            meds = values.get(by_id["medications"]["fields"][0]["key"]) or []
            block = _plain_block(section, values, extra_rows=[
                _yes_no_row("Drugs as per prescription", "YES" if meds else None, "", WIDTH - 2 * PAD)
            ])
        else:
            block = _plain_block(section, values)

        if block:
            blocks.append(block)

    blocks.append(_signoff_block(note.approvals or {}))

    ident = f"{patient_name + '  ·  ' if patient_name else ''}UHID {note.uhid}"
    y, first = TOP, True
    for height, draw in blocks:
        if y - height < BOTTOM and not first:
            pdf.showPage()
            y = TOP
            _text(pdf, MARGIN, y - 8, f"{title} (continued)  —  {ident}", FONT_BOLD, SMALL, 0.4)
            y -= 7 * mm
        draw(pdf, MARGIN, y, WIDTH, height)
        y -= height + GAP
        first = False

    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
