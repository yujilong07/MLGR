"""A qualification work (кваліфікаційна, дипломна робота, kind "thesis"): its title page, the task sheet
numbered as one page, the РЕФЕРАТ with the counts, «Висновки до розділу N»."""
from types import SimpleNamespace

from docx import Document
from docx.oxml.ns import qn
from pypdf import PdfReader

from app.services import course_pages
from app.services.docx_builder import build_report_docx
from app.services.latex_doc import build_tex_document, parse_latex_body, to_latex_body
from app.services.pdf_builder import build_report_html, build_report_pdf
from app.services.profiles import PRESETS, ProfileData
from app.services.report_outline import doc_style, work_counts
from app.services.templates import resolve_title_page


def _report(**kw):
    sections = [{"title": f"Розділ {i}", "conclusions": f"Висновок до розділу {i}.",
                 "blocks": [{"type": "text", "text": "Текст розділу. " * 250},
                            {"type": "table", "caption": "Дані", "rows": [["a", "b"], ["1", "2"]]}]} for i in (1, 2)]
    sections.append({"title": "Код програми", "appendix": True, "blocks": [{"type": "text", "text": "Код."}]})
    data = dict(
        id=1, kind="thesis", level="university", language="uk", standard="dstu", title="Оптимізація доставки",
        discipline="", ministry="Міністерство освіти і науки України", institution="ХНУРЕ", city="Харків",
        faculty="економічний", department="економічної кібернетики", teacher="доц. Іваненко І. І.",
        teacher_gender="f", teacher_position="", student_name="Петренко О. О.", student_gender="m",
        group="ЕК-22-1", work_date="", goal="", introduction="Вступ.", conclusion="Висновки.",
        bibliography=["Джерело 1.", "Джерело 2.", "Джерело 3."], format_profile=None, sections=sections,
        meta={"task_sheet": True, "degree": "bachelor", "specialty": "051 Економіка", "head": "Петров П. П.",
              "keywords": "доставка, оптимізація", "abstract": "Об’єкт дослідження – доставка.\nМета – оптимізація."},
    )
    data.update(kw)
    return SimpleNamespace(**data)


def test_title_page():
    lines = [el.get("text") or f'{el.get("label")} {el.get("value")}' for el in resolve_title_page(_report())]
    assert "КВАЛІФІКАЦІЙНА РОБОТА" in lines and "Пояснювальна записка" in lines
    assert "рівень вищої освіти: перший (бакалаврський)" in lines and "Допускається до захисту" in lines
    assert "Спеціальність 051 Економіка" in lines and "Зав. кафедри Петров П. П." in lines
    assert not any("Нормоконтроль" in line for line in lines)                 # not given: not there
    master = [el.get("text") for el in resolve_title_page(_report(meta={"degree": "master"}))]
    assert "рівень вищої освіти: другий (магістерський)" in master
    english = [el.get("text") for el in resolve_title_page(_report(language="en", meta={"degree": "master"}))]
    assert "MASTER’S THESIS" in english and "Degree: Master" in english
    slovak = [el.get("text") for el in resolve_title_page(_report(
        language="sk", standard="sk", meta={"degree": "master", "program": "Aplikovaná informatika",
                                            "specialty": "Informatika"}))]
    assert "DIPLOMOVÁ PRÁCA" in slovak and "Študijný program: Aplikovaná informatika" in slovak
    assert "Študijný odbor: Informatika" in slovak and "Školiteľka: доц. Іваненко І. І." in slovak
    assert course_pages.degree_line(_report(language="sk")) == "Študijný stupeň: prvý (bakalársky)"


def test_counts_line():
    report = _report()
    line = course_pages.abstract_counts_line
    assert line(report, {"pages": 75, "tables": 8, "figures": 15, "sources": 45, "appendices": 1}) == \
        "Кваліфікаційна робота: 75 с., 8 табл., 15 рис., 45 джерел, 1 додаток."
    assert line(report, {"pages": 12, "sources": 22, "appendices": 3}) == "Кваліфікаційна робота: 12 с., 22 джерела, 3 додатки."
    assert line(report, {"pages": 9}) == "Кваліфікаційна робота: 9 с."                  # no «с..»
    assert line(report, {"pages": 1, "sources": 11, "appendices": 21}).endswith("11 джерел, 21 додаток.")
    slovak = _report(language="sk", standard="sk")
    assert line(slovak, {"pages": 52, "tables": 1, "figures": 3, "sources": 25, "appendices": 2}) == \
        "Záverečná práca: 52 s., 1 tabuľka, 3 obrázky, 25 zdrojov, 2 prílohy."
    assert work_counts(report) == {"figures": 0, "tables": 2, "sources": 3, "appendices": 1}


