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
    assert [p["id"] for p in listed["presets"]] == ["dstu", "it", "intl"] and listed["own"] == []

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
