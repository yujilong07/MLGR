"""PDF version of the report, rendered with WeasyPrint from the same outline as the .docx.

Light enough for a small server (no LibreOffice). WeasyPrint lays the pages out itself,
so the TOC page numbers it reports are also written back into the .docx."""
import os
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.services import locale as doc_locale
from app.services.docx_builder import IMAGE_WIDTH, image_size
import itertools
import re

from app.services.content import bind_units, extra_indents, formula_rows, split_inline
from app.services.math_render import FormulaError, latex_to_svg
from app.services.course_pages import (
    abstract_counts_line, abstract_keywords, abstract_paragraphs, calendar_rows, course_words, english_abstract,
    is_thesis, numbers_start,
    report_meta_value, supervisors, task_fields, task_heading_lines, task_sheet_as_one_page, wants_task_sheet,
    wants_toc,
)
from app.services.report_outline import (
    Abbreviations, Figure, Formula, Heading, Listing, References, Table, Text, table_key,
    doc_style, is_where_line, iter_report_blocks, text_lines, work_counts,
)
from app.services.templates import resolve_title_page

EMU_PER_MM = 36000

# @@name@@ placeholders: the report's formatting standard (services/locale.py)
CSS = """
@page {
  size: A4;
  margin: @@margins@@;
  @@@pagebox@@ {
    content: counter(page);
    vertical-align: @@pagealign@@;
    @@pagepad@@
    font: @@pagept@@pt "Times New Roman", "Liberation Serif", serif;
  }
}
@page :first { @@@pagebox@@ { content: none; } }
/* «Продовження таблиці N» right above a table that goes on from the page before (ДСТУ 3008) */
@page {
  @@@contbox@@ {
    content: string(cont, start);
    vertical-align: bottom;
    text-align: @@tablecap@@;
    padding-left: @@tablecapindent@@cm;
    font: @@font@@pt/@@line@@pt "Times New Roman", "Liberation Serif", serif;
  }
}
table.grid { string-set: cont attr(data-cont); }
.table-end { string-set: cont ""; }

html { font: @@font@@pt/@@line@@pt "Times New Roman", "Liberation Serif", serif; color: #000; }
body { margin: 0; }
p { margin: 0; text-indent: @@indent@@cm; text-align: @@justify@@; orphans: 2; widows: 2; }

.title p { text-indent: 0; text-align: center; }
.title { break-after: page; }
.signatures { width: 100%; border-collapse: collapse; }
.signatures td { width: 50%; padding: 0; vertical-align: top; }
.signatures p { text-align: left; }

.toc { break-after: page; }
.toc-title { margin: 0; font-size: @@font@@pt; font-weight: bold; text-align: center; }
.toc a { display: block; color: #000; text-decoration: none; }
.toc a.l2 { padding-left: 0.5cm; }
.toc a.l3 { padding-left: 1cm; }
.toc a::after { content: leader('.') target-counter(attr(href), page); }

h1, h2, h3, h4 { margin: 0; font-size: @@font@@pt; font-weight: bold; break-after: avoid; }
h1 { text-align: @@h1align@@; }
h2, h3, h4 { text-align: left; text-indent: @@subindent@@cm; }
h3, h4 { font-style: @@h3style@@; }

.listing-caption { text-indent: 0; text-align: left; break-after: avoid; }
pre {
  margin: 0;
  font: @@codept@@pt/@@codeline@@pt "Courier New", "Liberation Mono", monospace;
  white-space: pre-wrap;
  tab-size: 4;
}

/* essay / course work: title page, task, plan and ЗМІСТ are counted but carry no page number */
@page front { @@@pagebox@@ { content: none; } }
.from-body .title, .from-body .task, .from-body .plan { page: front; }
/* …the abstract and ЗМІСТ too, unless the methodology numbers them (KindRules.numbers_start) */
.from-body:not(.num-abstract) .abstract, .from-body:not(.num-abstract):not(.num-contents) .toc { page: front; }
/* a thesis: the task and the calendar plan on its back are one sheet, numbered as one page */
@page sheet-back { counter-increment: page 0; @@@pagebox@@ { content: none; } }
.task-one .plan { page: sheet-back; }
.abstract { break-after: page; }
.abstract .abstract-title { margin: 0 0 @@line@@pt; font-weight: bold; text-align: @@h1align@@; text-indent: 0; }
.title { display: flex; flex-direction: column; height: @@titleh@@mm; }
.title .push { flex: 1; }
.field { display: flex; text-indent: 0; text-align: left; }
.field .u { flex: 1; border-bottom: 1px solid #000; text-align: center; padding: 0 4px; }
.field .lbl { padding-right: 6px; white-space: pre; }
.hint { font-size: 10pt; line-height: 12pt; }
h1.new-page { break-before: page; }
.spaced .figure { margin: @@line@@pt 0; }

.formula { display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; margin: 8pt 0; break-inside: avoid; }
.spaced .formula { margin: @@line@@pt 0; }
.formula .f { grid-column: 2; }
.formula .n { grid-column: 3; text-align: right; }
.formula svg, p svg { display: inline-block; }
/* a formula of several lines: its rows (aligned at &), the number at the level of the last one */
table.formula-rows { width: 100%; border-collapse: collapse; margin: 8pt 0; break-inside: avoid; }
.spaced table.formula-rows { margin: @@line@@pt 0; }
table.formula-rows td { padding: 0; vertical-align: baseline; white-space: nowrap; }
table.formula-rows tr + tr td { padding-top: 3pt; }
table.formula-rows .fs { width: 50%; }
table.formula-rows .fl { text-align: right; }
table.formula-rows .fr { text-align: left; }
table.formula-rows .fc { text-align: center; }
table.formula-rows .n { text-align: right; }
table.formula-rows svg { display: inline-block; }
.latex-src { font-family: "Cambria Math", "Liberation Serif", serif; font-style: italic; }
.refs p { text-indent: @@indent@@cm; }
table.abbr { width: 100%; border-collapse: collapse; }
table.abbr td { padding: 0; vertical-align: top; text-align: left; }
table.abbr td:first-child { width: 30%; padding-right: 6pt; }

.table-caption { text-indent: @@tablecapindent@@cm; text-align: @@tablecap@@; break-after: avoid; }
p.where { text-indent: 0; }
.spaced .table-caption { margin-top: @@line@@pt; }
table.grid { width: 100%; border-collapse: collapse; font-size: @@tablept@@pt; line-height: 1.2; }
.spaced table.grid { margin-bottom: @@line@@pt; }
table.grid td, table.grid th { border: 1px solid #000; padding: 2pt 4pt; vertical-align: top; text-align: left; font-weight: normal; }
table.grid thead th { font-weight: bold; text-align: center; }
table.grid p { text-indent: 0; text-align: inherit; }

.task, .plan { break-after: page; }
.task p, .plan p { text-indent: 0; }
.task .center, .plan .center { text-align: center; }
.task .head { font-weight: bold; text-align: center; }
.uline { display: flex; text-align: left; }
.uline .lbl { white-space: pre; padding-right: 6px; }
.uline .u { flex: 1; border-bottom: 1px solid #000; text-align: center; }
.uline.long { display: block; }
.uline.long .lbl { white-space: normal; }
.uline.long .u { display: inline; border-bottom: none; text-decoration: underline; }
.u-inline { text-decoration: underline; white-space: pre; }
table.sign { width: 100%; margin-top: 12pt; border-collapse: collapse; }
table.sign td { padding: 0 4pt; vertical-align: bottom; text-align: center; }
table.sign td:first-child { text-align: left; white-space: nowrap; }
table.sign .h td { font-size: 10pt; line-height: 12pt; vertical-align: top; }
.plan table.grid td:first-child, .plan table.grid td:nth-child(3) { text-align: center; }

.figure { break-inside: avoid; text-align: center; }
.figure img { display: block; margin: 0 auto; }
.figure p { text-indent: 0; text-align: center; }
/* a page of a document inserted as an appendix: a page of its own, inside the text area */
.page-image { break-before: page; break-after: page; height: @@texth@@mm; display: flex; align-items: flex-start; justify-content: center; }
.page-image img { max-width: 100%; max-height: 100%; object-fit: contain; }
"""


