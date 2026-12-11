"""The text checker (services/text_check.py): what it finds, what it leaves alone, where it points."""
from types import SimpleNamespace

from app.schemas.profile import ProfileOut
from app.services.content import bind_units
from app.services.latex_doc import to_latex_body
from app.services.profile_library import NURE_ECON_2022
from app.services.profiles import CHECKER_HOW, Instruction, upgrade_instruction
from app.services.text_check import check
from tests.conftest import make_png


def _report(sections=None, **kw):
    data = dict(kind="course", level="university", language="uk", standard="dstu", format_profile=None, goal="",
                introduction="", conclusion="", bibliography=[], meta={}, title="Тема",
                sections=sections or [{"title": "Аналіз", "blocks": []}])
    data.update(kw)
    return SimpleNamespace(**data)


def _found(report, rule=None, images=None):
    issues = check(report, images)["issues"]
    return [i for i in issues if rule is None or i["rule"] == rule]


def _marked(issue):
    start, end = issue["mark"]
    return issue["excerpt"][start:end]


def _text(text, **kw):
    return _report([{"title": "Аналіз", "blocks": [{"type": "text", "text": text}]}], **kw)


def test_units_glued_to_numbers_and_dots_after_them():
    found = _found(_text("Маса 5кг, частка 45%, температура 20°С. Кут 30° і 5-й рядок, 3D-модель. "
                         "Маса 5 кг. маси, 26 с. тексту, 5 тис. грн."), "units")
    assert [_marked(i) for i in found] == ["5кг", "45%", "20°С", "5 кг."]
    assert "«45 %»" in found[1]["message"] and found[0]["at"] == "0#0"


def test_digit_groups_skip_codes_and_years():
    found = _found(_text("Сума 12500 грн і 1500 грн, у 2022 р., за ДСТУ 8302:2015, код ЄДРПОУ 12345678, "
                         "тел. 0501234567, частка 0,12345 і 12 500 грн."), "numbers")
    assert [_marked(i) for i in found] == ["12500", "1500"]
    assert "«12 500»" in found[0]["message"]


def test_decimal_point_but_not_numbers_of_parts_or_versions():
    report = _report([{"title": "Аналіз", "blocks": [
        {"type": "text", "text": "Коефіцієнт 0.75, у підрозділі 1.1, рис. 1.1, Python 3.11, 12.05.2023, "
                                 "за формулою (1.1) і $x = 0.5$."},
        {"type": "formula", "latex": "a = b"},
        {"type": "table", "caption": "Дані", "rows": [["Показник", "Значення"], ["Темп", "1.5"]]},
    ], "subsections": [{"title": "Огляд", "blocks": []}]}])
    found = _found(report, "numbers")
    assert [_marked(i) for i in found] == ["0.75", "1.5"]
    assert found[1]["at"] == "0#2"            # in the table


def test_signs_in_words_but_not_in_formulas_arrows_or_menus():
    found = _found(_text("Значення x = 5, а y > 3. Формула $a = b$; стрілка -> і => ; Файл > Зберегти; тег <div>."),
                   "signs")
    assert [_marked(i) for i in found] == ["=", ">"]
    assert "«дорівнює»" in found[0]["message"] and "«більше»" in found[1]["message"]


def test_colon_before_a_list():
    found = _found(_text("Переваги методу.\n– швидкість;\n– точність.\nНедоліки такі:\n– ціна."), "lists")
    assert len(found) == 1 and found[0]["excerpt"] == "Переваги методу."


def test_headings():
    report = _report([{"title": "АНАЛІЗ РИНКУ ПОСЛУГ", "blocks": [],
                       "subsections": [{"title": "огляд літератури.", "blocks": []},
                                       {"title": "iOS і Android", "blocks": []}]}])
    found = _found(report, "headings")
    assert [(i["at"], i["message"].split(" ")[0]) for i in found] == [("0", "Назву"), ("0.0", "У"), ("0.0", "Назва")]


def test_references_to_tables_and_formulas_and_their_style():
    report = _report([{"title": "Аналіз", "blocks": [
        {"type": "text", "text": "Дані наведено в таблиці 1.1 і табл. 1.3, розрахунок — за формулою (1.1)."},
        {"type": "table", "caption": "Перша", "rows": [["a"], ["1"]]},
        {"type": "table", "caption": "", "rows": [["b"], ["2"]]},
        {"type": "table", "caption": "Третя", "rows": [["c"], ["3"]]},
        {"type": "formula", "latex": "a=b"}, {"type": "formula", "latex": "c=d"},
    ]}])
    found = _found(report)
    by_rule = {}
    for issue in found:
        by_rule.setdefault(issue["rule"], []).append(issue["message"])
    assert by_rule["table_refs"] == ["На таблицю 1.2 немає посилання в тексті."]
    assert by_rule["formula_refs"] == ["На формулу (1.2) немає посилання в тексті."]
    assert by_rule["captions"] == ["Таблиця 1.2 без назви — допишіть її над таблицею."]
    assert len(by_rule["ref_style"]) == 1 and "«табл.»" in by_rule["ref_style"][0]


