"""The instructions that were planned for the ХНУРЕ methodology: a formula without a number (10.5),
nested lists (9.4), abbreviations in two columns (12.2), the fourth heading level (3.7), the
explanatory data of a figure (7.8) and a PDF document as an appendix (14.9)."""
import io
from types import SimpleNamespace

import pytest
from docx import Document
from docx.shared import Cm

from app.services.content import abbreviation_rows, list_levels
from app.services.docx_builder import build_report_docx
from app.services.latex_doc import parse_latex_body, to_latex_body
from app.services.pdf_builder import build_report_html
from app.services.report_outline import Figure, Formula, Heading, iter_report_blocks, work_counts
from tests.conftest import make_png


def _report(sections, **kw):
    data = dict(id=1, kind="course", level="university", language="uk", standard="dstu", title="Тема",
                discipline="Економіка", ministry="", institution="ХНУРЕ", city="Харків", faculty="", department="",
                teacher="Іваненко І. І.", teacher_gender="f", teacher_position="", student_name="Петренко О. О.",
                student_gender="m", group="ЕК-22-1", work_date="", goal="", introduction="Вступ.",
                conclusion="Висновки.", bibliography=["Джерело."], format_profile=None, meta={}, sections=sections,
                editor_mode="form", latex_source=None)
    data.update(kw)
    return SimpleNamespace(**data)


def _image(tmp, id, path, caption="", legend="", full_page=False, position=0):
    name = f"img{id}.png"
    (tmp / name).write_bytes(make_png(400, 300))
    return SimpleNamespace(id=id, filename=name, caption=caption, legend=legend, full_page=full_page,
                           section_path=path, position=position)


def _docx(report, images=None, tmp=None):
    return Document(build_report_docx(report, images or [], out_dir=str(tmp)))


# ── 10.5 a formula without a number ──

def test_formula_without_number(tmp_path):
    report = _report([{"title": "Розрахунок", "blocks": [
        {"type": "formula", "latex": "a = b"}, {"type": "formula", "latex": "c = d", "numbered": False},
        {"type": "formula", "latex": "e = f"}]}])
    numbers = [b.number for b in iter_report_blocks(report) if isinstance(b, Formula)]
    assert numbers == ["1.1", "", "1.2"]
    text = "\n".join(p.text for p in _docx(report, tmp=tmp_path).paragraphs)
    assert "(1.1)" in text and "(1.2)" in text and "(1.3)" not in text
    html = build_report_html(report)
    assert "(1.2)" in html and "(1.3)" not in html
    tex = to_latex_body(report)
    assert tex.count("\\begin{equation}") == 2 and "\\begin{equation*}" in tex
    blocks = parse_latex_body(tex, "course")["sections"][0]["blocks"]
    assert [b.get("numbered", True) for b in blocks] == [True, False, True]


# ── 9.4 nested lists ──

def test_list_levels():
    lines = ["Етапи такі:", "а) підготовка:", "1) збір даних;", "– опитування;", "2) аналіз;", "б) звіт.",
             "Переваги:", "– швидкість;", "– точність."]
    assert list_levels(lines) == [0, 1, 2, 3, 2, 1, 0, 1, 1]


def test_nested_list_indents(tmp_path):
    report = _report([{"title": "Етапи", "blocks": [{"type": "text", "text":
                       "Етапи такі:\nа) підготовка:\n1) збір даних;\n– опитування;\nб) звіт."}]}])
    doc = _docx(report, tmp=tmp_path)
    indents = {p.text: p.paragraph_format.first_line_indent for p in doc.paragraphs}
    assert indents["а) підготовка:"] is None                     # the paragraph indent of the style
    assert round(indents["1) збір даних;"].cm, 2) == 2.5 and round(indents["– опитування;"].cm, 2) == 3.75
    html = build_report_html(report)
    assert 'style="text-indent:2.50cm"' in html and 'style="text-indent:3.75cm"' in html
    tex = to_latex_body(report)
    assert "\\hspace*{\\parindent}1) збір даних;" in tex and "\\hspace*{2\\parindent}– опитування;" in tex
    # read back: the same lines, the indents come from the marks again
    assert parse_latex_body(tex, "course")["sections"][0]["blocks"][0]["text"].split("\n")[2] == "1) збір даних;"