def _uploads_only_fetcher(root):
    """Only local files from the uploads directory may be embedded — never the network."""
    from weasyprint.urls import URLFetcher

    class UploadsOnly(URLFetcher):
        def fetch(self, url, headers=None):
            path = os.path.realpath(unquote(urlparse(url).path))
            if os.path.commonpath([path, root]) != root:
                raise ValueError(f"Blocked resource: {url}")
            return super().fetch(url, headers)

    return UploadsOnly(allowed_protocols={'file'})


_svg_ids = itertools.count()


def _math_svg(latex, inline, baseline=False):
    """Inline <svg>: WeasyPrint draws SVG but not MathML. Symbol ids are made unique per
    formula, otherwise every glyph id would clash with the same glyph in other formulas.
    baseline: a display formula set on the text baseline (a row of a multi-line formula)."""
    try:
        svg, _w, _h, depth = latex_to_svg(latex, inline=inline)
    except FormulaError:
        return f'<span class="latex-src">{escape(latex)}</span>'
    prefix = f"m{next(_svg_ids)}_"
    svg = re.sub(r'(id="|href="#)', lambda m: m.group(1) + prefix, svg)
    if inline or baseline:
        svg = svg.replace("<svg ", f'<svg style="vertical-align: -{depth:.2f}px" ', 1)
    return svg


