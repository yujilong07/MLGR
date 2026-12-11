"""Format profiles (services/profiles.py, routes/profiles.py): the built-in ones reproduce the
standards, a user's own profile lays out their reports."""
import copy
from types import SimpleNamespace

from docx import Document
from docx.shared import Mm, Pt

from app.services import locale as doc_locale
from app.services.docx_builder import build_report_docx
from app.services.latex_doc import build_tex_document, to_latex_body
from app.services.pdf_builder import build_report_html
from app.services.profiles import PRESETS, ProfileData

_BODY = {"title": "T", "discipline": "D", "teacher": "T", "group": "G"}


def _custom(**layout):
    """The ДСТУ profile with some layout values changed (a methodology's own rules)."""
    data = PRESETS["dstu"].model_dump(mode="json")
    data["layout"].update(layout)
    return data


def _report(**kw):
    data = dict(id=1, kind="lab", level="university", language="uk", standard="dstu", title="ЛР", discipline="Д",
                ministry="", institution="ХНУРЕ", city="Харків", faculty="", department="", teacher="Т",
                teacher_gender="f", teacher_position="", student_name="С", student_gender="m", group="Г",
                work_date="2025", goal="Мета.", introduction="", conclusion="Висновок.", bibliography=None, meta={},
                sections=[{"title": "Хід", "blocks": [{"type": "text", "text": "Текст."}]}])
    data.update(kw)
    return SimpleNamespace(**data)


def test_presets_are_the_standards():
    for name, profile in PRESETS.items():
        assert doc_locale.layout_of(profile) == doc_locale.LAYOUTS[name]
    assert PRESETS["dstu"].kinds["course"].right_margin_mm == 15


def test_report_with_its_own_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    r = _report(format_profile=_custom(margins_mm=[25, 15, 20, 30], font_pt=13, h1_upper=False))
    loc = doc_locale.of_report(r)
    assert loc.custom is not None and loc.standard == "dstu" and loc.layout.margins_mm == (25, 15, 20, 30)
    doc = Document(build_report_docx(r))
    section = doc.sections[0]
    assert (round(section.top_margin.mm), round(section.right_margin.mm)) == (25, 15)
    assert doc.styles["Normal"].font.size == Pt(13)
    assert "Мета роботи" in [p.text for p in doc.paragraphs]          # no capitals in this profile
    assert "margin: 25mm 15mm 20mm 30mm" in build_report_html(r)
    assert "top=25mm" in build_tex_document(r, to_latex_body(r))


def test_broken_profile_falls_back_to_the_standard():
    r = _report(format_profile={"family": "dstu", "layout": {"font_pt": 99}})
    assert doc_locale.of_report(r).custom is None


def test_kind_rules_come_from_the_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    data = PRESETS["dstu"].model_dump(mode="json")
    data["kinds"]["lab"]["new_page_sections"] = True
    data["kinds"]["lab"]["right_margin_mm"] = 12
    r = _report(format_profile=data)
    assert round(Document(build_report_docx(r)).sections[0].right_margin.mm) == 12


