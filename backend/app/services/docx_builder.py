from docx import Document
from docx.image.image import Image
from docx.shared import Pt, Cm, Mm, Inches, RGBColor
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph
from copy import deepcopy
from datetime import datetime
import math
import os

from app.services import locale as doc_locale
from app.services.content import bind_units, extra_indents, formula_rows, split_inline
from app.services.math_render import FormulaError, latex_to_omml, latex_to_svg
from app.services.report_outline import (
    Abbreviations, Figure, Formula, Heading, Listing, References, Table, Text,
    doc_style, is_where_line, iter_report_blocks, table_key, text_lines, work_counts,
)
from app.services.course_pages import (
    abstract_counts_line, abstract_keywords, abstract_paragraphs, calendar_rows, course_words, english_abstract,
    is_thesis, numbers_start, report_meta_value, supervisors, task_fields, task_heading_lines,
    task_sheet_as_one_page, wants_task_sheet, wants_toc,
)
from app.services.templates import resolve_title_page

# Page geometry, fonts and spacing come from the document's formatting standard
# (services/locale.py: ДСТУ — A4, margins 30/20/20/20 mm, Times New Roman 14 pt, 1.5 spacing).
IMAGE_WIDTH = Inches(5)
IMAGE_MAX_HEIGHT = Mm(170)


def _loc():
    return doc_locale.current()


def _layout():
    return doc_locale.current().layout


def _line_pt():
    """One line of body text."""
    return _layout().line_pt


def _text_width():
    return Mm(_layout().text_width_mm)