def _formula_html(latex, number):
    """A display formula, its number "(2.1)" at the right margin; in a formula of several lines
    the number stands at the level of the last line."""
    number = f"({number})" if number else ""
    rows = formula_rows(latex)
    if not rows:
        return (f'<div class="formula"><span class="f">{_math_svg(latex, inline=False)}</span>'
                f'<span class="n">{number}</span></div>')
    cell = lambda part, cls: f'<td class="{cls}">{_math_svg(part, inline=False, baseline=True) if part else ""}</td>'
    out = []
    for k, row in enumerate(rows):
        # aligned: «{}=» keeps the space before a relation that opens the right part, as in LaTeX
        parts = cell(row[0], "fl") + cell(row[1] and "{}" + row[1], "fr") if len(row) == 2 else cell(row[0], "fc")
        out.append(f'<tr><td class="fs"></td>{parts}<td class="fs n">{number if k == len(rows) - 1 else ""}</td></tr>')
    return f'<table class="formula-rows">{"".join(out)}</table>'



def _inline_html(line):
    return ''.join(_math_svg(v, inline=True) if kind == "math" else escape(bind_units(v)) for kind, v in split_inline(line))


def _paragraphs(text, cls=None):
    """A paragraph per line; an item of a nested list starts one paragraph indent further per level."""
    attr = f' class="{cls}"' if cls else ''
    lines = text_lines(text)
    indent = doc_locale.current().layout.indent_cm
    return ''.join(f'<p{attr}{f""" style="text-indent:{indent * (1 + extra):.2f}cm" """.rstrip() if extra else ""}>'
                   f'{_inline_html(line)}</p>' for line, extra in zip(lines, extra_indents(lines)))


def _title_page(report):
    """Draws the report's title page template (services/templates.py)."""
    blank = '<p>&nbsp;</p>'
    out, last_label = [], ""
    for el in resolve_title_page(report):
        kind = el["t"]
        if kind == "line":
            style = f'text-align:{el["align"]};font-size:{el["size"]}pt;' + ('font-weight:bold;' if el["bold"] else '')
            out.append(f'<p style="{style}">{escape(el["text"]) or "&nbsp;"}</p>')
        elif kind == "blank":
            out.append(blank * el["n"])
        elif kind == "field":
            label = el["label"] or (last_label if el.get("indent") else "")
            hidden = ' style="visibility:hidden"' if el.get("indent") else ''
            last_label = el["label"] or last_label
            out.append(f'<p class="field"><span class="lbl"{hidden}>{escape(label)}</span>'
                       f'<span class="u">{escape(el["value"])}&nbsp;</span></p>')
            if el.get("hint"):
                out.append(f'<p class="hint">{escape(el["hint"])}</p>')
        elif kind == "columns":
            cell = lambda lines: ''.join(f'<p>{escape(t) or "&nbsp;"}</p>' for t in lines)
            out.append(f'<table class="signatures"><tr><td>{cell(el["left"])}</td><td>{cell(el["right"])}</td></tr></table>')
        elif kind == "push":
            out.append('<div class="push"></div>')
    return '<section class="title">' + ''.join(out) + '</section>'