def test_pdf_counts_the_task_sheet_as_one_page(tmp_path):
    report = _report()
    path, pages = build_report_pdf(report, out_dir=str(tmp_path))
    reader = PdfReader(path)
    total = len(reader.pages) - 1                       # the task and its calendar plan: one page
    assert pages["_TocEnd"] == total
    texts = [" ".join(p.extract_text().split()) for p in reader.pages]
    assert texts[3].startswith("РЕФЕРАТ") and f"Кваліфікаційна робота: {total} с., 2 табл., 3 джерела, 1 додаток." in texts[3]
    assert "ДОСТАВКА, ОПТИМІЗАЦІЯ" in texts[3]
    assert texts[4].startswith("ЗМІСТ") and "Висновки до розділу 1" in texts[4] and "Висновки до розділу 2" in texts[4]
    assert texts[5].split()[-1] == "5"                  # ВСТУП: title 1, task 2, abstract 3, contents 4
    # a course work keeps its two pages, and has no РЕФЕРАТ
    html = build_report_html(_report(kind="course"))
    body_class = html.split('<body class="', 1)[1].split('"', 1)[0].split()
    assert 'class="abstract"' not in html and "task-one" not in body_class and "Висновки до розділу" not in html
    assert "task-one" in build_report_html(_report()).split('<body class="', 1)[1].split('"', 1)[0].split()


def test_docx(tmp_path, monkeypatch):
    document = Document(build_report_docx(_report(), out_dir=str(tmp_path)))
    starts = [s._sectPr.find(qn("w:pgNumType")) for s in document.sections]
    assert [s.get(qn("w:start")) if s is not None else None for s in starts] == [None, "3", None]
    texts = [p.text for p in document.paragraphs]
    assert texts.index("РЕФЕРАТ") < texts.index("ЗМІСТ")
    assert texts[texts.index("РЕФЕРАТ") + 2].startswith("Кваліфікаційна робота: ")
    assert any(i.text.strip() == "PAGEREF _TocEnd \\h" for i in document.element.body.iter(qn("w:instrText")))
    assert any(b.get(qn("w:name")) == "_TocEnd" for b in document.element.body.iter(qn("w:bookmarkStart")))
    headings = [p.text for p in document.paragraphs if p.style.name == "Heading 2"]
    assert headings == ["Висновки до розділу 1", "Висновки до розділу 2"]
    # without the task sheet nothing is renumbered
    plain = Document(build_report_docx(_report(meta={"keywords": "x"}), out_dir=str(tmp_path)))
    assert all(s._sectPr.find(qn("w:pgNumType")) is None for s in plain.sections)


def test_latex_keeps_the_chapter_conclusions():
    report = _report()
    body = to_latex_body(report)
    assert "\\subsection*{Висновки до розділу 1}" in body
    back = parse_latex_body(body, "thesis")
    assert [s.get("conclusions") for s in back["sections"]] == ["Висновок до розділу 1.", "Висновок до розділу 2.", None]
    tex = build_tex_document(report, body)
    assert "Кваліфікаційна робота: \\pageref{mlgr-end} с., 2 табл., 3 джерела, 1 додаток." in tex
    assert tex.index("РЕФЕРАТ") < tex.index("\\tableofcontents") and "\\label{mlgr-end}" in tex


def test_a_profile_from_before_the_thesis_kind():
    old = PRESETS["dstu"].model_dump(mode="json")
    course = old["kinds"].pop("thesis")
    old["kinds"]["course"] = {**course, "h1_space_after": 3}
    assert doc_style(_report(format_profile=old)).h1_space_after == 3        # laid out like a course work
    assert ProfileData.model_validate(old).kinds["thesis"].h1_space_after == 3   # and saved so again


def test_api(client, auth_headers):
    created = client.post("/reports", headers=auth_headers, json={
        "kind": "thesis", "title": "Тема", "discipline": "", "teacher": "Т", "group": "Г",
        "sections": [{"title": "Розділ", "blocks": [], "subsections": [], "conclusions": "Підсумок."}],
        "meta": {"degree": "master", "keywords": "а, б"}})
    assert created.status_code == 201
    report = client.get(f"/reports/{created.json()['id']}", headers=auth_headers).json()
    assert report["kind"] == "thesis" and report["sections"][0]["conclusions"] == "Підсумок."
