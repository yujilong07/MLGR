"""An uploaded methodology → a format profile with all its instructions
(services/methodology_text.py, services/methodology_import.py, routes/profiles.py)."""
import io
from datetime import datetime, timedelta, timezone

import pytest
from docx import Document
from sqlmodel import Session

from app.models.report import MethodologyImport
from app.services import methodology_import as mi
import re

from app.services.methodology_text import TextError, extract_text, group, segments, set_aside

RULES = ["Поля: праве – 1,5 см, ліве – 3 см, верхнє – 2,5 см, нижнє – 2 см.",
         "Шрифт Times New Roman, кегль 14, інтервал 1,5.",
         "Назви фірм пишуть у лапках."]


def _docx(paragraphs) -> bytes:
    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# ── the text ────────────────────────────────────────────────────────────────

def test_sentences_hold_the_whole_text():
    text = "1 ЗАГАЛЬНІ ВИМОГИ\n" + "\n".join(
        f"Абзац {n} про оформлення, перенесений\nна інший рядок. " + "Ще одне речення. " * (n % 5) for n in range(300))
    text += "\n‒ шрифт 14;\n‒ інтервал 1,5;\n" + "Дуже довгий абзац без крапок " * 200
    sentences = segments(text)
    assert " ".join(" ".join(sentences).split()) == " ".join(text.split())     # every word, in order
    assert sentences[0] == "1 ЗАГАЛЬНІ ВИМОГИ" and "‒ шрифт 14;" in sentences
    assert "Абзац 0 про оформлення, перенесений на інший рядок." in sentences   # a PDF line break joined
    assert max(map(len, sentences)) <= 900
    # an initial or a short abbreviation does not end a sentence
    assert segments("Іванов І. І. Економіка. Київ : вид-во ім. Шевченка, 2020. С. 5.") == [
        "Іванов І. І. Економіка.", "Київ : вид-во ім. Шевченка, 2020.", "С. 5."]
    # a line in capitals inside an open quote is no heading
    assert segments("Структурні елементи «РЕФЕРАТ», «СКОРОЧЕННЯ ТА\nУМОВНІ ПОЗНАКИ», «ПЕРЕЛІК ДЖЕРЕЛ\n"
                    "ПОСИЛАННЯ» не нумерують.\nУМОВНІ ПОЗНАКИ") == [
        "Структурні елементи «РЕФЕРАТ», «СКОРОЧЕННЯ ТА УМОВНІ ПОЗНАКИ», «ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАННЯ» не нумерують.",
        "УМОВНІ ПОЗНАКИ"]
    parts = group(sentences, limit=3000)
    assert len(parts) > 1 and [k for part in parts for k in part] == list(range(1, len(sentences) + 1))
    assert group(sentences, numbers=[2, 5, 9]) == [[2, 5, 9]]


NOT_RULES = ["1 Загальні положення ........................................ 5",            # contents
             "Іванов І. І. Основи економіки : навч. посіб. Харків : ХНУРЕ, 2020. 240 с.",  # a sample entry
             "УДК 378.14",                                                                 # the imprint
             "12",                                                                         # a page number
             "Затверджено кафедрою, протокол № 5 від 12.04.2022."]
KEPT = ["1 ЗАГАЛЬНІ ВИМОГИ",                                                  # a heading
        "Список джерел оформлюють за ДСТУ 8302:2015, наприклад: Іванов І. І.",  # a rule beside a sample
        "Номери сторінок ставлять у правому верхньому куті.",
        "Рисунки нумерують у межах розділу."]


def test_plain_non_instructions_are_set_aside():
    assert set_aside(NOT_RULES) == [1, 2, 3, 4, 5]
    assert set_aside(KEPT) == []
    # a short piece of a sample between two others goes with them
    assert set_aside([NOT_RULES[1], "Вісник ХНУРЕ.", NOT_RULES[1], KEPT[2]]) == [1, 2, 3]


def test_text_of_docx_and_pdf():
    body = ["1 ЗАГАЛЬНІ ВИМОГИ"] + RULES * 10
    text, _ = extract_text(_docx(body), "mv.docx")
    assert "кегль 14" in text and text.count("Назви фірм") == 10

    from weasyprint import HTML
    pdf = HTML(string="<html><body>" + "".join(f"<p>{line}</p>" for line in body) + "</body></html>").write_pdf()
    text, pages = extract_text(pdf, "mv.pdf")
    assert "верхнє – 2,5 см" in text and pages >= 1