def test_profile_crud_and_report(client, auth_headers):
    listed = client.get("/profiles", headers=auth_headers).json()
    assert [p["id"] for p in listed["presets"]] == ["dstu", "it", "intl", "sk"] and listed["own"] == []

    created = client.post("/profiles", headers=auth_headers,
                          json={"name": "ХНУРЕ, економіка 2022", "data": _custom(margins_mm=[25, 15, 20, 30])})
    assert created.status_code == 201
    pid = created.json()["id"]

    report = client.post("/reports", headers=auth_headers, json={**_BODY, "profile_id": pid}).json()
    assert report["profile_id"] == pid and report["format_profile"]["layout"]["margins_mm"] == [25, 15, 20, 30]

    # changing the profile changes the reports laid out by it
    client.put(f"/profiles/{pid}", headers=auth_headers, json={"data": _custom(margins_mm=[25, 10, 20, 30])})
    again = client.get(f"/reports/{report['id']}", headers=auth_headers).json()
    assert again["format_profile"]["layout"]["margins_mm"] == [25, 10, 20, 30]

    # back to a built-in standard
    plain = client.patch(f"/reports/{report['id']}", headers=auth_headers,
                         json={"standard": "dstu", "profile_id": None}).json()
    assert plain["profile_id"] is None and plain["format_profile"] is None

    # deleting the profile keeps the copy in the reports that used it
    client.patch(f"/reports/{report['id']}", headers=auth_headers, json={"profile_id": pid})
    assert client.delete(f"/profiles/{pid}", headers=auth_headers).status_code == 204
    kept = client.get(f"/reports/{report['id']}", headers=auth_headers).json()
    assert kept["profile_id"] is None and kept["format_profile"]["layout"]["margins_mm"] == [25, 10, 20, 30]


def test_profile_validation_and_ownership(client, auth_headers):
    bad = _custom(margins_mm=[25, 15, 200, 30])
    assert client.post("/profiles", headers=auth_headers, json={"name": "X", "data": bad}).status_code == 422
    missing = copy.deepcopy(PRESETS["dstu"].model_dump(mode="json"))
    del missing["kinds"]["course"]
    assert client.post("/profiles", headers=auth_headers, json={"name": "X", "data": missing}).status_code == 422
    assert client.patch("/reports/1", headers=auth_headers, json={"profile_id": 999}).status_code in (404,)
    # someone else's profile
    other = client.post("/auth/register", json={"email": "other@example.com", "password": "password123"}).json()
    theirs = client.post("/profiles", headers={"Authorization": f"Bearer {other['access_token']}"},
                         json={"name": "Їхній", "data": _custom()}).json()["id"]
    assert client.put(f"/profiles/{theirs}", headers=auth_headers, json={"name": "Мій"}).status_code == 404
    report = client.post("/reports", headers=auth_headers, json=_BODY).json()
    assert client.patch(f"/reports/{report['id']}", headers=auth_headers,
                        json={"profile_id": theirs}).status_code == 404


def test_templates_endpoint_gives_the_presets(client):
    presets = client.get("/templates").json()["locales"]["presets"]
    assert ProfileData.model_validate(presets["it"]) == PRESETS["it"]


# ── a profile made from a real methodology (services/profile_library.py) ────

def _nure_report(kind="essay", library="nure-econ-2022", **kw):
    from app.services.profile_library import LIBRARY
    data = LIBRARY[library]["data"].model_dump(mode="json")
    return _report(kind=kind, format_profile=data, introduction="Вступ.", bibliography=["Джерело"], sections=[
        {"title": "Теоретичні аспекти", "blocks": [],
         "subsections": [{"title": "Поняття", "blocks": [
             {"type": "text", "text": "Витрати розраховують за формулою:"},
             {"type": "formula", "latex": "П = В / З \\cdot 100"},
             {"type": "text", "text": "де П – питома вага, %;\nВ – сума витрат, грн."},
             {"type": "table", "caption": "Показники", "header": 1, "rows": [["Показник"], ["1"]]}]}]}], **kw)


def test_library_profile_lists_every_instruction():
    from app.services.profile_library import LIBRARY
    data = LIBRARY["nure-econ-2022"]["data"]
    ids = [i.id for i in data.source.instructions]
    assert len(ids) == len(set(ids)) and len(ids) > 100
    assert {i.status for i in data.source.instructions} <= {"applied", "check", "student", "manual", "info"}   # none planned
    # nothing left to the student to fix by hand (10.4, a multi-line formula, is done since 2026-12-11)
    assert not [i.id for i in data.source.instructions if i.status == "manual"]
    assert all(i.how or i.status in ("applied", "info") for i in data.source.instructions)
    assert ProfileData.model_validate(data.model_dump(mode="json")) == data