def _task_pages(report):
    """ЗАВДАННЯ and КАЛЕНДАРНИЙ ПЛАН of a course work (services/course_pages.py)."""
    words = course_words(report)
    head = task_heading_lines(report)
    line = lambda label, value: (f'<p class="uline"><span class="lbl">{escape(label)}</span>'
                                 f'<span class="u">{escape(value)}&nbsp;</span></p>')
    long_line = lambda label, value: (f'<p class="uline long"><span class="lbl">{escape(label)}</span>'
                                      f'<span class="u">&nbsp;{escape(value)}&nbsp;</span></p>')
    course_line = ''.join(f'<span class="u-inline">{escape(t)}</span>' if u else escape(t) for t, u in head["course_line"])
    task = ('<section class="task">'
            f'<p class="center">{escape(head["institution"])}</p>'
            + ''.join(line(l, v) for l, v in head["fields"])
            + f'<p>{course_line}</p><p>&nbsp;</p>'
            f'<p class="head">ЗАВДАННЯ</p><p class="head">{escape(words["task_title"])}</p>'
            + line(head["student_label"], head["student_full"])
            + '<p class="hint center">(прізвище, ім’я, по батькові)</p>'
            + ''.join(long_line(f"{n}. {l}", v) for n, (l, v) in enumerate(task_fields(report), start=1))
            + '</section>')
    rows = ''.join(f'<tr><td>{escape(r["no"])}</td><td>{escape(r["stage"])}</td><td>{escape(r["deadline"])}</td>'
                   f'<td>{escape(r["note"])}</td></tr>' for r in calendar_rows(report))
    signers = [("Студент:", (getattr(report, "student_name", "") or "").split("\n")[0].strip(), "(прізвище, ініціали)")]
    signers += [("Керівник роботи:", t, "(посада, прізвище, ініціали)") for t in supervisors(report)]
    sign = ''.join(f'<tr><td>{escape(l)}</td><td>______________</td><td>{escape(n)}</td></tr>'
                   f'<tr class="h"><td></td><td>(підпис)</td><td>{h}</td></tr>' for l, n, h in signers)
    plan = ('<section class="plan"><p class="head center"><b>КАЛЕНДАРНИЙ ПЛАН</b></p><p>&nbsp;</p>'
            '<table class="grid"><thead><tr><th>№</th>'
            f'<th>Назви етапів {escape(words["genitive"])}</th><th>Строк виконання етапів роботи</th><th>Примітка</th>'
            f'</tr></thead><tbody>{rows}</tbody></table><p>&nbsp;</p>'
            + line("Дата видачі завдання:", report_meta_value(report, "issue_date"))
            + f'<table class="sign">{sign}</table></section>')
    return task + plan


# the id of the end of the document: its page is the number of pages (anchors "_Toc…" are collected)
END_ANCHOR = "_TocEnd"


def _abstract(report, counts: dict, pages: int, english: bool = False) -> str:
    """РЕФЕРАТ of a thesis: the counts line, the key words, the text; english: its ABSTRACT in English."""
    loc = doc_locale.current()
    title = doc_locale.TEXT["en"]["abstract"] if english else loc.text["abstract"]
    keywords = abstract_keywords(report, english)
    lang = ' lang="en"' if english else ''
    return (f'<section class="abstract"{lang}>'
            f'<p class="abstract-title">{escape(title.upper() if loc.layout.h1_upper else title)}</p>'
            f'<p>{escape(abstract_counts_line(report, {**counts, "pages": pages}, "en" if english else ""))}</p>'
            + (f'<p>{escape(keywords)}</p>' if keywords else '')
            + ''.join(f'<p>{_inline_html(line)}</p>' for line in abstract_paragraphs(report, english))
            + '</section>')