def test_files_that_cannot_be_read():
    with pytest.raises(TextError):
        extract_text(b"hello", "notes.txt")
    with pytest.raises(TextError):
        extract_text(_docx(["Коротко."]), "empty.docx")           # a scan gives no text either
    with pytest.raises(TextError):
        extract_text(b"%PDF-1.4 broken", "broken.pdf")


# ── the profile from the model's answers ───────────────────────────────────

def _item(s, type_, **kw):
    return {"s": s if isinstance(s, list) else [s], "type": type_, **kw}


SENTENCES = ["МЕТОДИЧНІ ВКАЗІВКИ", "1 ЗАГАЛЬНІ ВИМОГИ", RULES[0], "Кегль 14.", "Кегль 12.", "Код 50 pt.",
             "Курсова: 2 рядки після заголовка.", "Шапка таблиці повторюється.", "Текст вирівнюють магією.",
             "У десяткових дробах ціле відділяють комою.", RULES[2], "Роботу переплітають.", "Мета вказівок.", "Підписи рисунків слід ставити знизу."]


def test_assemble_applies_only_what_fits():
    parts = [{"title": "Методичні вказівки", "language": "uk", "missing": [14], "items": [
        _item(1, "none"), _item(2, "heading"),
        _item(3, "setting", set={"margin_right_mm": 15, "margin_left_mm": "30", "margin_top_mm": "25 мм",
                                 "margin_bottom_mm": 20}),
        _item(4, "setting", set={"font_pt": 14}),
        _item(5, "setting", set={"font_pt": 12}),                       # contradicts
        _item(6, "setting", set={"code_pt": 50}),                       # does not fit
        _item(7, "setting", kinds=["course"], set={"h1_space_after": 2}),
        _item(8, "auto", auto="table_header_repeat"),
        _item(9, "auto", auto="magic"),                                  # not in the list
        _item(10, "planned", planned="checker"),
        _item(11, "student"),
        _item(12, "manual", note="Переплетіть роботу."),
        _item(13, "info"),
    ]}]
    data, title = mi.assemble(SENTENCES, parts)
    assert title == "Методичні вказівки" and data["family"] == "dstu"
    assert data["layout"]["margins_mm"] == [25, 15, 20, 30] and data["layout"]["font_pt"] == 14
    assert data["kinds"]["course"]["h1_space_after"] == 2 and data["kinds"]["lab"]["h1_space_after"] == 0
    ins = data["source"]["instructions"]
    assert [i["status"] for i in ins] == ["applied", "applied", "manual", "manual", "applied", "applied", "manual",
                                          "check", "student", "manual", "info", "manual"]
    assert "суперечить вказівці 2" in ins[2]["how"] and "значення 50 не підходить" in ins[3]["how"]
    assert data["layout"]["code_pt"] == 12
    assert [i["id"] for i in ins] == [str(n) for n in range(1, 13)]
    # the methodology's own sentence, under its heading; the unanswered one is listed too
    assert ins[0]["text"] == RULES[0] and ins[0]["section"] == "1 ЗАГАЛЬНІ ВИМОГИ"
    assert ins[-1]["text"] == SENTENCES[13] and "не розібрала" in ins[-1]["how"]
    assert data["source"]["sentences"] == 14 and data["source"]["skipped"] == 2
    assert [s["n"] for s in mi.skipped_sentences(SENTENCES, parts)] == [1, 2]


def test_names_from_another_list_and_rules_of_one_sentence():
    sentences = ["Розділи з нової сторінки.", "Номер сторінки праворуч.", "На всі таблиці мають бути посилання.",
                 "Шрифт 14, без переносів.", "Вступ і висновки не нумерують."]
    data, _ = mi.assemble(sentences, [{"language": "uk", "items": [
        _item(1, "auto", auto="new_page_sections"),             # a setting named as auto: switched on
        _item(2, "auto", auto="page_number"),                   # a setting with a value: to be checked
        _item(3, "planned", planned="checker_references"),      # the known name inside
        _item(4, "setting", set={"font_pt": 14}, text="кегль 14"),
        _item(4, "auto", auto="no_hyphenation", text="без переносів"),
        _item(5, "setting", set={"structural_unnumbered": True}),  # an AUTO name given as a setting
    ]}])
    ins = data["source"]["instructions"]
    assert [i["status"] for i in ins] == ["applied", "manual", "check", "applied", "applied", "applied"]
    assert ins[5]["how"].startswith("Вступ, висновки")
    assert data["kinds"]["lab"]["new_page_sections"] is True
    assert "зараз: справа вгорі" in ins[1]["how"]
    assert ins[3]["text"] == ins[4]["text"] == sentences[3]                 # the methodology's own words
    assert ins[3]["how"].startswith("Правило: кегль 14.") and ins[4]["how"].startswith("Правило: без переносів.")


