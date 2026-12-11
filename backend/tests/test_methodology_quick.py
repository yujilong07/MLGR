"""A methodology read by rules, without the model (services/methodology_quick.py, routes/profiles.py)."""
import io

from docx import Document

from app.services import methodology_import as mi
from app.services import methodology_quick as quick

# from the ХНУРЕ methodology (2022), as its PDF gives them
MV = """1 Загальні положення ........................................ 5
1 ЗАГАЛЬНІ ВИМОГИ
Пояснювальна записка друкується засобами комп’ютерної техніки на аркушах білого паперу формату A4 (210 x 297 мм) відповідно до таких параметрів:
‒ шрифт Times New Roman, кегль 14;
‒ поля на сторінці: праве – 1,5 см, ліве – 3 см, верхнє – 2,5 та нижнє – 2 см,
‒ абзацний відступ 5 друкованих знаків (1,25 см);
‒ міжрядковий інтервал – 1,5;
Заголовки структурних частин РЕФЕРАТ, ЗМІСТ, ВСТУП, ВИСНОВКИ і заголовки розділів друкують великими літерами напівжирним шрифтом та розміщують по центру рядка без крапки в кінці, не підкреслюючи.
Всі структурні частини мають починатися з нової сторінки.
Заголовки підрозділів, пунктів і підпунктів розміщуються з абзацним відступом та виконуються малими літерами (крім першої літери) не підкреслюючи, без крапки в кінці.
Переноси слів в заголовках розділу та у тексті пояснювальної записки не допускаються.
Відстань між заголовками й попереднім та наступним текстом – два рядки.
Відстань між основами рядків заголовка, а також між двома заголовками приймають такою, як у тексті.
2 НУМЕРАЦІЯ СТОРІНОК
Номер сторінки проставляють у правому верхньому куті сторінки без крапки в кінці, шрифт Times New Roman, 14 кегель.
Нумерація ведеться у межах розділу арабськими цифрами.
У таблицях дозволяється використовувати розмір шрифту 12 пт, міжрядковий інтервал – 1,0.
Вище та нижче таблиці потрібно залишити по одному вільному (пустому) рядку.
Пункти та підпункти можуть мати заголовки.
Наприклад, ТОВ «Сонце».
Іванов І. І. Основи економіки : навч. посіб. Харків : ХНУРЕ, 2020. 240 с.
УДК 378.14"""


def test_key_settings_without_the_model():
    profile, _ = quick.read(MV, "МВ ХНУРЕ")
    layout, lab = profile["layout"], profile["kinds"]["lab"]
    assert profile["family"] == "dstu"
    assert layout["font_pt"] == 14 and layout["line_spacing"] == 1.5 and layout["indent_cm"] == 1.25
    assert layout["margins_mm"] == [25, 15, 20, 30]
    assert layout["page_number"] == "top-right" and layout["table_pt"] == 12 and layout["hyphenation"] is False
    assert layout["h1_upper"] is True and layout["h1_align"] == "center" and layout["sub_indent"] is True
    assert lab["new_page_sections"] and lab["local_numbering"] and lab["spaced_blocks"] and lab["tight_headings"]
    assert lab["h1_space_after"] == 2 and lab["page_number_pt"] == 14

    ins = profile["source"]["instructions"]
    by_text = {i["text"]: i for i in ins}
    assert by_text["‒ шрифт Times New Roman, кегль 14;"]["status"] == "applied"
    assert "без моделі" in by_text["‒ шрифт Times New Roman, кегль 14;"]["how"]
    # a rule it cannot set is listed to do by hand, not lost
    assert by_text["Пункти та підпункти можуть мати заголовки."]["status"] == "manual"
    assert by_text["Пункти та підпункти можуть мати заголовки."]["how"] == mi.UNREAD
    assert "Наприклад, ТОВ «Сонце»." not in by_text       # an example: among the sentences that are no instructions
    # headings are sections, never instructions; contents lines, samples and the imprint are set aside
    assert ins[0]["section"] == "1 ЗАГАЛЬНІ ВИМОГИ" and by_text[
        "Нумерація ведеться у межах розділу арабськими цифрами."]["section"] == "2 НУМЕРАЦІЯ СТОРІНОК"
    texts = " ".join(by_text)
    assert "УДК" not in texts and "навч. посіб" not in texts and "......" not in texts
    assert profile["source"]["title"] == "МВ ХНУРЕ"


def test_settings_of_one_sentence():
    assert quick.settings_of("Поля: ліве — 30 мм, праве — 10 мм, верхнє і нижнє — 20 мм.") == {
        "margin_left_mm": 30, "margin_right_mm": 10, "margin_bottom_mm": 20}
    assert quick.settings_of("Текст друкують через полуторний інтервал.") == {"line_spacing": 1.5}
    assert quick.settings_of("Номери сторінок ставлять внизу посередині.") == {"page_number": "bottom-center"}
    assert quick.settings_of("Лістинги програмного коду друкують шрифтом Courier New 12 пт.") == {"code_pt": 12}
    assert quick.settings_of("Висновки мають бути стислими.") == {}
    # what the model missed in the ХНУРЕ methodology (2026-12-10)
    assert quick.settings_of("Номер супроводжують словом «Таблиця» та розташовують над лівим верхнім кутом таблиці "
                             "з абзацного відступу.") == {"table_caption_align": "indent"}
    assert quick.settings_of("Перший рядок пояснення починають без абзацного відступу словом «де» без двокрапки.") == {
        "formula_where_indent": False}
    assert quick.settings_of("До загальної нумерації включаються всі аркуші, починаючи з титульного, але номери "
                             "сторінок починають ставити лише з аркушу «СКОРОЧЕННЯ ТА УМОВНІ ПОЗНАКИ».") == {
        "numbers_from_body": True}
    assert quick.settings_of("«ВСТУП», «ВИСНОВКИ», «ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАННЯ» не нумерують, а їх назви є заголовками "
                             "структурних елементів.") == {"references_title": "references_course"}
    assert quick.settings_of("13 Перелік джерел посилання ........ 15") == {}


