"""A lab's title page names the faculty; ЗМІСТ can be taken away (meta.no_toc)."""
from types import SimpleNamespace

from docx import Document
from docx.oxml.ns import qn

from app.services.docx_builder import build_report_docx
from app.services.latex_doc import build_tex_document
from app.services.pdf_builder import build_report_html
from app.services.templates import resolve_title_page


def _report(**kw):
    data = dict(
        id=1, kind="lab", level="university", language="uk", standard="dstu", title="ЛР 1", discipline="Фізика",
        ministry="Міністерство освіти і науки України", institution="ХНУРЕ", city="Харків",
        faculty="комп’ютерних наук", department="штучного інтелекту", teacher="Іваненко І. І.",
        teacher_gender="f", teacher_position="", student_name="Петренко О. О.", student_gender="m",
        group="КНТ-22-1", work_date="", goal="Мета.", introduction="Вступ.", conclusion="Висновок.",
        bibliography=None, meta={}, format_profile=None,
        sections=[{"title": "Хід роботи", "blocks": [{"type": "text", "text": "Текст."}]}],
    )
    data.update(kw)
    return SimpleNamespace(**data)


def _lines(report):
    return [el["text"] for el in resolve_title_page(report) if el["t"] == "line"]


def test_the_lab_title_page_names_the_faculty():
    assert "Факультет комп’ютерних наук" in _lines(_report())
    lines = _lines(_report(language="en", faculty="Computer Science", department="Software Engineering"))
    assert "Faculty of Computer Science" in lines and "Department of Software Engineering" in lines
    assert "Faculty of Computer Science" in _lines(_report(language="en", faculty="Faculty of Computer Science"))
    assert not any(line.startswith("Факультет") for line in _lines(_report(faculty="")))   # no empty line


def _page_breaks(doc):
    return sum(1 for br in doc.element.body.iter(qn("w:br")) if br.get(qn("w:type")) == "page")


def _docx(tmp_path, monkeypatch, **kw):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    return Document(build_report_docx(_report(**kw)))


def test_no_contents_when_taken_away(tmp_path, monkeypatch):
    for kind in ("lab", "essay"):       # an essay's page numbers start after the front pages
        with_toc = _docx(tmp_path, monkeypatch, kind=kind)
        without = _docx(tmp_path, monkeypatch, kind=kind, meta={"no_toc": True})
        assert any(p.text == "ЗМІСТ" for p in with_toc.paragraphs)
        assert not any(p.text == "ЗМІСТ" or p.style.name.startswith("toc ") for p in without.paragraphs)
        assert all("TOC" not in i.text for i in without.element.body.iter(qn("w:instrText")))
        # the page of ЗМІСТ is gone, and no blank page is left in its place
        assert _page_breaks(without) == _page_breaks(with_toc) - 1
        assert len(without.sections) == len(with_toc.sections)

    html = build_report_html(_report(meta={"no_toc": True}))
    assert 'class="toc"' not in html and 'class="toc"' in build_report_html(_report())
    tex = build_tex_document(_report(meta={"no_toc": True}), "body")
    assert "\\tableofcontents" not in tex and "\\setcounter{page}{2}" in tex
    assert "\\tableofcontents" in build_tex_document(_report(), "body")