def _table_html(block, key):
    """The header rows repeat on every page the table goes on to (thead), and above them the page
    says «Продовження таблиці N» (the string `cont` set by the table, shown in a margin box)."""
    loc = doc_locale.current()
    head = block.rows[:block.header]
    cell = lambda tag, text: f'<{tag}>{_inline_html(text)}</{tag}>'
    thead = ''.join('<tr>' + ''.join(cell('th', c) for c in row) + '</tr>' for row in head)
    tbody = ''.join(f'<tr id="{key}R{r}">' + ''.join(cell('td', c) for c in row) + '</tr>'
                    for r, row in enumerate(block.rows) if r >= block.header)
    caption = escape(loc.caption("table", block.number, block.caption))
    return (f'<p class="table-caption">{caption}</p>'
            f'<table class="grid" data-cont="{escape(loc.continued(block.number))}">'
            + (f'<thead>{thead}</thead>' if thead else '') + f'<tbody>{tbody}</tbody></table>'
            + '<div class="table-end"></div>')


def _figure_style(path):
    size = image_size(path)
    if 'height' in size:
        return f'height: {size["height"] / EMU_PER_MM:.1f}mm'
    return f'width: {IMAGE_WIDTH / EMU_PER_MM:.1f}mm'


def _css(style):
    layout = style.locale.layout
    top, right, bottom, left = layout.margins_mm
    bottom_number = layout.page_number == "bottom-center"
    values = {
        "margins": f"{top}mm {style.right_margin_mm}mm {bottom}mm {left}mm",
        "pagebox": "bottom-center" if bottom_number else "top-right",
        "contbox": "top-center" if layout.table_caption_align == "center" else "top-left",
        "pagealign": "bottom" if bottom_number else "top",
        "pagepad": "padding-bottom: 10mm;" if bottom_number else "padding-top: 11mm;",
        "pagept": style.page_number_pt,
        "font": layout.font_pt, "line": f"{layout.line_pt:.2f}",
        "indent": layout.indent_cm, "justify": "justify" if layout.justify else "left",
        "h1align": layout.h1_align, "subindent": layout.indent_cm if layout.sub_indent else 0,
        "h3style": "italic" if layout.h3_italic else "normal",
        "codept": layout.code_pt, "codeline": f"{layout.code_pt * 1.13:.2f}",
        "tablept": layout.table_pt, "tablecap": "center" if layout.table_caption_align == "center" else "left",
        "tablecapindent": layout.indent_cm if layout.table_caption_align == "indent" else 0,
        # the title page fills the page exactly, so "push" puts the last line at the bottom
        "titleh": f"{layout.text_height_mm - 0.5:.1f}",
        "texth": f"{layout.text_height_mm - 1:.1f}",
    }
    css = CSS
    for key, value in values.items():
        css = css.replace(f"@@{key}@@", str(value))
    return css


def build_report_html(report, images=None, student_name="", pages=0):
    """pages: the number of pages the РЕФЕРАТ of a thesis gives (build_report_pdf finds it)."""
    with doc_locale.build_scope(report):
        return _build_html(report, images, pages)