def _docx(text: str) -> bytes:
    document = Document()
    for line in text.split("\n"):
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()



def test_settings_of_the_other_departments():
    """Sentences of the МТЕ, МЕЕПП and КМІТ methodologies (profile_library_nure), word for word."""
    of = quick.settings_of
    assert of("Титульний аркуш та аркуш завдання включають до загальної нумерації ПЗ, але номер не ставлять, на "
              "наступних сторінках номер проставляють без крапки в правому верхньому куті.") == {
        "numbers_from_body": True, "numbers_start": "abstract", "page_number": "top-right"}
    assert of("Усі структурні елементи до «Змісту» (титульний аркуш, завдання на кваліфікаційну роботу, реферат) "
              "включають до загальної нумерації сторінок пояснювальної записки.") == {
        "numbers_from_body": True, "numbers_start": "contents"}
    assert of("Посередині рядка над заголовком малими літерами з першої великої має бути надруковано слово «Додаток» "
              "і велика літера, що позначає додаток.") == {"appendix_upper": False}
    assert of("Посередині рядка — слово «ДОДАТОК» і літера.")["appendix_upper"] is True
    assert of("Рекомендовано додавати їх перед текстом реферату великими літерами в рядок з прямим порядком слів у "
              "називному відмінку однини, розташованих за абеткою мови звіту та розділених комами.") == {
        "keywords_sorted": True}
    assert of("Реферат подається українською та англійською мовами.") == {"abstract_english": True}
    # every one of them is a setting an uploaded methodology can give
    assert {"numbers_start", "appendix_upper", "keywords_sorted", "abstract_english"} <= set(mi.SETTINGS)

def test_quick_result_while_the_model_reads(client, auth_headers, monkeypatch):
    monkeypatch.setattr(mi, "dispatch", lambda import_id: None)          # the model never gets to it
    created = client.post("/profiles/imports", headers=auth_headers,
                          files={"file": ("mv_khnure.docx", _docx(MV), "application/octet-stream")}).json()
    result = client.get(f"/profiles/imports/{created['id']}/quick", headers=auth_headers)
    assert result.status_code == 200
    body = result.json()
    assert body["profile"]["layout"]["margins_mm"] == [25, 15, 20, 30] and body["title"] == "mv khnure"
    # the profile saves like any other; the model's reading is not touched
    saved = client.post("/profiles", headers=auth_headers, json={"name": "Швидко", "data": body["profile"]})
    assert saved.status_code == 201
    assert client.get("/profiles/imports/latest", headers=auth_headers).json()["id"] == created["id"]
    skipped = client.get(f"/profiles/imports/{created['id']}/quick/skipped", headers=auth_headers).json()
    assert any(s["aside"] and "УДК" in s["text"] for s in skipped) and any(s["heading"] for s in skipped)
    assert any(s["text"] == "Наприклад, ТОВ «Сонце»." and not s["aside"] for s in skipped)
    other = client.post("/auth/register", json={"email": "q@example.com", "password": "password123"}).json()
    assert client.get(f"/profiles/imports/{created['id']}/quick",
                      headers={"Authorization": f"Bearer {other['access_token']}"}).status_code == 404


def test_auto_of_one_sentence():
    from app.services.methodology_import import ADDED, AUTO
    cases = {
        "Після номера розділу крапку не ставлять.": "headings_plain",
        "Посередині рядка друкується слово «ДОДАТОК».": "appendix_heading",
        "Переліки скорочень та умовних познак слід розташовувати стовпцем за абеткою.": "abbreviations_columns",
        "Перед копією документа розміщують аркуш, на якому посередині друкують слово «ДОДАТОК».": "pdf_appendix",
        "Назву виконують маленькими літерами, пояснювальні дані – під рисунком.": "figure_legend",
        "Не можна розміщувати назви підрозділів в нижній частині сторінки, якщо після назви буде лише один рядок.":
            "keep_heading",
        "Для цього слід використовувати нерозривний пробіл.": "units_nbsp",
        "Перелік джерел має бути наведений після структурного елементу «ВИСНОВКИ».": "references_list",
    }
    for sentence, name in cases.items():
        assert quick.auto_of(sentence) == name, sentence
        assert name in AUTO or name in ADDED
    assert quick.auto_of("Висновки мають бути стислими.") is None
    assert quick.auto_of("Заголовок таблиці повинен бути стислим.") is None


def test_rules_of_a_real_reading_2026_12_11():
    from app.services.methodology_quick import auto_of, checked
    assert auto_of("Шрифт друку має бути чітким, стрічка – чорного кольору, середньої жирності.") == "black_text"
    assert auto_of("Щільність тексту має бути однаковою.") == "black_text"
    assert auto_of("Слово «Таблиця» пишуть маленькими літерами (крім першої літери).") == "table_caption"
    assert auto_of("Заголовок таблиці виконують маленькими літерами (крім першої літери) та розташовують "
                   "над таблицею праворуч від надпису.") == "table_caption"
    assert auto_of("Формули розміщують безпосередньо після тексту, в якому вони згадуються, посередині рядка.") == "formula_layout"
    assert auto_of("Номер формули чи рівняння друкують на їх рівні праворуч у крайньому положенні в круглих дужках.") == "formula_layout"
    assert auto_of("У багаторядкових формулах або рівняннях їхній номер проставляють на рівні останнього рядка.") == "formula_layout"
    assert checked("Нумерують лише ті формули, на які є посилання в тексті.")