def test_family_follows_the_language():
    data, _ = mi.assemble(["Margini 2,5 cm."], [{"language": "it", "items": [
        _item(1, "setting", set={"margin_top_mm": 25})]}])
    assert data["family"] == "it" and data["layout"]["caption_sep"] == ": "


def test_every_sentence_gets_an_answer(monkeypatch):
    prompts = []

    def fake(prompt, import_id=None):
        prompts.append(prompt)
        if len(prompts) == 1:      # sentences 11..14 of the part; 13 and 14 forgotten, 99 not in it
            return {"language": "uk", "items": [_item(11, "heading"), _item(["12", "99"], "info")]}
        return {"items": [_item(13, "student")]}         # 14 forgotten again, twice; a second 13 is not taken

    monkeypatch.setattr(mi, "_ask", fake)
    result = mi.read_part(SENTENCES, list(range(11, 15)), 2, 5, "Вступ")
    assert [i["s"] for i in result["items"]] == [[11], [12], [13]] and result["missing"] == [14]
    assert result["last_section"] == RULES[2]
    assert "Part 2 of 5. The previous part ended in the section «Вступ»." in prompts[0]
    assert "[11] " + RULES[2] in prompts[0] and "[14] " in prompts[0]
    # asked again about the missing ones only, with the section they are in
    assert "[13] " in prompts[1] and "[14] " in prompts[1] and "[11] " not in prompts[1] and "[12] " not in prompts[1]
    assert f"in the section «{RULES[2]}»" in prompts[1] and "got no item before" in prompts[1]
    assert "[13] " not in prompts[2] and "[14] " in prompts[2]


def test_no_rule_on_a_rule_is_asked_about_again(monkeypatch):
    sentences = ["Сторінки нумерують арабськими цифрами.", "Методичку підготувала кафедра.", "Шрифт слід брати 14.",
                 "Аркуш завдання враховується, його слід рахувати."]
    prompts = []

    def fake(prompt, import_id=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"items": [_item(k, "info") for k in (1, 2, 3)] + [_item(4, "none")]}
        return {"items": [_item(1, "auto", auto="pages_continuous"), _item(3, "info"),       # 3 stays info
                          _item(4, "student")]}

    monkeypatch.setattr(mi, "_ask", fake)
    result = mi.read_part(sentences, [1, 2, 3, 4], 1, 1)
    assert "[1] " in prompts[1] and "[4] " in prompts[1] and "[2] " not in prompts[1]   # 2 reads as no rule
    assert sorted((i["s"], i["type"]) for i in result["items"]) == [
        ([1], "auto"), ([2], "info"), ([3], "info"), ([4], "student")]