# ── 12.2 abbreviations ──

def test_abbreviations_in_alphabetical_order_and_two_columns(tmp_path):
    rows = abbreviation_rows("ПДВ – податок на додану вартість\nIT – інформаційні технології\n"
                             "ЄС — Європейський Союз\nВВП - валовий внутрішній продукт")
    assert rows == [("ВВП", "валовий внутрішній продукт"), ("ЄС", "Європейський Союз"),
                    ("ПДВ", "податок на додану вартість"), ("IT", "інформаційні технології")]
    report = _report([{"title": "Аналіз", "blocks": []}],
                     meta={"abbreviations": "ПДВ – податок на додану вартість\nВВП – валовий внутрішній продукт"})
    table = _docx(report, tmp=tmp_path).tables[0]
    assert [[c.text for c in row.cells] for row in table.rows] == [
        ["ВВП", "валовий внутрішній продукт"], ["ПДВ", "податок на додану вартість"]]
    assert '<table class="abbr"><tr><td>ВВП</td>' in build_report_html(report)


# ── 3.7 the fourth heading level ──

def _deep():
    return _report([{"title": "Аналіз", "blocks": [], "subsections": [
        {"title": "Ринок", "blocks": [], "subsections": [
            {"title": "Попит", "blocks": [], "subsections": [
                {"title": "Сезонність", "blocks": [{"type": "text", "text": "Текст підпункту."}]}]}]}]}])


def test_fourth_level(tmp_path):
    report = _deep()
    headings = [(h.text, h.level, h.in_toc) for h in iter_report_blocks(report) if isinstance(h, Heading)]
    assert ("1.1.1.1 Сезонність", 4, False) in headings and ("1.1.1 Попит", 3, True) in headings
    doc = _docx(report, tmp=tmp_path)
    styles = {p.text: p.style.name for p in doc.paragraphs}
    assert styles["1.1.1.1 Сезонність"] == "Heading 4"
    toc = [p.text for p in doc.paragraphs if p.style.name.startswith("toc")]
    assert any("1.1.1 Попит" in t for t in toc) and not any("Сезонність" in t for t in toc)
    html = build_report_html(report)
    assert "<h4" in html and html.count("Сезонність") == 1           # in the body, not in ЗМІСТ
    tex = to_latex_body(report)
    assert "\\paragraph{Сезонність}" in tex
    parsed = parse_latex_body(tex, "course")
    assert parsed["warnings"] == []
    assert parsed["sections"][0]["subsections"][0]["subsections"][0]["subsections"][0]["title"] == "Сезонність"


def test_image_in_a_fourth_level_item(client, auth_headers, report_id):
    img = client.post("/upload/image", headers=auth_headers, data={"report_id": report_id, "section_path": "0"},
                      files={"file": ("a.png", make_png(), "image/png")}).json()
    r = client.patch(f"/reports/{report_id}/images/{img['id']}", headers=auth_headers, json={"section_path": "0.0.0.0"})
    assert r.status_code == 200 and r.json()["section_path"] == "0.0.0.0"


# ── 7.8 the explanatory data of a figure ──

