"""A formula of several lines: its number stands at the level of the last line (ХНУРЕ 10.4,
«у багаторядкових — на рівні останнього рядка») in the PDF, the .docx and LaTeX."""
import re

from docx import Document
from docx.oxml.ns import qn

from app.services.content import formula_rows
from app.services.docx_builder import build_report_docx
from app.services.latex_doc import build_tex_document, parse_latex_body, to_latex_body
from app.services.pdf_builder import build_report_html
from tests.test_locale import _report

ALIGNED = r"\begin{aligned} y &= (a+b)^2 \\ &= a^2 + 2ab + b^2 \end{aligned}"
GATHERED = r"F = ma \\ E = \frac{m v^2}{2}"


def _with(*latex):
    blocks = [{"type": "formula", "latex": t} for t in latex]
    return _report("uk", "dstu", sections=[{"title": "Хід роботи", "blocks": blocks}], title="T", goal="",
                   introduction="", conclusion="", bibliography=[])


def test_rows_of_a_formula():
    assert formula_rows(ALIGNED) == [["y", "= (a+b)^2"], ["", "= a^2 + 2ab + b^2"]]
    assert formula_rows(GATHERED) == [["F = ma"], [r"E = \frac{m v^2}{2}"]]
    assert formula_rows(r"\begin{aligned} a &= 1 \\[4pt] b &= 2 \\ \end{aligned}") == [["a", "= 1"], ["b", "= 2"]]
    assert formula_rows(r"a &= b & c &= d \\ e &= f") == [["a", r"= b \quad c = d"], ["e", "= f"]]
    # one line, or lines inside a brace / a matrix: the number stays in the middle
    for latex in ("E = mc^2", r"f(x) = \begin{cases} 1, & x > 0 \\ 0, & x \le 0 \end{cases}",
                  r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}", r"x = \{1 \\"):
        assert formula_rows(latex) is None, latex
    assert formula_rows(r"x = \{1, 2\} \\ y = \& z") == [[r"x = \{1, 2\}"], [r"y = \& z"]]


def test_pdf_number_on_the_last_line():
    html = build_report_html(_with(ALIGNED, GATHERED, "E = mc^2"))
    tables = re.findall(r'<table class="formula-rows">(.*?)</table>', html, re.S)
    assert len(tables) == 2
    for table, number in zip(tables, ("(1.1)", "(1.2)")):
        rows = re.findall(r"<tr>(.*?)</tr>", table, re.S)
        assert number not in rows[0] and rows[-1].endswith(f'<td class="fs n">{number}</td>')
    assert 'class="fl"' in tables[0] and 'class="fc"' in tables[1]
    assert '<div class="formula">' in html and "(1.3)" in html          # one line: as before


def test_docx_a_paragraph_per_line(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    doc = Document(build_report_docx(_with(ALIGNED, GATHERED)))
    lines = [p for p in doc.paragraphs if p._p.findall(qn("m:oMath"))]
    assert [p.text for p in lines] == ["\t\t", "\t\t\t(1.1)", "\t", "\t\t(1.2)"]
    assert [p.paragraph_format.keep_with_next for p in lines] == [True, False, True, False]
    assert [len(p._p.findall(qn("m:oMath"))) for p in lines] == [2, 1, 1, 1]       # «y» | «= …»; «= …»
    right, left, margin = lines[0].paragraph_format.tab_stops
    assert right.position < left.position < margin.position


def test_latex_align_numbered_once_and_back():
    r = _with(ALIGNED, GATHERED)
    tex = build_tex_document(r, to_latex_body(r))
    assert "\\begin{align}\n  y & = (a+b)^2 \\nonumber \\\\\n   & = a^2 + 2ab + b^2\n\\end{align}" in tex
    assert "\\begin{gather}\n  F = ma \\nonumber \\\\" in tex
    blocks = parse_latex_body(to_latex_body(r), "lab")["sections"][0]["blocks"]
    assert [b.get("numbered", True) for b in blocks] == [True, True]
    assert formula_rows(blocks[0]["latex"]) == formula_rows(ALIGNED)
    unnumbered = parse_latex_body("\\section{A}\n\\begin{align} a &= b \\nonumber \\\\ c &= d \\nonumber \\end{align}", "lab")
    assert unnumbered["sections"][0]["blocks"][0]["numbered"] is False
