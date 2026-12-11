"""Documents in other languages and formatting standards (services/locale.py)."""
from types import SimpleNamespace
from unittest.mock import patch

from docx import Document
from docx.shared import Pt

from app.services import ai_service, locale as doc_locale
from app.services.docx_builder import build_report_docx
from app.services.latex_doc import build_tex_document, parse_latex_body, to_latex_body
from app.services.pdf_builder import build_report_html
from app.services.report_outline import Heading, iter_report_blocks
from app.services.templates import academic_year, department_of, resolve_title_page, template_id


def _report(language="uk", standard=None, kind="lab", **kw):
    data = dict(
        id=1, kind=kind, level="university", language=language,
        standard=standard or doc_locale.DEFAULT_STANDARD[language],
        title="Studio", discipline="Algoritmi", ministry="", institution="Politecnico di Milano", city="Milano",
        faculty="", department="Elettronica", teacher="Prof. Mario Rossi", teacher_gender="m", teacher_position="",
        student_name="Giulia Bianchi", student_gender="f", group="987654", work_date="15.10.2025",
        goal="Confrontare gli algoritmi.", introduction="Intro.", conclusion="Fine.", bibliography=["Fonte"],
        meta={}, sections=[
            {"title": "Procedimento", "blocks": [
                {"type": "text", "text": "Testo."},
                {"type": "code", "code": "print(1)"},
                {"type": "table", "caption": "Risultati", "header": 1, "rows": [["a", "b"], ["1", "2"]]}]},
            {"title": "Codice", "appendix": True, "blocks": [{"type": "text", "text": "x"}]},
        ],
    )
    data.update(kw)
    return SimpleNamespace(**data)


def test_default_standard_follows_language():
    assert doc_locale.normalize("it").standard == "it"
    assert doc_locale.normalize("en").standard == "intl"
    assert doc_locale.normalize("uk").standard == "dstu"
    assert doc_locale.normalize("xx", "nope") == doc_locale.DocLocale("uk", "dstu")


def test_italian_outline_words():
    headings = [b for b in iter_report_blocks(_report("it")) if isinstance(b, Heading)]
    texts = [h.display_text for h in headings]
    assert texts == ["Obiettivo", "1 Procedimento", "Conclusioni", "Bibliografia", "Appendice A"]
    assert not any(h.upper for h in headings)