class PageEstimator:
    """Rough layout model, used only for the page numbers cached in the TOC.
    Word recalculates exact numbers itself when it updates fields on open."""

    def __init__(self, start_page):
        layout = _layout()
        self.page = start_page
        self.used = 0.0
        self.height = layout.text_height_mm * 72 / 25.4
        self.line = layout.line_pt
        # 68 characters of 14 pt Times New Roman fit in 160 mm
        self.chars = 68 * (layout.text_width_mm / 160) * (14 / layout.font_pt)
        self.code_line = layout.code_pt * 1.13            # Courier New, single spacing
        self.code_chars = 62 * (layout.text_width_mm / 160) * (12 / layout.code_pt)

    def add(self, height_pt, keep_together=False):
        if self.used + height_pt <= self.height:
            self.used += height_pt
        elif keep_together or self.used == 0:
            self.page += 1
            self.used = min(height_pt, self.height)
        else:
            total = self.used + height_pt
            self.page += int(total // self.height)
            self.used = total % self.height

    def text(self, text):
        for line in _lines(text):
            self.add(math.ceil(len(line) / self.chars) * self.line)

    def heading(self):
        # keep_with_next: heading jumps to the next page together with 2 lines of text
        if self.used + 3 * self.line > self.height:
            self.page += 1
            self.used = 0.0
        self.add(self.line)

    def code(self, code):
        rows = sum(max(1, math.ceil(len(l.expandtabs(4)) / self.code_chars)) for l in code.split('\n'))
        self.add(self.line, keep_together=True)
        self.add(rows * self.code_line)

    def image(self, height_emu):
        self.add(height_emu / 12700 + self.line, keep_together=True)

    def new_page(self):
        if self.used > 0:
            self.page += 1
            self.used = 0.0


_lines = text_lines


def _insert_before_successors(parent, element, successor_tags):
    """Insert element respecting OOXML schema order (Word rejects out-of-order children)."""
    for child in parent:
        if child.tag in successor_tags:
            child.addprevious(element)
            return
    parent.append(element)


def _add_field(paragraph, instruction, cached_text, size=None):
    """Simple field (PAGE, PAGEREF ...) with a cached value shown until Word updates it."""
    runs = []
    for kind in ('begin', 'instr', 'separate', 'text', 'end'):
        run = paragraph.add_run()
        set_font(run, size=size)
        if kind == 'instr':
            el = OxmlElement('w:instrText')
            el.set(qn('xml:space'), 'preserve')
            el.text = f' {instruction} '
            run._r.append(el)
        elif kind == 'text':
            run.text = cached_text
        else:
            el = OxmlElement('w:fldChar')
            el.set(qn('w:fldCharType'), kind)
            run._r.append(el)
        runs.append(run)
    return runs


def _set_font_name(rpr_owner, name):
    """font.name only sets ascii/hAnsi; also pin eastAsia/cs so theme fonts don't leak in."""
    rpr_owner.font.name = name
    rFonts = rpr_owner.element.rPr.rFonts
    for attr in ('w:eastAsia', 'w:cs'):
        rFonts.set(qn(attr), name)
    for attr in ('w:asciiTheme', 'w:hAnsiTheme', 'w:eastAsiaTheme', 'w:cstheme'):
        rFonts.attrib.pop(qn(attr), None)


def set_font(run, size=None, bold=False, name='Times New Roman'):
    _set_font_name(run, name)
    run.font.size = Pt(size or _layout().font_pt)
    run.bold = bold


def create_base_doc(style=None):
    document = Document()
    layout = _layout()
    top, right, bottom, left = layout.margins_mm
    if style:
        right = style.right_margin_mm
    page_pt = style.page_number_pt if style else layout.font_pt

    section = document.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(left)
    section.right_margin = Mm(right)
    section.top_margin = Mm(top)
    section.bottom_margin = Mm(bottom)

    normal = document.styles['Normal']
    _set_font_name(normal, 'Times New Roman')
    normal.font.size = Pt(layout.font_pt)
    normal.paragraph_format.line_spacing = layout.line_spacing
    normal.paragraph_format.first_line_indent = Cm(layout.indent_cm)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if layout.justify else WD_ALIGN_PARAGRAPH.LEFT
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    # "забороняється переносити останній рядок абзацу на наступну сторінку"
    normal.paragraph_format.widow_control = True
    lang = OxmlElement('w:lang')
    lang.set(qn('w:val'), doc_locale.WORD_LANG[_loc().language])
    normal.element.get_or_add_rPr().append(lang)

    # Default heading styles are blue Calibri Light — make them plain black TNR
    for level in (1, 2, 3, 4):
        style = document.styles[f'Heading {level}']
        _set_font_name(style, 'Times New Roman')
        style.font.size = Pt(layout.font_pt)
        style.font.bold = True
        style.font.italic = False
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_before = Pt(0)
        style.paragraph_format.space_after = Pt(0)
        style.paragraph_format.line_spacing = layout.line_spacing

    # "toc N" are Word's built-in TOC entry styles; Word reuses them when it rebuilds the TOC
    for level in (1, 2, 3):
        style = document.styles.add_style(f'toc {level}', WD_STYLE_TYPE.PARAGRAPH)
        style.element.set(qn('w:styleId'), f'TOC{level}')
        style.base_style = normal
        style.paragraph_format.first_line_indent = Cm(0)
        style.paragraph_format.left_indent = Cm((level - 1) * 0.5)
        style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        style.paragraph_format.tab_stops.add_tab_stop(Mm(210 - left - right), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)

    _add_page_numbers(section, page_pt)

    # Ask Word to refresh the TOC / page numbers when the file is opened
    update = OxmlElement('w:updateFields')
    update.set(qn('w:val'), 'true')
    _insert_before_successors(document.settings.element, update, {
        qn(f'w:{t}') for t in (
            'hdrShapeDefaults', 'footnotePr', 'endnotePr', 'compat', 'docVars', 'rsids',
            'attachedSchema', 'themeFontLang', 'clrSchemeMapping', 'doNotIncludeSubdocsInStats',
            'doNotAutoCompressPictures', 'forceUpgrade', 'captions', 'readModeInkLockDown',
            'smartTagType', 'shapeDefaults', 'doNotEmbedSmartTags', 'decimalSymbol', 'listSeparator',
        )
    } | {'{http://schemas.openxmlformats.org/officeDocument/2006/math}mathPr',
         '{http://schemas.openxmlformats.org/schemaLibrary/2006/main}schemaLibrary'})

    return document


def _page_number_paragraph(section):
    """Where the page number goes: the top right corner (ДСТУ, APA) or the bottom centre."""
    if _layout().page_number == "bottom-center":
        paragraph = section.footer.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    else:
        paragraph = section.header.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.line_spacing = 1.0
    return paragraph


def _add_page_numbers(section, size=None):
    """The title page is counted but not numbered."""
    section.different_first_page_header_footer = True
    section.first_page_header.is_linked_to_previous = False
    section.first_page_footer.is_linked_to_previous = False
    _add_field(_page_number_paragraph(section), 'PAGE', '2', size=size)


def _centered(document, text, bold=False, size=None):
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    if text:
        run = p.add_run(text)
        set_font(run, size=size, bold=bold)
    return p


def _remove_table_borders(table):
    tbl = table._tbl
    tblPr = tbl.tblPr
    if tblPr is None:
        tblPr = OxmlElement('w:tblPr')
        tbl.insert(0, tblPr)
    for old in tblPr.findall(qn('w:tblBorders')):
        tblPr.remove(old)
    tblBorders = OxmlElement('w:tblBorders')
    for name in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        el = OxmlElement(f'w:{name}')
        el.set(qn('w:val'), 'none')
        el.set(qn('w:sz'), '0')
        el.set(qn('w:space'), '0')
        el.set(qn('w:color'), 'auto')
        tblBorders.append(el)
    _insert_before_successors(tblPr, tblBorders, {
        qn(f'w:{t}') for t in ('shd', 'tblLayout', 'tblCellMar', 'tblLook', 'tblCaption', 'tblDescription')
    })


def _hint(document, text):
    """Small caption under a title page field: "(тема реферату)"."""
    p = _centered(document, text, size=_layout().hint_pt)
    p.paragraph_format.line_spacing = 1.0
    return p


def _field_line(document, label, value, aligned=False):
    """«label ______value______» — the value underlined to the right margin
    (underlined tabs draw the line, as in the usual Word templates)."""
    p = document.add_paragraph()
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    stops = p.paragraph_format.tab_stops
    width = _layout().text_width_mm
    stops.add_tab_stop(Mm(width * 0.575) if label or aligned else Mm(width / 2), WD_TAB_ALIGNMENT.CENTER)
    stops.add_tab_stop(_text_width(), WD_TAB_ALIGNMENT.RIGHT)
    if label:
        set_font(p.add_run(f"{label} "))
    for text in ("\t", value or "", "\t"):
        run = p.add_run(text)
        set_font(run)
        run.underline = True
    return p


def _aligned(document, text, align="center", size=None, bold=False):
    p = _centered(document, text, bold=bold, size=size)
    if align == "left":
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    return p


def _title_page_lines():
    """Body lines that fit on the title page before its last line (27 for ДСТУ)."""
    layout = _layout()
    return round(layout.text_height_mm * 72 / 25.4 / layout.line_pt * 0.895)


def add_title_page(document, report, student_name=""):
    """Draws the report's title page template (services/templates.py)."""
    used, push = 0.0, None
    font_pt = _layout().font_pt
    for el in resolve_title_page(report):
        kind = el["t"]
        if kind == "line":
            _aligned(document, el["text"], el["align"], el["size"], el["bold"])
            used += el["size"] / font_pt
        elif kind == "blank":
            for _ in range(el["n"]):
                _centered(document, "")
            used += el["n"]
        elif kind == "field":
            _field_line(document, el["label"], el["value"], aligned=el.get("indent", False))
            used += 1
            if el.get("hint"):
                _hint(document, el["hint"])
                used += 0.5
        elif kind == "columns":
            rows = max(len(el["left"]), len(el["right"]))
            table = document.add_table(rows=rows, cols=2)
            _remove_table_borders(table)
            for col, lines in enumerate((el["left"], el["right"])):
                for row, text in enumerate(lines):
                    para = table.cell(row, col).paragraphs[0]
                    para.paragraph_format.first_line_indent = Cm(0)
                    para.paragraph_format.space_before = Pt(0)
                    para.paragraph_format.space_after = Pt(0)
                    set_font(para.add_run(text))
            used += rows
        elif kind == "push":
            push = _centered(document, "")
            used += 1
    # "push": blank lines so that what follows ends up at the bottom of the page
    if push is not None:
        for _ in range(max(0, int(_title_page_lines() - used))):
            filler = push.insert_paragraph_before()
            filler.paragraph_format.first_line_indent = Cm(0)
    document.add_page_break()


def _underlined_line(document, label, value, hint=None, center_value=True):
    """«label ___value___» with the value underlined to the right margin; long values wrap."""
    p = document.add_paragraph()
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.tab_stops.add_tab_stop(_text_width(), WD_TAB_ALIGNMENT.RIGHT)
    if label:
        set_font(p.add_run(f"{label} "))
    for text in ((" ", value or "", "\t") if not center_value else ("\t", value or "", "\t")):
        run = p.add_run(text)
        set_font(run)
        run.underline = True
    if center_value:
        p.paragraph_format.tab_stops.add_tab_stop(Mm(95), WD_TAB_ALIGNMENT.CENTER)
    if hint:
        _hint(document, hint)
    return p


def add_task_sheet(document, report):
    """ЗАВДАННЯ НА КУРСОВИЙ ПРОЄКТ — the page after the title page (методичка, додаток А)."""
    words = course_words(report)
    head = task_heading_lines(report)
    _centered(document, head["institution"])
    for label, value in head["fields"]:
        _underlined_line(document, label, value)
    p = document.add_paragraph()
    p.paragraph_format.first_line_indent = Cm(0)
    for text, underline in head["course_line"]:
        run = p.add_run(text)
        set_font(run)
        run.underline = underline
    _centered(document, "")
    _centered(document, "ЗАВДАННЯ", bold=True)
    _centered(document, words["task_title"], bold=True)
    _underlined_line(document, head["student_label"], head["student_full"], hint="(прізвище, ім’я, по батькові)")
    for n, (label, value) in enumerate(task_fields(report), start=1):
        _underlined_line(document, f"{n}. {label}", value, center_value=False)
    document.add_page_break()


def add_calendar_plan(document, report):
    words = course_words(report)
    _centered(document, "КАЛЕНДАРНИЙ ПЛАН", bold=True)
    _centered(document, "")
    rows = calendar_rows(report)
    table = document.add_table(rows=len(rows) + 1, cols=4)
    table.style = document.styles['Table Grid']
    for c, text in enumerate(("№", f"Назви етапів {words['genitive']}", "Строк виконання етапів роботи", "Примітка")):
        _cell_text(table.cell(0, c), text, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _repeat_header(table.rows[0])
    for r, row in enumerate(rows, start=1):
        for c, text in enumerate((row["no"], row["stage"], row["deadline"], row["note"])):
            _cell_text(table.cell(r, c), text, align=WD_ALIGN_PARAGRAPH.CENTER if c in (0, 2) else WD_ALIGN_PARAGRAPH.LEFT)
    _centered(document, "")
    _underlined_line(document, "Дата видачі завдання:", (report_meta_value(report, "issue_date")))
    _centered(document, "")
    signers = [("Студент:", (getattr(report, "student_name", "") or "").split("\n")[0].strip())]
    signers += [("Керівник роботи:", t) for t in supervisors(report)]
    sign = document.add_table(rows=len(signers) * 2, cols=3)
    _remove_table_borders(sign)
    for k, (label, name) in enumerate(signers):
        _cell_text(sign.cell(2 * k, 0), label, size=14)
        _cell_text(sign.cell(2 * k, 1), "______________", size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
        _cell_text(sign.cell(2 * k, 2), name, size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
        _cell_text(sign.cell(2 * k + 1, 1), "(підпис)", size=10, align=WD_ALIGN_PARAGRAPH.CENTER)
        _cell_text(sign.cell(2 * k + 1, 2), "(посада, прізвище, ініціали)" if k else "(прізвище, ініціали)",
                   size=10, align=WD_ALIGN_PARAGRAPH.CENTER)
    document.add_page_break()


END_BOOKMARK = "_TocEnd"          # the end of the document: its page is the number of pages
_PAGES_MARK = "\u2063987654\u2063"  # where the counts line of the РЕФЕРАТ takes the pages field


def _bookmark(paragraph, name, bm_id):
    start = OxmlElement('w:bookmarkStart')
    start.set(qn('w:id'), str(bm_id))
    start.set(qn('w:name'), name)
    end = OxmlElement('w:bookmarkEnd')
    end.set(qn('w:id'), str(bm_id))
    paragraph._p.append(start)
    paragraph._p.append(end)


def add_abstract(document, report, counts, pages_estimate, english=False, page_break=True):
    """РЕФЕРАТ of a thesis: the counts line (its pages a PAGEREF to the end of the document, so Word
    and the PDF layout give the real number), the key words, the text. english: its ABSTRACT in English."""
    title = doc_locale.TEXT["en"]["abstract"] if english else _loc().text["abstract"]
    _centered(document, title.upper() if _layout().h1_upper else title, bold=True)
    _centered(document, "")
    line = abstract_counts_line(report, {**counts, "pages": _PAGES_MARK}, "en" if english else "")
    before, _, after = line.partition(_PAGES_MARK)
    p = document.add_paragraph()
    set_font(p.add_run(before))
    _add_field(p, f'PAGEREF {END_BOOKMARK} \\h', str(pages_estimate))
    set_font(p.add_run(after))
    keywords = abstract_keywords(report, english)
    if keywords:
        set_font(document.add_paragraph().add_run(keywords))
    for text in abstract_paragraphs(report, english):
        add_paragraph_text(document, text)
    if page_break:
        document.add_page_break()


def count_task_sheet_as_one_page(document):
    """The calendar plan is the back of the task sheet: numbering goes on from it as from page 3
    (title 1, the task sheet 2). A section that restarts at 3 begins after the plan."""
    _drop_trailing_page_break(document)
    _restart_numbering(document.add_section(WD_SECTION.NEW_PAGE), 3)


def _restart_numbering(section, start):
    number_type = OxmlElement('w:pgNumType')
    number_type.set(qn('w:start'), str(start))
    successors = {qn(t) for t in ('w:cols', 'w:formProt', 'w:vAlign', 'w:noEndnote', 'w:titlePg',
                                    'w:textDirection', 'w:bidi', 'w:rtlGutter', 'w:docGrid',
                                    'w:printerSettings', 'w:sectPrChange')}
    _insert_before_successors(section._sectPr, number_type, successors)


def add_table_of_contents(document, page_break=True):
    """Adds the ЗМІСТ title and returns a placeholder paragraph; entries are filled in by
    fill_table_of_contents() once the body is built and heading pages are known."""
    title = _loc().text["contents"]
    _centered(document, title.upper() if _layout().h1_upper else title, bold=True)
    placeholder = document.add_paragraph()
    if page_break:
        document.add_page_break()
    return placeholder


def _drop_trailing_page_break(document):
    """Removes the last paragraph if it is only a page break."""
    last = document.element.body[-1]
    if last.tag == qn('w:sectPr'):
        last = last.getprevious()
    if last is not None and last.tag == qn('w:p') and not "".join(last.itertext()).strip() \
            and last.find('.//' + qn('w:br')) is not None:
        last.getparent().remove(last)


def start_numbered_section(document, size=None, restart=None):
    """Essay / course work: the title page (task, calendar plan) and ЗМІСТ are counted
    but not numbered — numbers start with the first page after ЗМІСТ (or with ЗМІСТ or the
    РЕФЕРАТ, course_pages.numbers_start). A new section without the page number field before
    it does that. restart: the number of its first page (the back of the task sheet is not
    counted), else the count goes on."""
    first = document.sections[0]
    for p in first.header.paragraphs + first.footer.paragraphs:
        for r in list(p._p):
            if r.tag == qn('w:r'):
                p._p.remove(r)
    first.different_first_page_header_footer = False
    body = document.add_section(WD_SECTION.NEW_PAGE)
    for copied in body._sectPr.findall(qn('w:pgNumType')):     # copied from a section before: go on
        body._sectPr.remove(copied)
    if restart:
        _restart_numbering(body, restart)
    body.header.is_linked_to_previous = False
    body.footer.is_linked_to_previous = False
    body.different_first_page_header_footer = False
    _add_field(_page_number_paragraph(body), 'PAGE', '3', size=size)


def fill_table_of_contents(placeholder, headings):
    """headings: list of (text, level, bookmark, page). Mirrors the XML Word itself writes:
    one TOC field spanning all entry paragraphs, each entry a hyperlink with a PAGEREF."""
    entries = []
    for text, level, bookmark, page in headings:
        p = placeholder.insert_paragraph_before(style=f'toc {level}')
        runs = [p.add_run(text), p.add_run('\t')]
        for run in runs:
            set_font(run)
        runs += _add_field(p, f'PAGEREF {bookmark} \\h', str(page))

        link = OxmlElement('w:hyperlink')
        link.set(qn('w:anchor'), bookmark)
        link.set(qn('w:history'), '1')
        for run in runs:
            link.append(run._r)
        p._p.append(link)
        entries.append(p)

    first, last = entries[0], entries[-1]
    field_start = []
    for kind in ('begin', 'instr', 'separate'):
        r = OxmlElement('w:r')
        if kind == 'instr':
            el = OxmlElement('w:instrText')
            el.set(qn('xml:space'), 'preserve')
            el.text = ' TOC \\o "1-3" \\h \\z \\u '
        else:
            el = OxmlElement('w:fldChar')
            el.set(qn('w:fldCharType'), kind)
        r.append(el)
        field_start.append(r)
    hyperlink = first._p.find(qn('w:hyperlink'))
    for r in field_start:
        hyperlink.addprevious(r)

    r_end = OxmlElement('w:r')
    fc = OxmlElement('w:fldChar')
    fc.set(qn('w:fldCharType'), 'end')
    r_end.append(fc)
    last._p.append(r_end)

    placeholder._p.getparent().remove(placeholder._p)


def add_heading(document, text, level=1, bookmark=None, new_page=False, space_after=0, space_before=0, subtitle="",
                upper=None):
    """Use Word built-in heading styles so the TOC field picks them up.
    space_after / space_before are blank lines (essay: 1 after; course: 2 after a section
    heading, 1 before a subsection). Capitals, alignment and indents follow the standard."""
    layout = _layout()
    upper = layout.h1_upper if upper is None else upper
    paragraph = document.add_paragraph(style=f'Heading {level}')
    paragraph.paragraph_format.space_before = Pt(_line_pt() * int(space_before))
    paragraph.paragraph_format.space_after = Pt(_line_pt() * int(space_after))
    paragraph.paragraph_format.page_break_before = new_page
    paragraph.paragraph_format.keep_with_next = True

    if level == 1:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if layout.h1_align == "center" else WD_ALIGN_PARAGRAPH.LEFT
        paragraph.paragraph_format.first_line_indent = Cm(0)
        run = paragraph.add_run(text.upper() if upper else text)
        if subtitle:  # appendix: "ДОДАТОК А" and its name on the next line
            run.add_break()
            set_font(paragraph.add_run(subtitle), bold=True)
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        paragraph.paragraph_format.first_line_indent = Cm(layout.indent_cm if layout.sub_indent else 0)
        run = paragraph.add_run(text)

    set_font(run, bold=True)
    if level >= 3 and layout.h3_italic:
        run.italic = True

    if bookmark:
        bm_id = str(int(bookmark.removeprefix('_Toc')))
        start = OxmlElement('w:bookmarkStart')
        start.set(qn('w:id'), bm_id)
        start.set(qn('w:name'), bookmark)
        end = OxmlElement('w:bookmarkEnd')
        end.set(qn('w:id'), bm_id)
        run._r.addprevious(start)
        run._r.addnext(end)
    return paragraph


def _append_math(paragraph, latex):
    """Inline Word equation; a formula that cannot be converted is kept as LaTeX text."""
    try:
        paragraph._p.append(latex_to_omml(latex))
    except FormulaError:
        run = paragraph.add_run(latex)
        set_font(run, name='Cambria Math')
        run.italic = True


def add_paragraph_text(document, text, where_flush=False):
    """Each non-empty line becomes its own paragraph: manual line breaks inside a
    justified paragraph make Word stretch the line across the full width.
    $...$ inside a line becomes an inline Word equation. where_flush: the text follows a
    formula and its «де …» line starts without the paragraph indent."""
    paragraph = None
    lines = _lines(text)
    for n, (line, extra) in enumerate(zip(lines, extra_indents(lines))):
        paragraph = document.add_paragraph()
        if where_flush and n == 0 and is_where_line(line):
            paragraph.paragraph_format.first_line_indent = Cm(0)
        elif extra:            # an item of a nested list: one paragraph indent further per level
            paragraph.paragraph_format.first_line_indent = Cm(_layout().indent_cm * (1 + extra))
        for kind, value in split_inline(line):
            if kind == "math":
                _append_math(paragraph, value)
            elif value:
                set_font(paragraph.add_run(bind_units(value)))
    return paragraph


def _math_width_mm(latex):
    """About how wide a formula is in the document (measured on its SVG drawing)."""
    try:
        return latex_to_svg(latex)[1] * 25.4 / 96 * _layout().font_pt / 14
    except FormulaError:
        return len(latex) * 2.0


def add_formula(document, latex, number, spaced=True):
    """Display formula: centred, its number "(2.1)" at the right margin (методичка). A formula
    of several lines is a paragraph per line, the number on the last one; aligned lines (&) are
    set by a right tab stop at the alignment point and a left one just after it."""
    rows = formula_rows(latex)
    if rows:
        return _add_formula_rows(document, rows, number, spaced)
    p = document.add_paragraph()
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt.space_before = Pt(_line_pt()) if spaced else Pt(6)
    fmt.space_after = Pt(_line_pt()) if spaced else Pt(6)
    fmt.tab_stops.add_tab_stop(Mm(_layout().text_width_mm / 2), WD_TAB_ALIGNMENT.CENTER)
    fmt.tab_stops.add_tab_stop(_text_width(), WD_TAB_ALIGNMENT.RIGHT)
    set_font(p.add_run("\t"))
    _append_math(p, latex)
    if number:
        set_font(p.add_run(f"\t({number})"))
    return p


def _add_formula_rows(document, rows, number, spaced):
    centre = _layout().text_width_mm / 2
    aligned = len(rows[0]) == 2
    if aligned:       # the block is centred as a whole, as LaTeX does: the point sits off-centre
        left = max(_math_width_mm(row[0]) for row in rows if row[0]) if any(row[0] for row in rows) else 0
        right = max(_math_width_mm(row[1]) for row in rows if row[1]) if any(row[1] for row in rows) else 0
        # the space LaTeX puts before a relation (5 mu ≈ 0.28 em); Word would show an empty {} as a box
        gap = 0.28 * _layout().font_pt * 25.4 / 72
        point = min(max(centre + (left - right - gap) / 2, 10), _layout().text_width_mm - 20)
    p = None
    for k, row in enumerate(rows):
        last = k == len(rows) - 1
        p = document.add_paragraph()
        fmt = p.paragraph_format
        fmt.first_line_indent = Cm(0)
        fmt.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fmt.space_before = (Pt(_line_pt()) if spaced else Pt(6)) if k == 0 else Pt(3)
        fmt.space_after = (Pt(_line_pt()) if spaced else Pt(6)) if last else Pt(0)
        fmt.keep_with_next = not last                     # the lines stay on one page
        if aligned:
            fmt.tab_stops.add_tab_stop(Mm(point), WD_TAB_ALIGNMENT.RIGHT)
            fmt.tab_stops.add_tab_stop(Mm(point + gap), WD_TAB_ALIGNMENT.LEFT)
        else:
            fmt.tab_stops.add_tab_stop(Mm(centre), WD_TAB_ALIGNMENT.CENTER)
        fmt.tab_stops.add_tab_stop(_text_width(), WD_TAB_ALIGNMENT.RIGHT)
        set_font(p.add_run("\t"))
        if aligned:
            if row[0]:
                _append_math(p, row[0])
            set_font(p.add_run("\t"))
            if row[1]:
                _append_math(p, row[1])
        else:
            _append_math(p, row[0])
        if last and number:
            set_font(p.add_run(f"\t({number})"))
    return p


def _cell_text(cell, text, bold=False, size=None, align=WD_ALIGN_PARAGRAPH.LEFT):
    size = size or _layout().table_pt
    para = cell.paragraphs[0]
    para.paragraph_format.first_line_indent = Cm(0)
    para.paragraph_format.line_spacing = 1.0
    para.paragraph_format.alignment = align
    for kind, value in split_inline(text or ""):
        if kind == "math":
            _append_math(para, value)
        elif value:
            set_font(para.add_run(bind_units(value)), size=size, bold=bold)
    return para


def _repeat_header(row):
    """Header row repeats on every page the table continues to."""
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement('w:tblHeader')
    el.set(qn('w:val'), 'true')
    tr_pr.append(el)


TABLE_BOOKMARK_ID = 800000         # + the table's number in the document: ids of the tables' bookmarks


def add_table(document, number, caption, rows, header=1, spaced=False, key=None, key_id=0):
    """«Таблиця 1.1 – Назва» above the table on the left (методичка), header row bold
    and repeated on continuation pages. key: the bookmark of the caption — the PDF layout
    tells by it where the table goes on to the next page (apply_toc_pages)."""
    cap = document.add_paragraph()
    align = _layout().table_caption_align
    cap.paragraph_format.first_line_indent = Cm(_layout().indent_cm if align == "indent" else 0)
    cap.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER if align == "center" else WD_ALIGN_PARAGRAPH.LEFT
    cap.paragraph_format.keep_with_next = True
    if spaced:
        cap.paragraph_format.space_before = Pt(_line_pt())
    set_font(cap.add_run(_loc().caption("table", number, caption)))
    if key:
        _bookmark(cap, key, TABLE_BOOKMARK_ID + key_id)

    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = document.styles['Table Grid']
    for r, row in enumerate(rows):
        is_head = r < header
        for c, text in enumerate(row):
            _cell_text(table.cell(r, c), text, bold=is_head,
                       align=WD_ALIGN_PARAGRAPH.CENTER if is_head else WD_ALIGN_PARAGRAPH.LEFT)
        if is_head:
            _repeat_header(table.rows[r])
    if spaced:  # "після таблиці — пустий рядок"
        after = document.add_paragraph()
        after.paragraph_format.line_spacing = 1.0
    return table


def add_abbreviations(document, rows):
    """СКОРОЧЕННЯ ТА УМОВНІ ПОЗНАКИ: a column in alphabetical order, the abbreviation on the left and
    what it stands for on the right — a table without borders, in the body text's font and spacing."""
    table = document.add_table(rows=len(rows), cols=2)
    _remove_table_borders(table)
    table.autofit = False
    widths = (Mm(_layout().text_width_mm * 0.3), Mm(_layout().text_width_mm * 0.7))
    for r, (short, meaning) in enumerate(rows):
        for c, text in enumerate((short, meaning)):
            cell = table.cell(r, c)
            cell.width = widths[c]
            para = cell.paragraphs[0]
            para.paragraph_format.first_line_indent = Cm(0)
            para.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
            for kind, value in split_inline(text):
                if kind == "math":
                    _append_math(para, value)
                elif value:
                    set_font(para.add_run(bind_units(value)))
    return table


def add_references(document, items):
    paragraph = None
    for n, item in enumerate(items, start=1):
        paragraph = document.add_paragraph()
        set_font(paragraph.add_run(_loc().reference(n, item)))
    return paragraph

def add_listing(document, code, listing_number, title):
    caption = document.add_paragraph()
    caption_run = caption.add_run(_loc().caption("listing", listing_number, title))
    set_font(caption_run)
    caption.paragraph_format.first_line_indent = Cm(0)
    caption.paragraph_format.keep_with_next = True

    code_paragraph = document.add_paragraph()
    code_run = code_paragraph.add_run(code.replace('\r\n', '\n').rstrip('\n'))
    set_font(code_run, size=_layout().code_pt, name='Courier New')
    code_paragraph.paragraph_format.first_line_indent = Cm(0)
    code_paragraph.paragraph_format.line_spacing = 1.0
    code_paragraph.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    return code_paragraph


def image_size(image_path):
    """5 inches wide, but tall screenshots are capped so they fit on one page."""
    img = Image.from_file(image_path)
    height = int(IMAGE_WIDTH * img.px_height / img.px_width)
    if height > IMAGE_MAX_HEIGHT:
        return {'height': IMAGE_MAX_HEIGHT}
    return {'width': IMAGE_WIDTH}


def image_height(image_path):
    img = Image.from_file(image_path)
    size = image_size(image_path)
    return size.get('height') or int(IMAGE_WIDTH * img.px_height / img.px_width)


def add_image(document, image_path, image_number, caption_text, spaced=False, legend=""):
    """The figure, its explanatory data (legend) under it, then «Рисунок N – Назва» (ДСТУ 3008:2015)."""
    img_paragraph = document.add_paragraph()
    if spaced:  # essay: blank line before the figure and after its caption
        img_paragraph.paragraph_format.space_before = Pt(_line_pt())
    img_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    img_paragraph.paragraph_format.first_line_indent = Cm(0)
    img_paragraph.paragraph_format.line_spacing = 1.0
    img_paragraph.paragraph_format.keep_with_next = True
    run = img_paragraph.add_run()
    run.add_picture(image_path, **image_size(image_path))

    for line in _lines(legend):
        p = document.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.keep_with_next = True
        for kind, value in split_inline(line):
            if kind == "math":
                _append_math(p, value)
            elif value:
                set_font(p.add_run(bind_units(value)))

    caption = document.add_paragraph()
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.first_line_indent = Cm(0)
    caption_run = caption.add_run(_loc().caption("figure", image_number, caption_text))
    set_font(caption_run)
    if spaced:
        caption.paragraph_format.space_after = Pt(_line_pt())
    return caption

def add_page_image(document, image_path):
    """A page of a document inserted as an appendix: on a page of its own, as large as the text area
    allows (the page number stays in its corner and goes on counting)."""
    img = Image.from_file(image_path)
    layout = _layout()
    width_mm, height_mm = layout.text_width_mm, layout.text_height_mm - 8     # one line spare for Word
    scale = min(width_mm / max(img.px_width, 1), height_mm / max(img.px_height, 1))
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.page_break_before = True
    p.add_run().add_picture(image_path, width=Mm(img.px_width * scale))
    return p


def continued_labels(report, images=None) -> list:
    """«Продовження таблиці N» of every table of the document, in order."""
    with doc_locale.build_scope(report):
        loc = doc_locale.current()
        return [loc.continued(b.number) for b in iter_report_blocks(report, images) if isinstance(b, Table)]


def _split_tables(document, pages, labels):
    """A table the PDF breaks across pages is split the same way: the part on the next page
    starts a new page with «Продовження таблиці N» above it and the header rows repeated."""
    for start in list(document.element.body.iter(qn('w:bookmarkStart'))):
        name = start.get(qn('w:name')) or ''
        if not (name.startswith('_TocT') and name[5:].isdigit()):
            continue
        n = int(name[5:])
        cap, tbl = start.getparent(), start.getparent().getnext()
        if tbl is None or tbl.tag != qn('w:tbl') or not 0 < n <= len(labels):
            continue
        rows = tbl.findall(qn('w:tr'))
        header = [tr for tr in rows if tr.find(qn('w:trPr') + '/' + qn('w:tblHeader')) is not None]
        breaks, last = [], None
        for r in range(len(header), len(rows)):
            page = pages.get(f"{name}R{r}")
            if page is None:
                continue
            if last is not None and page != last:
                breaks.append(r)
            last = page
        for r in reversed(breaks):
            part = OxmlElement('w:tbl')
            for child in tbl:
                if child.tag in (qn('w:tblPr'), qn('w:tblGrid')):
                    part.append(deepcopy(child))
            for tr in header:
                part.append(deepcopy(tr))
            for tr in rows[r:]:
                if tr.getparent() is tbl:
                    part.append(tr)
            label = OxmlElement('w:p')
            ppr = cap.find(qn('w:pPr'))
            if ppr is not None:
                label.append(deepcopy(ppr))
            paragraph = Paragraph(label, None)
            paragraph.paragraph_format.page_break_before = True
            paragraph.paragraph_format.space_before = Pt(0)
            set_font(paragraph.add_run(labels[n - 1]))
            tbl.addnext(label)
            label.addnext(part)


def apply_toc_pages(docx_path, pages, continued=()):
    """Replace the estimated page numbers cached in the TOC with the ones from the
    PDF layout (pdf_builder), so Word no longer needs to update fields; tables are
    split where the PDF breaks them (continued: continued_labels())."""
    document = Document(docx_path)
    if continued:
        _split_tables(document, pages, continued)
    for instr in document.element.body.iter(qn('w:instrText')):
        parts = (instr.text or '').split()
        if len(parts) < 2 or parts[0] != 'PAGEREF' or parts[1] not in pages:
            continue
        # The cached result is the first text run after the field's "separate" mark
        run, separated = instr.getparent().getnext(), False
        while run is not None:
            fld = run.find(qn('w:fldChar'))
            kind = fld.get(qn('w:fldCharType')) if fld is not None else None
            if kind == 'end':
                break
            if kind == 'separate':
                separated = True
            elif separated and run.find(qn('w:t')) is not None:
                run.find(qn('w:t')).text = str(pages[parts[1]])
                break
            run = run.getnext()

    for update in document.settings.element.findall(qn('w:updateFields')):
        document.settings.element.remove(update)
    document.save(docx_path)


def _build_document(report, images, student_name):
    style = doc_style(report)
    spaced = style.spaced_blocks
    document = create_base_doc(style)
    add_title_page(document, report, student_name)
    front_pages = 1
    # the first page with a number, when the front pages carry none: after ЗМІСТ, ЗМІСТ or the РЕФЕРАТ
    start = numbers_start(report) if style.numbers_from_body else None
    one_page_task = False
    if wants_task_sheet(report):
        add_task_sheet(document, report)
        add_calendar_plan(document, report)
        if task_sheet_as_one_page(report):
            one_page_task = True
            if start != "abstract":         # else the numbered section below restarts at 3 itself
                count_task_sheet_as_one_page(document)
            front_pages += 1
        else:
            front_pages += 2
    abstract = None
    if is_thesis(report):
        if start == "abstract":
            _drop_trailing_page_break(document)
            start_numbered_section(document, style.page_number_pt, restart=3 if one_page_task else None)
        abstract = document.paragraphs[-1] if document.paragraphs else None
        front_pages += 2 if english_abstract(report) else 1
    toc = wants_toc(report)
    toc_placeholder = None
    if toc and start == "body":
        toc_placeholder = add_table_of_contents(document, page_break=False)
        start_numbered_section(document, style.page_number_pt)
    elif toc and start == "contents":
        # the РЕФЕРАТ (put in later, before this break) ends without a page break of its own; without it
        # the page break before the section break would leave a blank page (with it, it is the РЕФЕРАТ's place)
        if abstract is None:
            _drop_trailing_page_break(document)
        start_numbered_section(document, style.page_number_pt)
        toc_placeholder = add_table_of_contents(document)
    elif toc:
        toc_placeholder = add_table_of_contents(document)
    elif start == "body":
        # the section break starts the new page itself: the page break before it would leave one blank
        _drop_trailing_page_break(document)
        start_numbered_section(document, style.page_number_pt)

    # Body starts after the front pages and the TOC page(s)
    blocks = list(iter_report_blocks(report, images))
    tables = 0
    pages = PageEstimator(start_page=front_pages + 1)
    if toc:
        toc_lines = 2 + sum(1 for b in blocks if isinstance(b, Heading) and b.in_toc)
        pages.page += math.ceil(toc_lines * pages.line / pages.height)
    toc_headings = []

    for block in blocks:
        if isinstance(block, Heading):
            if block.new_page:
                pages.new_page()
            if block.space_before:
                pages.add(pages.line * block.space_before)
            pages.heading()
            if block.space_after:
                pages.add(pages.line * block.space_after)
            if block.in_toc:
                toc_headings.append((block.toc_text, block.level, block.bookmark, pages.page))
            add_heading(document, block.text, level=block.level, bookmark=block.bookmark,
                        new_page=block.new_page, space_after=block.space_after,
                        space_before=block.space_before, subtitle=block.subtitle, upper=block.upper)
        elif isinstance(block, Text):
            add_paragraph_text(document, block.text,
                               where_flush=block.after_formula and not style.locale.layout.formula_where_indent)
            pages.text(block.text)
        elif isinstance(block, Listing):
            add_listing(document, block.code, block.number, block.title)
            pages.code(block.code)
        elif isinstance(block, Figure) and block.full_page:
            add_page_image(document, block.path)
            pages.new_page()
            pages.add(pages.height)
        elif isinstance(block, Figure):
            add_image(document, block.path, block.number, block.caption, spaced=spaced, legend=block.legend)
            pages.image(image_height(block.path) + len(_lines(block.legend)) * 12700 * pages.line)
        elif isinstance(block, Formula):
            add_formula(document, block.latex, block.number, spaced=spaced)
            pages.add((3 if spaced else 2) * pages.line, keep_together=True)
        elif isinstance(block, Table):
            tables += 1
            add_table(document, block.number, block.caption, block.rows, block.header, spaced=spaced,
                      key=table_key(tables), key_id=tables)
            pages.add(pages.line * (len(block.rows) + (2 if spaced else 1)))
        elif isinstance(block, References):
            add_references(document, block.items)
            pages.text("\n".join(block.items))
        elif isinstance(block, Abbreviations):
            add_abbreviations(document, block.rows)
            pages.add(pages.line * len(block.rows))

    if toc_placeholder is not None:
        fill_table_of_contents(toc_placeholder, toc_headings)
    if is_thesis(report):
        _bookmark(document.paragraphs[-1], END_BOOKMARK, 999999)
        _insert_abstract(document, report, images, abstract, pages.page, last_break=start != "contents")
    return document


def _insert_abstract(document, report, images, after, pages_estimate, last_break=True):
    """The РЕФЕРАТ (and its ABSTRACT in English) goes before ЗМІСТ, but counts what follows it: built at the
    end, then moved. last_break: a page break after it (not when a section break follows it)."""
    body = document.element.body
    first_new = len(body) - (1 if body[-1].tag == qn('w:sectPr') else 0)
    counts = work_counts(report, images)
    english = english_abstract(report)
    add_abstract(document, report, counts, pages_estimate, page_break=last_break or english)
    if english:
        add_abstract(document, report, counts, pages_estimate, english=True, page_break=last_break)
    added = [el for el in list(body)[first_new:] if el.tag != qn('w:sectPr')]
    anchor = after._p if after is not None else None
    for el in added:
        if anchor is None:
            body.insert(0, el)
        else:
            anchor.addnext(el)
        anchor = el


def build_report_docx(report, images=None, student_name="", out_dir=None):
    # Language and formatting standard of this report for everything built below
    with doc_locale.build_scope(report):
        document = _build_document(report, images, student_name)

    output_dir = out_dir or os.getenv("GENERATED_DIR", "/app/generated")
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"report_{report.id}.docx")
    document.save(path)
    return path