def test_figures_by_their_document_numbers(client, auth_headers, report_id):
    client.patch(f"/reports/{report_id}", headers=auth_headers, json={
        "kind": "essay", "introduction": "Див. рисунки 1.1–1.2.",
        "sections": [{"title": "Огляд", "blocks": [{"type": "text", "text": "Текст."}]}]})
    for caption in ("Схема", "Графік", None):        # None: the caption it got on upload, «Зображення 1»
        img = client.post("/upload/image", headers=auth_headers, data={"report_id": report_id, "section_path": "0"},
                          files={"file": ("a.png", make_png(), "image/png")}).json()
        if caption:
            client.patch(f"/reports/{report_id}/images/{img['id']}", headers=auth_headers, json={"caption": caption})
    result = client.get(f"/reports/{report_id}/check", headers=auth_headers).json()
    messages = [i["message"] for i in result["issues"]]
    assert "На рисунок 1.3 немає посилання в тексті." in messages
    assert "Рисунок 1.3 без назви — допишіть її під рисунком." in messages
    assert not any("1.1" in m or "1.2" in m for m in messages)
    assert {r["key"] for r in result["rules"]} >= {"figure_refs", "units", "signs"}


def test_sources_cited_and_their_order():
    report = _text("Як показано в [2; 3, с. 45], а також [1–2]. Інтервал $[0, 1]$ і [0, 1] — не посилання. "
                   "Ще [7].", bibliography=["Перше.", "Друге.", "Третє.", "Четверте."])
    found = _found(report)
    messages = [i["message"] for i in found if i["rule"] in ("source_refs", "source_order")]
    assert messages == ["Посилання [7] — такого джерела в переліку немає.",
                        "На джерело 4 немає посилання в тексті.",
                        "Джерела мають іти в порядку першого посилання: [2] згадано в тексті раніше за [1]."]
    assert next(i for i in found if "джерело 4" in i["message"])["at"] == "bibliography#3"


def test_rules_follow_the_language_and_kind():
    lab = check(_text("Value 0.75 and 45%, x = 5.", language="en", kind="lab"))
    keys = {r["key"] for r in lab["rules"]}
    assert "numbers" not in keys and "signs" not in keys and "figure_refs" not in keys
    assert lab["issues"] == []
    it = {r["key"] for r in check(_text("Valore 0.75", language="it", standard="it"))["rules"]}
    assert "numbers" in it and "signs" not in it and "source_order" not in it


def test_slovak_references_and_numbers():
    report = _report([{"title": "Analýza", "blocks": [
        {"type": "text", "text": "Údaje sú v tabuľke 1.1 a tab. 1.2, hodnota 0.75 podľa vzorca (1.1)."},
        {"type": "table", "caption": "Prvá", "rows": [["a"], ["1"]]},
        {"type": "table", "caption": "Druhá", "rows": [["b"], ["2"]]},
        {"type": "table", "caption": "Tretia", "rows": [["c"], ["3"]]},
        {"type": "formula", "latex": "a=b"}, {"type": "formula", "latex": "c=d"},
    ]}], language="sk", standard="sk")
    by_rule = {}
    for issue in _found(report):
        by_rule.setdefault(issue["rule"], []).append(issue)
    assert [_marked(i) for i in by_rule["numbers"]] == ["0.75"]
    assert len(by_rule["table_refs"]) == 1 and "1.3" in by_rule["table_refs"][0]["message"]
    assert len(by_rule["formula_refs"]) == 1 and "1.2" in by_rule["formula_refs"][0]["message"]
    assert len(by_rule["ref_style"]) == 1


def test_a_clean_text_has_no_findings():
    report = _report([{"title": "Аналіз ринку", "blocks": [
        {"type": "text", "text": "Маса 5 кг і частка 45 % при 20 °С; сума 12 500 грн, коефіцієнт 0,75 [1].\n"
                                 "Переваги такі:\n– швидкість;\n– точність.\nДані — у таблиці 1.1 і за формулою (1.1)."},
        {"type": "table", "caption": "Показники", "rows": [["a"], ["1,5"]]},
        {"type": "formula", "latex": "a=b"},
    ]}], bibliography=["Джерело."])
    assert _found(report) == []


def test_no_break_space_between_number_and_unit():
    assert bind_units("маса 20 кг, 45 % і 20 °С; 30 ° кут") == "маса 20 кг, 45 % і 20 °С; 30 ° кут"
    tex = to_latex_body(_text("Маса 20 кг."))
    assert "20~кг" in tex


def test_checker_instructions():
    statuses = {i.id: i.status for i in NURE_ECON_2022}
    assert all(statuses[n] == "check" for n in ("1.15", "4.2", "5.2", "5.4", "5.11", "7.4", "8.12", "9.1", "11.1",
                                                 "11.3", "13.2", "13.3"))
    assert statuses["4.3"] == "applied" and statuses["10.5"] == "check"
    assert not any("Буде в перевірці" in i.how for i in NURE_ECON_2022)


def test_saved_planned_checker_instructions_now_check():
    old = "Буде в перевірці тексту (наступний етап): MLGR знайде такі місця й попередить."
    assert upgrade_instruction({"id": "1", "text": "x", "status": "planned", "how": old})["status"] == "check"
    shared = upgrade_instruction({"id": "2", "text": "x", "status": "planned", "how": f"Правило: кома. {old}"})
    assert shared == {"id": "2", "text": "x", "status": "check", "how": f"Правило: кома. {CHECKER_HOW}"}
    other = {"id": "3", "text": "x", "status": "planned", "how": f"Кнопка «Підрозділ». {old}"}
    assert upgrade_instruction(other) == other
    assert Instruction.model_validate({"id": "4", "text": "x", "status": "planned", "how": old}).status == "check"
    out = ProfileOut(id=1, name="n", family="dstu", updated_at="2026-12-09T00:00:00",
                     data={"source": {"title": "t", "instructions": [{"id": "1", "text": "x", "status": "planned",
                                                                      "how": old}]}})
    assert out.data["source"]["instructions"][0]["status"] == "check"