def test_an_answer_cut_off_is_read_in_halves(monkeypatch):
    asked = []

    def fake(prompt, import_id=None):
        numbers = [int(n) for n in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        asked.append(numbers)
        if len(numbers) > 3:
            raise mi.Truncated()
        return {"items": [_item(k, "student") for k in numbers]}       # no "info": nothing to recheck

    monkeypatch.setattr(mi, "_ask", fake)
    result = mi.read_part(SENTENCES, list(range(1, 11)), 1, 1)
    assert result["missing"] == [] and sorted(k for i in result["items"] for k in i["s"]) == list(range(1, 11))
    assert asked == [list(range(1, 11)), [1, 2, 3, 4, 5], [1, 2], [3, 4, 5], [6, 7, 8, 9, 10], [6, 7], [8, 9, 10]]


def test_numbers_are_checked_by_the_first_words():
    first, last = 3, 8          # the part holds sentences 3..8
    answer = {"items": [
        _item(4, "setting", w="Поля: праве", set={"margin_right_mm": 15}),   # sentence 3: off by one
        _item(5, "student", w="[5] Кегль 12"),                                 # right, with the tag copied
        _item(6, "info", w="Роботу переплітають"),                             # nowhere near: dropped
        _item(7, "info"),                                                      # nothing to check by
    ]}
    items = mi._items(answer, list(range(first, last + 1)), SENTENCES)
    assert [i["s"] for i in items] == [[3], [5], [7]]


# ── the job and the API ─────────────────────────────────────────────────────

@pytest.fixture
def inline_jobs(monkeypatch, engine):
    """Jobs run at once, in the test's database; the model answers from a script."""
    calls = []

    def fake(prompt, import_id=None):
        calls.append(prompt)
        numbers = [int(n) for n in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        first = [_item(numbers[0], "setting", set={"indent_cm": 1.5})] if numbers[0] == 1 else []
        return {"title": "МВ до оформлення", "language": "uk",
                "items": first + [_item(n, "student") for n in numbers[len(first):]]}

    monkeypatch.setattr(mi, "engine", engine)
    monkeypatch.setattr(mi, "_ask", fake)
    monkeypatch.setattr(mi, "dispatch", lambda import_id: mi.run(import_id))
    return calls


def _upload(client, headers, content, name="mv.docx"):
    return client.post("/profiles/imports", headers=headers, files={"file": (name, content, "application/octet-stream")})


def test_upload_read_and_save(client, auth_headers, inline_jobs):
    file = _docx(RULES * 20)
    created = _upload(client, auth_headers, file)
    assert created.status_code == 201
    job = client.get(f"/profiles/imports/{created.json()['id']}", headers=auth_headers).json()
    assert job["status"] == "done" and job["title"] == "МВ до оформлення"
    assert job["profile"]["layout"]["indent_cm"] == 1.5 and len(job["profile"]["source"]["instructions"]) == 60
    assert len(inline_jobs) == 1                                   # one part, every sentence answered
    assert client.get("/profiles/imports/latest", headers=auth_headers).json()["id"] == job["id"]

    saved = client.post("/profiles", headers=auth_headers,
                        json={"name": "Моя методичка", "data": job["profile"], "import_id": job["id"]})
    assert saved.status_code == 201
    assert client.get("/profiles/imports/latest", headers=auth_headers).json() is None

    # the same document again, by someone else: no model at all
    other = client.post("/auth/register", json={"email": "o@example.com", "password": "password123"}).json()
    again = _upload(client, {"Authorization": f"Bearer {other['access_token']}"}, file).json()
    assert again["status"] == "done" and again["profile"] == job["profile"] and len(inline_jobs) == 1


def test_what_is_set_aside_is_not_read_but_listed(client, auth_headers, inline_jobs):
    created = _upload(client, auth_headers, _docx(KEPT + NOT_RULES + RULES))
    job = client.get(f"/profiles/imports/{created.json()['id']}", headers=auth_headers).json()
    assert job["status"] == "done"
    asked = "\n".join(inline_jobs)
    assert "УДК" not in asked and "навч. посіб" not in asked and RULES[0] in asked and KEPT[0] in asked
    sentences = segments(extract_text(_docx(KEPT + NOT_RULES + RULES), "mv.docx")[0])
    skipped = client.get(f"/profiles/imports/{job['id']}/skipped", headers=auth_headers).json()
    aside = [s["text"] for s in skipped if s["aside"]]
    assert aside == [s for k, s in enumerate(sentences, 1) if k in set_aside(sentences)] and len(aside) >= 5
    assert job["profile"]["source"]["sentences"] == len(sentences)


def test_upload_errors(client, auth_headers, inline_jobs, monkeypatch):
    assert _upload(client, auth_headers, b"plain text", "a.txt").status_code == 422

    def broken(prompt, import_id=None):
        raise mi.ImportFailed("Модель не змогла прочитати частину методички — спробуйте ще раз")

    monkeypatch.setattr(mi, "_ask", broken)
    job = _upload(client, auth_headers, _docx(RULES * 20)).json()
    job = client.get(f"/profiles/imports/{job['id']}", headers=auth_headers).json()
    assert job["status"] == "error" and "спробуйте ще раз" in job["error"]
    monkeypatch.setattr(mi, "_ask", lambda prompt, import_id=None: {"items": [
        _item(int(n), "info") for n in re.findall(r"^\[(\d+)\]", prompt, re.M)]})
    retried = client.post(f"/profiles/imports/{job['id']}/retry", headers=auth_headers).json()
    assert retried["status"] == "done"
    assert client.delete(f"/profiles/imports/{job['id']}", headers=auth_headers).status_code == 204
    assert client.get("/profiles/imports/latest", headers=auth_headers).json() is None
    # someone else's import
    other = client.post("/auth/register", json={"email": "p@example.com", "password": "password123"}).json()
    assert client.get(f"/profiles/imports/{job['id']}",
                      headers={"Authorization": f"Bearer {other['access_token']}"}).status_code == 404


def test_a_lost_job_goes_on_from_its_last_part(engine, inline_jobs, monkeypatch):
    text = "\n".join(RULES * 400)                       # several parts
    total = len(group(segments(text)))           # no sentence of the rules is set aside
    # sentence 3 has no setting in it: nothing but the saved answer decides its status
    first = {"language": "uk", "last_section": "", "missing": [], "items": [_item(3, "info", text="Перша частина.")]}
    with Session(engine) as session:
        job = MethodologyImport(user_id=1, text_hash="x", text=text, status=mi.RUNNING, parts_total=total,
                                parts_done=1, partial={"v": mi.PROMPT_VERSION, "parts": [first]},
                                updated_at=datetime.now(timezone.utc) - timedelta(hours=1))
        session.add(job)
        session.commit()
        session.refresh(job)
        assert mi.resume_if_stale(job)
    with Session(engine) as session:
        done = session.get(MethodologyImport, job.id)
        assert done.status == "done" and done.parts_done == total
        first_instruction = done.profile["source"]["instructions"][0]
        # from the saved part (info); read again, the model would have made it "student"
        assert first_instruction["status"] == "info" and first_instruction["text"] == RULES[2]
    assert len(inline_jobs) == total - 1               # the first part was not read again
    # parts read by another version of the reading are not reused: their numbers may differ
    assert mi.saved_parts({"parts": [first]}) == [] and mi.saved_parts(None) == []


def test_the_daily_limit_is_waited_out_and_shown(monkeypatch, engine):
    import httpx
    from openai import RateLimitError

    def limit(message, retry_after):
        response = httpx.Response(429, headers={"retry-after": retry_after},
                                  request=httpx.Request("POST", "https://api.groq.com"))
        return RateLimitError(message, response=response, body=None)

    with Session(engine) as session:
        job = MethodologyImport(user_id=1, text_hash="d", text="x", status=mi.RUNNING)
        session.add(job)
        session.commit()
        session.refresh(job)
    answers = [limit("Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 1m30s.", "90"),
               type("R", (), {"choices": [type("C", (), {"finish_reason": "stop", "message": type("M", (), {"content": '{"items": []}'})()})()]})()]
    stages, slept = [], []

    def complete(**kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(mi, "engine", engine)
    monkeypatch.setattr(mi.ai_service, "_complete", complete)
    monkeypatch.setattr(mi.time, "sleep", lambda s: slept.append(s))
    real_touch = mi._touch
    monkeypatch.setattr(mi, "_touch", lambda i, **f: (stages.append(f.get("stage")), real_touch(i, **f)))
    clock = iter(range(1000, 10**6, 60))
    monkeypatch.setattr(mi.time, "time", lambda: next(clock))
    assert mi._ask("prompt", job.id) == {"items": []}
    assert stages and all(s == f"{mi.DAY}{1000 + 95}" for s in stages) and sum(slept) <= 95
    # a wait longer than allowed ends the job with a message the user understands
    with pytest.raises(mi.ImportFailed, match="спробуйте завтра"):
        answers[:] = [limit("tokens per day (TPD)", str(24 * 3600))]
        mi._ask("prompt", job.id)
    assert mi._seconds(None, "Please try again in 16m45.69s.") == pytest.approx(1005.69)


def test_manual_is_asked_about_again(monkeypatch):
    sentences = ["Після номера розділу крапку не ставлять.", "Текст друкують чорнилом.", "Колонки нумерують."]
    prompts = []

    def fake(prompt, import_id=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"items": [_item(1, "manual", note="без крапки"), _item(2, "manual", note="чорнило"),
                              _item(3, "student")]}
        return {"items": [_item(1, "auto", auto="headings_plain"), _item(2, "manual", note="чорнило")]}

    monkeypatch.setattr(mi, "_ask", fake)
    result = mi.read_part(sentences, [1, 2, 3], 1, 1)
    assert len(prompts) == 2 and "[1] " in prompts[1] and "[2] " in prompts[1] and "[3] " not in prompts[1]
    assert sorted((i["s"], i["type"]) for i in result["items"]) == [([1], "auto"), ([2], "manual"), ([3], "student")]


def test_settings_the_model_missed_are_applied():
    sentences = ["Відстань між заголовками й попереднім та наступним текстом – два рядки.",
                 "Номер супроводжують словом «Таблиця» та розташовують над таблицею з абзацного відступу.",
                 "Перший рядок пояснення починають без абзацного відступу словом «де».",
                 "Поля: ліве — 30 мм.", "Текст друкують чорнилом.", "Таблиці підписують словом «Таблиця» посередині."]
    data, _ = mi.assemble(sentences, [{"language": "uk", "items": [
        _item(1, "manual", note="два рядки"), _item(2, "auto", auto="table_caption"), _item(3, "student"),
        _item(4, "setting", set={"margin_left_mm": 30}), _item(5, "manual", note="чорнило"),
        _item(6, "setting", set={"table_caption_align": "center"})]}])
    ins = data["source"]["instructions"]
    assert [i["status"] for i in ins] == ["applied", "applied", "applied", "applied", "manual", "manual"]
    assert data["kinds"]["course"]["h1_space_after"] == 2 and data["kinds"]["lab"]["sub_space_before"] == 2
    assert data["layout"]["formula_where_indent"] is False
    # sentences 2 and 6 contradict each other: the first stands, the second says so
    assert data["layout"]["table_caption_align"] == "indent" and "Над таблицею" in ins[1]["how"]
    assert "суперечить вказівці 2" in ins[5]["how"]
    assert ins[0]["how"].startswith("Профіль:")


def test_check_and_added_names():
    data, _ = mi.assemble(["Багатозначні числа розділяють на групи по три цифри.", "Таблицю переносять з написом.",
                           "Прості дроби пишуть через косу риску.", "Між числом і позначенням одиниці залишають пробіл."],
                          [{"language": "uk", "items": [
        _item(1, "check", check="checker"), _item(2, "auto", auto="table_continuation"),
        _item(3, "checker", checker="checker"),     # the checker does not look at fractions: the student's
        _item(4, "student")]}])                     # ...and it does look at units
    assert [i["status"] for i in data["source"]["instructions"]] == ["check", "applied", "student", "check"]
    assert "AUTO:" in mi._SYSTEM and "table_continuation" in mi._SYSTEM.split("CHECK:")[0].split("AUTO:")[1]
    assert "PLANNED" not in mi._SYSTEM.split("JSON only")[1]


def test_unknown_names_are_asked_about_again(monkeypatch):
    sentences = ["Щільність тексту має бути однаковою.", "Багатозначні числа розділяють на групи по три цифри."]
    prompts = []

    def fake(prompt, import_id=None):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"items": [_item(1, "checker", text="щільність"), _item(2, "checker", checker="checker")]}
        return {"items": [_item(1, "auto", auto="black_text")]}

    monkeypatch.setattr(mi, "_ask", fake)
    result = mi.read_part(sentences, [1, 2], 1, 1)
    assert len(prompts) == 2 and "[1] " in prompts[1] and "[2] " not in prompts[1]
    assert sorted((i["s"], i["type"]) for i in result["items"]) == [([1], "auto"), ([2], "checker")]


def test_rules_of_words_and_spacing_in_tables():
    sentences = ["Шрифт 14, інтервал 1,5.", "У таблицях дозволяється шрифт 12 пт, міжрядковий інтервал – 1,0.",
                 "Після номера розділу крапку не ставлять.", "Заголовок таблиці повинен бути стислим."]
    data, _ = mi.assemble(sentences, [{"language": "uk", "items": [
        _item(1, "setting", set={"font_pt": 14, "line_spacing": 1.5}),
        _item(2, "setting", set={"table_pt": 12, "line_spacing": 1.0}),
        _item(3, "manual", note="без крапки"), _item(4, "student")]}])
    ins = data["source"]["instructions"]
    assert [i["status"] for i in ins] == ["applied", "applied", "applied", "student"]
    assert data["layout"]["line_spacing"] == 1.5 and data["layout"]["table_pt"] == 12
    assert "інтервал 1,0" in ins[1]["how"] and "без крапки після номера" in ins[2]["how"]


def test_title_page_is_set_aside_and_unanswered_non_rules_are_no_instructions():
    sentences = ["МІНІСТЕРСТВО ОСВІТИ І НАУКИ УКРАЇНИ", "МЕТОДИЧНІ ВКАЗІВКИ", "Харків 2022", "ЗМІСТ",
                 "1 Загальні вимоги", "Шрифт слід брати 14.", "Кафедра економіки", "Заголовки розділяють крапкою."]
    assert set(set_aside(sentences)) >= {1, 2, 3}
    assert 6 not in set_aside(sentences)
    parts = [{"language": "uk", "items": [_item(6, "setting", set={"font_pt": 14})], "missing": [7, 8]}]
    data, _ = mi.assemble(sentences, parts)
    ins = data["source"]["instructions"]
    assert [(i["text"], i["status"]) for i in ins] == [
        ("Шрифт слід брати 14.", "applied"), ("Заголовки розділяють крапкою.", "manual")]
    assert "Кафедра економіки" in [s["text"] for s in mi.skipped_sentences(sentences, parts)]


def test_exact_rules_overrule_the_model_and_cover_what_it_called_info():
    """A real reading (2026-12-11): the model called the «два рядки» rule background and read
    «як у тексті» as no blank line after a heading; a font size of "?" came for a print rule."""
    sentences = ["Відстань між заголовками й попереднім та наступним текстом – два рядки.",
                 "Відстань між основами рядків заголовка, а також між двома заголовками приймають такою, як у тексті.",
                 "Шрифт друку має бути чітким, стрічка – чорного кольору, середньої жирності.",
                 "2 НУМЕРАЦІЯ СТОРІНОК",
                 "Вище та нижче таблиці потрібно залишити по одному вільному (пустому) рядку.",
                 "Вище та нижче кожної формули потрібно залишити по одному вільному (пустому) рядку.",
                 "Нумерують лише ті формули, на які є посилання в тексті."]
    parts = [{"language": "uk", "items": [
        _item(1, "info"),
        _item(2, "setting", set={"h1_space_after": "0"}),
        _item(3, "setting", set={"font_pt": "?"}),
        _item(4, "setting", set={"page_number": "?"}),
        _item(5, "manual", note="залишити по одному вільному рядку"),
        _item(6, "manual", note="залишити по одному вільному рядку"),
        _item(7, "manual", note="ті формули, на які є посилання"),
    ]}]
    data, _ = mi.assemble(sentences, parts)
    for kind in ("lab", "course"):
        assert data["kinds"][kind]["h1_space_after"] == 2 and data["kinds"][kind]["sub_space_before"] == 2
    ins = data["source"]["instructions"]
    assert [i["text"] for i in ins] == [s for k, s in enumerate(sentences) if k != 3]   # the heading is no rule
    assert [i["status"] for i in ins] == ["applied", "applied", "applied", "applied", "applied", "check"]
    assert "без порожніх рядків між заголовками поспіль" in ins[1]["how"] and "— 0" not in ins[1]["how"]
    assert "незрозуміле" not in ins[2]["how"] and ins[2]["how"].startswith("Текст чорний")
    assert ins[3]["how"] == ins[4]["how"] == "Профіль: порожній рядок довкола рисунків, формул, таблиць — так."
    assert {s["n"]: s["heading"] for s in mi.skipped_sentences(sentences, parts)} == {4: True}


def test_a_setting_is_not_named_twice():
    sentences = ["Всі структурні частини мають починатися з нової сторінки."]
    data, _ = mi.assemble(sentences, [{"language": "uk", "items": [_item(1, "auto", auto="new_page_sections")]}])
    how = data["source"]["instructions"][0]["how"]
    assert how.count("з нової сторінки") == 1, how


def test_capital_lines_are_headings():
    assert mi.looks_like_heading("2 НУМЕРАЦІЯ СТОРІНОК") and mi.looks_like_heading("«ВСТУП».")
    assert mi.looks_like_heading("1.2 ВИМОГИ ДО ТАБЛИЦЬ")
    assert not mi.looks_like_heading("Кегль 14.") and not mi.looks_like_heading("A4")
    assert not mi.looks_like_heading("РЕФЕРАТ, ЗМІСТ і ВСТУП друкують великими літерами.")