def test_italian_docx(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    doc = Document(build_report_docx(_report("it")))
    texts = [p.text for p in doc.paragraphs]
    assert "Indice" in texts and "RELAZIONE DI LABORATORIO" in texts and "Anno Accademico 2025/2026" in texts
    assert "Tabella 1: Risultati" in texts and "Listato 1: Procedimento" in texts and "[1] Fonte" in texts
    assert doc.styles["Normal"].font.size == Pt(12)
    section = doc.sections[-1]
    assert round(section.left_margin.mm) == 25 and round(section.top_margin.mm) == 25
    # the page number sits in the footer, centred
    assert any("PAGE" in el.text for p in section.footer.paragraphs for el in p._p.iter() if el.text)


def test_ukrainian_docx_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    r = _report("uk", title="ЛР", sections=[{"title": "Хід роботи", "blocks": [
        {"type": "table", "caption": "Дані", "header": 1, "rows": [["a"], ["1"]]}]}])
    doc = Document(build_report_docx(r))
    texts = [p.text for p in doc.paragraphs]
    assert "ЗМІСТ" in texts and "МЕТА РОБОТИ" in texts and "1 ХІД РОБОТИ" in texts and "Таблиця 1 – Дані" in texts
    assert doc.styles["Normal"].font.size == Pt(14)
    assert round(doc.sections[0].left_margin.mm) == 30


def test_apa_pdf_html():
    html = build_report_html(_report("en", kind="essay", title="Sorting", conclusion="Done."))
    assert 'lang="en"' in html and "Contents" in html and "Table 1.1. Risultati" in html
    assert "font: 12pt/27.60pt" in html          # double spacing
    assert "Introduction" in html and "Conclusions" in html and "References" in html


def test_english_text_with_dstu_layout(tmp_path, monkeypatch):
    """An English-taught programme at a Ukrainian university: English words, ДСТУ layout."""
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    r = _report("en", "dstu", institution="Kharkiv National University of Radio Electronics", city="Kharkiv",
                department="Software Engineering")
    assert template_id(r) == "dstu_en_university_lab"
    texts = [p.text for p in Document(build_report_docx(r)).paragraphs]
    assert "CONTENTS" in texts and "AIM" in texts and "Table 1 – Risultati" in texts
    assert "Department of Software Engineering" in texts and "Kharkiv – 2025" in texts


def test_title_page_template_per_standard():
    assert template_id(_report("it")) == "it_it_university_lab"
    assert template_id(_report("en", "it")) == "it_en_university_lab"
    assert template_id(_report("it", "intl")) == "intl_it_university_lab"
    lines = [el["text"] for el in resolve_title_page(_report("en", kind="essay")) if el["t"] == "line"]
    assert lines[:3] == ["Studio", "Essay", "Giulia Bianchi"]  # APA: title, kind, author


def test_title_page_helpers():
    assert academic_year("15.10.2025") == "2025/2026"
    assert academic_year("2025-03-02") == "2024/2025"
    assert department_of("Software Engineering") == "Department of Software Engineering"
    assert department_of("Department of Physics") == "Department of Physics"
    assert department_of("") == ""


def test_latex_preamble_and_parser():
    r = _report("it")
    tex = build_tex_document(r, to_latex_body(r))
    assert "\\setdefaultlanguage{italian}" in tex and "\\documentclass[12pt,a4paper]{extarticle}" in tex
    assert "name=Figura" in tex and "\\fancyfoot[C]{\\thepage}" in tex and "\\section*{Obiettivo}" in tex
    parsed = parse_latex_body("\\section*{Introduzione}\nA.\n\\section{Uno}\nB.\n\\section*{Conclusioni}\nC.", "essay")
    assert parsed["introduction"] == "A." and parsed["conclusion"] == "C."


def test_ai_writes_in_the_document_language():
    r = _report("it")
    context = ai_service.build_report_context(r)
    assert "Language of the document: italiano" in context and "Topic: Studio" in context
    captured = {}

    def fake_complete(**kw):
        captured.update(kw)
        return iter(())

    with patch.object(ai_service, "_complete", side_effect=fake_complete):
        list(ai_service._conclusion_stream(context, "high", "it"))
    assert "Scrivi ESCLUSIVAMENTE in italiano" in captured["messages"][0]["content"]
    with patch.object(ai_service, "_complete", side_effect=fake_complete):
        list(ai_service._conclusion_stream(context, "high"))
    assert "українською" in captured["messages"][0]["content"]


def test_new_report_gets_the_standard_of_its_language(client, auth_headers):
    body = {"title": "T", "discipline": "D", "teacher": "T", "group": "G"}
    it = client.post("/reports", headers=auth_headers, json={**body, "language": "it"}).json()
    assert (it["language"], it["standard"]) == ("it", "it")
    mixed = client.post("/reports", headers=auth_headers, json={**body, "language": "en", "standard": "dstu"}).json()
    assert (mixed["language"], mixed["standard"]) == ("en", "dstu")
    plain = client.post("/reports", headers=auth_headers, json=body).json()
    assert (plain["language"], plain["standard"]) == ("uk", "dstu")
    assert client.patch(f"/reports/{plain['id']}", headers=auth_headers, json={"language": "fr"}).status_code == 422


def test_templates_endpoint_has_locales(client):
    data = client.get("/templates").json()
    assert data["locales"]["text"]["it"]["figure"] == "Figura"
    assert data["template_prefix"]["it"]["en"] == "it_en_"
    assert any(i["name"] == "Politecnico di Milano" for i in data["institutions_by_standard"]["it"])


def _slovak(**kw):
    return _report("sk", institution="Technická univerzita v Košiciach", city="Košice", student_name="Jana Nováková",
                   teacher="doc. Ing. Peter Horváth, PhD.", **kw)


def test_slovak_standard_and_outline_words():
    assert doc_locale.normalize("sk") == doc_locale.DocLocale("sk", "sk")
    headings = [b.display_text for b in iter_report_blocks(_slovak()) if isinstance(b, Heading)]
    assert headings == ["Cieľ práce", "1 Procedimento", "Záver", "Zoznam použitej literatúry", "Príloha A"]


def test_slovak_docx(tmp_path, monkeypatch):
    """The titulný list (school, title, kind, Predmet / Vyučujúci, city and year, Vypracovala) and the STN layout."""
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    r = _slovak()
    assert template_id(r) == "sk_sk_university_lab"
    doc = Document(build_report_docx(r))
    texts = [p.text for p in doc.paragraphs]
    for line in ("Technická univerzita v Košiciach", "Protokol z laboratórneho cvičenia", "Predmet: Algoritmi",
                 "Vyučujúci: doc. Ing. Peter Horváth, PhD.", "Obsah", "Tabuľka 1: Risultati",
                 "Výpis 1: Procedimento", "[1] Fonte"):
        assert line in texts, line
    cells = [c.text for t in doc.tables for row in t.rows for c in row.cells]
    assert "Košice 2025" in cells and "Vypracovala:" in cells and "Jana Nováková" in cells
    assert doc.styles["Normal"].font.size == Pt(12)
    assert round(doc.sections[-1].left_margin.mm) == 35


def test_slovak_title_page_in_other_standards():
    assert template_id(_report("sk", "it")) == "sk_sk_university_lab"      # Slovak words keep the Slovak page
    assert template_id(_report("sk", "dstu")).startswith("dstu_en_")      # a Ukrainian university: ДСТУ layout
    assert template_id(_report("en", "sk")) == "intl_en_university_lab"


def test_slovak_latex_and_ai_language():
    r = _slovak()
    tex = build_tex_document(r, to_latex_body(r))
    assert "\\setdefaultlanguage{slovak}" in tex and "\\section*{Cieľ práce}" in tex
    parsed = parse_latex_body("\\section*{Úvod}\nA.\n\\section{Jedna}\nB.\n\\section*{Záver}\nC.", "essay")
    assert parsed["introduction"] == "A." and parsed["conclusion"] == "C."
    assert "slovenčina" in ai_service.build_report_context(r)


def test_slovak_report_and_templates_endpoint(client, auth_headers):
    body = {"title": "T", "discipline": "D", "teacher": "T", "group": "G", "language": "sk"}
    sk = client.post("/reports", headers=auth_headers, json=body).json()
    assert (sk["language"], sk["standard"]) == ("sk", "sk")
    data = client.get("/templates").json()
    assert data["locales"]["text"]["sk"]["figure"] == "Obrázok"
    assert any(i["city"] == "Bratislava" for i in data["institutions_by_standard"]["sk"])