_DEPARTMENTS = ("nure-mte-bachelor-2020", "nure-meepp-bachelor-2019", "nure-sp-master-2021", "nure-itp-master-2018")


def test_department_profiles_list_every_instruction():
    """The methodologies of other ХНУРЕ departments: every instruction, and what MLGR does not do yet is said."""
    from app.services.profile_library import LIBRARY
    for key in _DEPARTMENTS:
        data = LIBRARY[key]["data"]
        items = data.source.instructions
        ids = [i.id for i in items]
        assert len(ids) == len(set(ids)) and len(ids) > 90, key
        assert {i.status for i in items} <= {"applied", "check", "student", "manual", "info"}, key
        assert all(i.how or i.status in ("applied", "info") for i in items), key
        assert data.source.url.startswith("http"), key
        assert ProfileData.model_validate(data.model_dump(mode="json")) == data
        manual = {i.id: i for i in items if i.status == "manual"}
        # what MLGR does not do yet is told honestly, with the way round in Word
        assert manual and all("Word" in i.how for i in manual.values()), key
        # done since: «Додаток А», the titles of the elements, the key words, the ABSTRACT, page numbers
        done = [i for i in items if i.status == "applied"]
        assert any("Додаток" in i.text for i in done) and any("Перелік умовних позначень" in i.text for i in done)
        assert any("номер" in i.text and "крапки" in i.text for i in done), key
    texts = lambda key: " ".join(i.text for i in LIBRARY[key]["data"].source.instructions)
    assert "англійською" in texts("nure-mte-bachelor-2020") and "ГЮІК" in texts("nure-meepp-bachelor-2019")
    assert "ГЮИК" in texts("nure-itp-master-2018") and "ГЮИК" not in texts("nure-sp-master-2021")