def _build_html(report, images, pages=0):
    style = doc_style(report)
    loc = style.locale
    toc, body, tables = [], [], 0
    for block in iter_report_blocks(report, images):
        if isinstance(block, Heading):
            tag = f'h{block.level}'
            cls_attr = ' class="new-page"' if block.new_page else ''
            line = loc.layout.line_pt
            spacing = f'margin-top:{line * block.space_before:.2f}pt;margin-bottom:{line * block.space_after:.2f}pt'
            if block.in_toc:
                toc.append(f'<a class="l{block.level}" href="#{block.bookmark}">{escape(block.toc_text)}</a>')
            text = escape(block.display_text)
            if block.subtitle:
                text += f'<br>{escape(block.subtitle)}'
            body.append(f'<{tag}{cls_attr} style="{spacing}" id="{block.bookmark}">{text}</{tag}>')
        elif isinstance(block, Text):
            lines = text_lines(block.text)
            if block.after_formula and not loc.layout.formula_where_indent and lines and is_where_line(lines[0]):
                body.append(f'<p class="where">{_inline_html(lines[0])}</p>' + _paragraphs("\n".join(lines[1:])))
            else:
                body.append(_paragraphs(block.text))
        elif isinstance(block, Listing):
            body.append(
                f'<p class="listing-caption">{escape(loc.caption("listing", block.number, block.title))}</p>'
                f'<pre>{escape(block.code.replace(chr(13), "").rstrip())}</pre>'
            )
        elif isinstance(block, Figure) and block.full_page:
            body.append(f'<div class="page-image"><img src="{Path(block.path).as_uri()}" alt=""></div>')
        elif isinstance(block, Figure):
            legend = ''.join(f'<p class="legend">{_inline_html(line)}</p>' for line in text_lines(block.legend))
            body.append(
                f'<div class="figure"><img src="{Path(block.path).as_uri()}" style="{_figure_style(block.path)}" alt="">'
                f'{legend}<p>{escape(loc.caption("figure", block.number, block.caption))}</p></div>'
            )
        elif isinstance(block, Formula):
            body.append(_formula_html(block.latex, block.number))
        elif isinstance(block, Table):
            tables += 1
            body.append(_table_html(block, table_key(tables)))
        elif isinstance(block, Abbreviations):
            body.append('<table class="abbr">' + ''.join(
                f'<tr><td>{_inline_html(short)}</td><td>{_inline_html(meaning)}</td></tr>'
                for short, meaning in block.rows) + '</table>')
        elif isinstance(block, References):
            body.append('<div class="refs">' + ''.join(
                f'<p>{escape(loc.reference(n, item))}</p>' for n, item in enumerate(block.items, start=1)) + '</div>')

    css = _css(style)
    contents = loc.text["contents"]
    start = numbers_start(report)
    classes = " ".join(c for c, on in (("from-body", style.numbers_from_body), ("spaced", style.spaced_blocks),
                                       ("task-one", task_sheet_as_one_page(report)), (style.kind, True),
                                       ("num-" + start, start != "body")) if on)
    return (
        f'<!DOCTYPE html><html lang="{loc.language}"><head><meta charset="utf-8"><style>{css}</style></head>'
        f'<body class="{classes}">'
        + _title_page(report)
        + (_task_pages(report) if wants_task_sheet(report) else '')
        + (_abstract(report, work_counts(report, images), pages) if is_thesis(report) else '')
        + (_abstract(report, work_counts(report, images), pages, english=True) if english_abstract(report) else '')
        + (f'<section class="toc"><p class="toc-title">{escape(contents.upper() if loc.layout.h1_upper else contents)}</p>'
           + ''.join(toc) + '</section>' if wants_toc(report) else '')
        + ''.join(body)
        + (f'<span id="{END_ANCHOR}"></span>' if is_thesis(report) else '')
        + '</body></html>'
    )


def build_report_pdf(report, images=None, student_name="", out_dir=None):
    """Returns (pdf_path, {toc_bookmark: page}) — pages are taken from the actual layout."""
    from weasyprint import HTML  # imported lazily: needs Pango from the system

    uploads_dir = os.path.realpath(os.getenv("UPLOADS_DIR", "/app/uploads"))
    fetcher = _uploads_only_fetcher(uploads_dir)
    # the task sheet of a thesis is numbered as one page: from the calendar plan on, one less
    back = 3 if task_sheet_as_one_page(report) else None

    def render(total):
        document = HTML(string=build_report_html(report, images, student_name, total), url_fetcher=fetcher).render()
        pages = {}
        for number, page in enumerate(document.pages, start=1):
            for anchor in page.anchors:
                if anchor.startswith('_Toc'):
                    pages.setdefault(anchor, number - 1 if back and number >= back else number)
        return document, pages

    document, pages = render(0)
    if is_thesis(report):          # the РЕФЕРАТ counts the pages: once more with their number
        document, pages = render(pages.get(END_ANCHOR, 0))

    output_dir = out_dir or os.getenv("GENERATED_DIR", "/app/generated")
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"report_{report.id}.pdf")
    document.write_pdf(path)
    return path, pages