def test_figure_legend(tmp_path, uploads_tmp):
    uploads_tmp.mkdir(exist_ok=True)
    report = _report([{"title": "Схема", "blocks": [{"type": "text", "text": "Див. рисунок 1.1."}]}])
    images = [_image(uploads_tmp, 5, "0", caption="Будова пристрою", legend="1 – корпус;\n2 – кришка")]
    doc = _docx(report, images, tmp_path)
    texts = [p.text for p in doc.paragraphs]
    at = texts.index("1 – корпус;")
    assert texts[at + 1] == "2 – кришка" and texts[at + 2] == "Рисунок 1.1 – Будова пристрою"
    html = build_report_html(report, images)
    assert html.index("1 – корпус;") < html.index("Рисунок 1.1 – Будова пристрою")
    tex = to_latex_body(report, images)
    assert "\\mlgrlegend{1 – корпус;}" in tex
    figures = parse_latex_body(tex, "course", {5})["figures"]
    assert figures[0]["legend"] == "1 – корпус;\n2 – кришка" and figures[0]["caption"] == "Будова пристрою"


def test_legend_saved(client, auth_headers, report_id):
    img = client.post("/upload/image", headers=auth_headers, data={"report_id": report_id, "section_path": "0"},
                      files={"file": ("a.png", make_png(), "image/png")}).json()
    assert client.patch(f"/reports/{report_id}/images/{img['id']}", headers=auth_headers,
                        json={"legend": "1 – корпус"}).status_code == 200
    listed = client.get(f"/reports/{report_id}/images", headers=auth_headers).json()
    assert listed[0]["legend"] == "1 – корпус" and listed[0]["full_page"] is False


# ── 14.9 a PDF document as an appendix ──

def test_document_pages_in_an_appendix(tmp_path, uploads_tmp):
    uploads_tmp.mkdir(exist_ok=True)
    report = _report([{"title": "Аналіз", "blocks": [{"type": "text", "text": "Див. рисунок 1.1."}]},
                      {"title": "Статут підприємства", "appendix": True, "blocks": []}], kind="thesis")
    images = [_image(uploads_tmp, 1, "0", caption="Схема"),
              _image(uploads_tmp, 2, "1", full_page=True, position=0),
              _image(uploads_tmp, 3, "1", full_page=True, position=1)]
    figures = [b for b in iter_report_blocks(report, images) if isinstance(b, Figure)]
    assert [(f.number, f.full_page) for f in figures] == [("1.1", False), ("", True), ("", True)]
    assert work_counts(report, images)["figures"] == 1
    doc = _docx(report, images, tmp_path)
    pages = [p for p in doc.paragraphs if p.paragraph_format.page_break_before and p._p.xpath(".//pic:pic")]
    assert len(pages) == 2 and not any(p.text.startswith("Рисунок А") for p in doc.paragraphs)
    html = build_report_html(report, images)
    assert html.count('class="page-image"') == 2
    tex = to_latex_body(report, images)
    assert "\\mlgrpage{img-2}" in tex and "\\mlgrpage{img-3}" in tex
    placed = parse_latex_body(tex, "thesis", {1, 2, 3})["figures"]
    assert [(f["image_id"], f["section_path"], f["position"]) for f in placed] == [(1, "0", 0), (2, "1", 0), (3, "1", 1)]


def _pdf(pages=2):
    from pypdf import PdfWriter
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_upload_document(client, auth_headers, report_id):
    pytest.importorskip("pypdfium2")
    client.patch(f"/reports/{report_id}", headers=auth_headers, json={"sections": [
        {"title": "Хід роботи", "blocks": []}, {"title": "Статут", "appendix": True, "blocks": []}]})
    send = lambda path, data: client.post("/upload/document", headers=auth_headers,
                                          data={"report_id": report_id, "section_path": path},
                                          files={"file": ("d.pdf", data, "application/pdf")})
    r = send("1", _pdf(2))
    assert r.status_code == 200, r.text
    pages = r.json()
    assert len(pages) == 2 and all(p["full_page"] for p in pages) and [p["position"] for p in pages] == [0, 1]
    assert send("0", _pdf(1)).status_code == 422            # not an appendix
    assert send("1", b"not a pdf").status_code == 400
    listed = client.get(f"/reports/{report_id}/images", headers=auth_headers).json()
    assert sum(1 for i in listed if i["full_page"]) == 2