def test_department_profiles_in_word(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    margins = lambda s: [round(m.mm) for m in (s.top_margin, s.right_margin, s.bottom_margin, s.left_margin)]
    # bachelor (МТЕ): 20/10/20/30, «Таблиця» on the left, «ПЕРЕЛІК ПОСИЛАНЬ», two blank lines after 1.1
    doc = Document(build_report_docx(_nure_report(library="nure-mte-bachelor-2020")))
    paras = {p.text: p for p in doc.paragraphs}
    assert margins(doc.sections[-1]) == [20, 10, 20, 30]
    assert not paras["Таблиця 1.1 – Показники"].paragraph_format.first_line_indent
    assert "ПЕРЕЛІК ПОСИЛАНЬ" in paras and "ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАННЯ" not in paras
    line = Pt(14 * 1.15 * 1.5)
    assert paras["1 ТЕОРЕТИЧНІ АСПЕКТИ"].paragraph_format.space_after == 0
    assert abs(paras["1.1 Поняття"].paragraph_format.space_after - 2 * line) < Pt(0.1)
    assert paras["де П – питома вага, %;"].paragraph_format.first_line_indent == 0
    meepp = {p.text for p in Document(build_report_docx(_nure_report(library="nure-meepp-bachelor-2019"))).paragraphs}
    assert "ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАННЯ" in meepp
    # master (системотехніка): 20/10/20/25, interval 1,3, one blank line after each heading, also between two
    doc = Document(build_report_docx(_nure_report(library="nure-sp-master-2021")))
    paras = {p.text: p for p in doc.paragraphs}
    assert margins(doc.sections[-1]) == [20, 10, 20, 25]
    assert doc.styles["Normal"].paragraph_format.line_spacing == 1.3
    line = Pt(14 * 1.15 * 1.3)
    assert abs(paras["1 ТЕОРЕТИЧНІ АСПЕКТИ"].paragraph_format.space_after - line) < Pt(0.1)
    assert abs(paras["1.1 Поняття"].paragraph_format.space_after - line) < Pt(0.1)
    assert not paras["Таблиця 1.1 – Показники"].paragraph_format.first_line_indent
    assert "ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАНЬ" in paras


def test_department_profiles_in_pdf_and_latex():
    for key in _DEPARTMENTS:
        r = _nure_report("thesis", library=key, abstract="Об’єкт дослідження.", keywords="метод, модель")
        html = build_report_html(r)
        assert ".table-caption { text-indent: 0cm; text-align: left;" in html, key
        assert '<p class="where">де П – питома вага, %;</p>' in html, key
        tex = build_tex_document(r, to_latex_body(r))
        assert "\\hyphenpenalty=10000" in tex, key

def test_nure_profile_in_word(tmp_path, monkeypatch):
    monkeypatch.setenv("GENERATED_DIR", str(tmp_path))
    doc = Document(build_report_docx(_nure_report()))
    section = doc.sections[-1]
    assert [round(m.mm) for m in (section.top_margin, section.right_margin, section.bottom_margin,
                                  section.left_margin)] == [25, 15, 20, 30]
    paras = {p.text: p for p in doc.paragraphs}
    line = Pt(14 * 1.15 * 1.5)
    # 1 РОЗДІЛ and 1.1 right under it: no blank lines between them, two after the subsection
    assert paras["1 ТЕОРЕТИЧНІ АСПЕКТИ"].paragraph_format.space_after == 0
    assert abs(paras["1.1 Поняття"].paragraph_format.space_after - 2 * line) < Pt(0.1)
    # «Таблиця 1.1 – Показники» from the paragraph indent; «де …» under the formula without it
    assert round(paras["Таблиця 1.1 – Показники"].paragraph_format.first_line_indent.cm, 2) == 1.25
    assert paras["де П – питома вага, %;"].paragraph_format.first_line_indent == 0
    assert paras["В – сума витрат, грн."].paragraph_format.first_line_indent is None
    assert "ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАННЯ" in paras
    # ЗМІСТ in ordinary letters
    assert any(t.startswith("1 Теоретичні аспекти") for t in paras) and any(t.startswith("Вступ") for t in paras)
    lab = [p.text for p in Document(build_report_docx(_nure_report("lab", goal="Мета."))).paragraphs]
    assert "ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАННЯ" in lab


def test_nure_profile_in_pdf_and_latex():
    r = _nure_report()
    html = build_report_html(r)
    assert ".table-caption { text-indent: 1.25cm; text-align: left;" in html
    assert '<p class="where">де П – питома вага, %;</p>' in html
    tex = build_tex_document(r, to_latex_body(r))
    assert "\\hyphenpenalty=10000" in tex and "margin={1.25cm,0pt}" in tex
    assert "\\noindent де П" in to_latex_body(r)
    # the standards keep hyphenation and their table captions
    plain = _report()
    assert "\\hyphenpenalty" not in build_tex_document(plain, to_latex_body(plain))


def test_library_profile_copy(client, auth_headers):
    listed = client.get("/profiles", headers=auth_headers).json()
    assert [p["id"] for p in listed["library"]] == ["nure-econ-2022", "nure-mte-bachelor-2020",
                                                    "nure-meepp-bachelor-2019", "nure-sp-master-2021",
                                                    "nure-itp-master-2018"]
    first = client.post("/profiles/library/nure-econ-2022", headers=auth_headers)
    assert first.status_code == 200 and first.json()["data"]["source"]["instructions"]
    again = client.post("/profiles/library/nure-econ-2022", headers=auth_headers).json()
    assert again["id"] == first.json()["id"]                     # the same copy, not a new one
    assert client.post("/profiles/library/nope", headers=auth_headers).status_code == 404
    report = client.post("/reports", headers=auth_headers, json={**_BODY, "profile_id": again["id"]}).json()
    assert report["format_profile"]["kinds"]["essay"]["tight_headings"] is True
    assert "source" not in report["format_profile"]       # the report keeps the rules, not the list
