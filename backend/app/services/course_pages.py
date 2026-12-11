"""Course work (курсова робота / курсовий проєкт): the task sheet (ЗАВДАННЯ) and the
calendar plan (КАЛЕНДАРНИЙ ПЛАН) that follow the title page, as data — the .docx and
PDF builders only draw it. Everything comes from report.meta:

    course_type      "project" (курсовий проєкт, default) | "work" (курсова робота)
    task_sheet       include the task sheet and the calendar plan
    doc_code         позначення документа (title page, optional)
    specialty, year_of_study, semester, student_full_dative ("Петренку Олегу Олеговичу"),
    deadline, input_data, contents, graphics, issue_date
    calendar         [{"stage": "...", "deadline": "...", "note": "...", "sub": false}]
    abbreviations    "Термін – пояснення" lines (СКОРОЧЕННЯ ТА УМОВНІ ПОЗНАКИ)

A qualification work (кваліфікаційна, дипломна робота, kind "thesis") has the same pages and more:
    degree           "bachelor" (default) | "master"
    program          освітня програма; head (завідувач кафедри), norm_control (нормоконтроль)
    abstract, keywords   РЕФЕРАТ: its text and the key words; the counts line is made here
    abstract_en, keywords_en   the same in English (ABSTRACT after the РЕФЕРАТ), when the methodology wants it
The task sheet of a thesis counts as one page (it is one sheet, printed on both sides)."""

import re
import unicodedata

from app.services import locale as doc_locale

SUB_LETTERS = "абвгдежиклмнпрстуфхцшщюя"


def report_meta(report) -> dict:
    meta = getattr(report, "meta", None)
    return meta if isinstance(meta, dict) else {}


def report_meta_value(report, key) -> str:
    value = report_meta(report).get(key)
    return str(value).strip() if value not in (None, False) else ""


def is_course(report) -> bool:
    """A course work, or a thesis: both have the task sheet and the calendar plan."""
    return (getattr(report, "kind", "") or "") in ("course", "thesis")


def is_thesis(report) -> bool:
    return (getattr(report, "kind", "") or "") == "thesis"


def task_sheet_as_one_page(report) -> bool:
    """«Аркуш завдання до кваліфікаційних робіт в загальній нумерації сторінок враховується як одна
    сторінка»: the task and the calendar plan on its back are numbered as one page."""
    return is_thesis(report) and wants_task_sheet(report)


def wants_toc(report) -> bool:
    """ЗМІСТ is there unless the student took it away (meta.no_toc: labs often go without)."""
    return not report_meta(report).get("no_toc")


def numbers_start(report) -> str:
    """Where page numbers begin when the front pages carry none (KindRules.numbers_from_body): "body" (after
    ЗМІСТ), "contents" (ЗМІСТ is numbered) or "abstract" (РЕФЕРАТ and ЗМІСТ are). "body" otherwise."""
    loc = doc_locale.of_report(report)
    kind = getattr(report, "kind", "lab") or "lab"
    rules = loc.kind_rules(kind if kind in ("lab", "essay", "course", "thesis") else "lab")
    if not rules.numbers_from_body:
        return "body"
    start = rules.numbers_start
    if start == "abstract" and not is_thesis(report):
        start = "contents"
    if start == "contents" and not wants_toc(report):
        start = "body"
    return start


def wants_task_sheet(report) -> bool:
    """The task sheet and calendar plan follow the Ukrainian course-project methodology:
    Ukrainian ДСТУ works only."""
    return (is_course(report) and bool(report_meta(report).get("task_sheet"))
            and doc_locale.of_report(report).is_ukrainian_dstu)


# Title of a course work by language; "work" — курсова робота, "project" — курсовий проєкт
_COURSE_TITLES = {
    "en": {"work": ("COURSE PAPER", "(title of the paper)"), "project": ("COURSE PROJECT", "(title of the project)")},
    "it": {"work": ("ELABORATO DEL CORSO", "(titolo dell’elaborato)"),
           "project": ("PROGETTO DEL CORSO", "(titolo del progetto)")},
    "sk": {"work": ("SEMESTRÁLNA PRÁCA", "(názov práce)"), "project": ("SEMESTRÁLNY PROJEKT", "(názov projektu)")},
}


_THESIS_TITLES = {
    "en": {"bachelor": "BACHELOR’S THESIS", "master": "MASTER’S THESIS"},
    "it": {"bachelor": "TESI DI LAUREA", "master": "TESI DI LAUREA MAGISTRALE"},
    "sk": {"bachelor": "BAKALÁRSKA PRÁCA", "master": "DIPLOMOVÁ PRÁCA"},
}
_THESIS_HINT = {"it": "(titolo della tesi)", "sk": "(názov práce)"}
_DEGREE_UK = {"bachelor": "перший (бакалаврський)", "master": "другий (магістерський)"}
_DEGREE_EN = {"bachelor": "Bachelor", "master": "Master"}


def degree(report) -> str:
    return "master" if report_meta(report).get("degree") == "master" else "bachelor"


def degree_line(report) -> str:
    """«рівень вищої освіти: перший (бакалаврський)» on the title page of a thesis."""
    language = doc_locale.of_report(report).language
    if language == "uk":
        return f"рівень вищої освіти: {_DEGREE_UK[degree(report)]}"
    if language == "it":
        return "Laurea magistrale" if degree(report) == "master" else "Laurea triennale"
    if language == "sk":
        return "Študijný stupeň: druhý (inžiniersky, magisterský)" if degree(report) == "master" \
            else "Študijný stupeň: prvý (bakalársky)"
    return f"Degree: {_DEGREE_EN[degree(report)]}"


def course_words(report) -> dict:
    language = doc_locale.of_report(report).language
    if is_thesis(report):
        if language in _THESIS_TITLES:
            title = _THESIS_TITLES[language][degree(report)]
            hint = _THESIS_HINT.get(language, "(title of the thesis)")
            return {"title": title, "task_title": title, "genitive": "", "noun": "", "finished": "",
                    "topic_hint": hint}
        return {"title": "КВАЛІФІКАЦІЙНА РОБОТА", "task_title": "НА КВАЛІФІКАЦІЙНУ РОБОТУ",
                "genitive": "кваліфікаційної роботи", "noun": "роботи", "finished": "закінченої роботи",
                "topic_hint": "(тема роботи)"}
    course_type = "work" if report_meta(report).get("course_type") == "work" else "project"
    if language in _COURSE_TITLES:
        title, hint = _COURSE_TITLES[language][course_type]
        return {"title": title, "task_title": title, "genitive": "", "noun": "", "finished": "", "topic_hint": hint}
    if course_type == "work":
        return {"title": "КУРСОВА РОБОТА", "task_title": "НА КУРСОВУ РОБОТУ", "genitive": "курсової роботи",
                "noun": "роботи", "finished": "закінченої роботи", "topic_hint": "(тема роботи)"}
    return {"title": "КУРСОВИЙ ПРОЄКТ", "task_title": "НА КУРСОВИЙ ПРОЄКТ", "genitive": "курсового проєкту",
            "noun": "проєкту", "finished": "закінченого проєкту", "topic_hint": "(тема проєкту)"}


def supervisors(report) -> list[str]:
    """Керівники: one per line of the teacher field, "посада Прізвище І. Б."; a single
    supervisor without a position line gets teacher_position in front."""
    lines = [l.strip() for l in (getattr(report, "teacher", "") or "").replace("\r\n", "\n").split("\n") if l.strip()]
    position = (getattr(report, "teacher_position", "") or "").strip()
    if len(lines) == 1 and position and not lines[0].startswith(position):
        lines = [f"{position} {lines[0]}"]
    return lines


def task_heading_lines(report) -> dict:
    m = report_meta(report)
    female = getattr(report, "student_gender", "m") == "f"
    student_name = (getattr(report, "student_name", "") or "").split("\n")[0].strip()
    return {
        "institution": (getattr(report, "institution", "") or "").upper(),
        "fields": [
            ("Факультет:", (getattr(report, "faculty", "") or "").strip()),
            ("Кафедра:", (getattr(report, "department", "") or "").strip()),
            ("Спеціальність:", str(m.get("specialty") or "").strip()),
        ],
        "course_line": [
            ("Курс ", False), (f"  {str(m.get('year_of_study') or '').strip()}  ", True),
            ("   група ", False), (f"  {(getattr(report, 'group', '') or '').strip()}  ", True),
            ("   семестр ", False), (f"  {str(m.get('semester') or '').strip()}  ", True),
        ],
        "student_label": "Студентці" if female else "Студентові",
        "student_full": str(m.get("student_full_dative") or "").strip() or student_name,
    }


def task_fields(report) -> list[tuple[str, str]]:
    m = report_meta(report)
    w = course_words(report)
    get = lambda k: str(m.get(k) or "").strip()
    return [
        (f"Тема {w['noun']}:", (getattr(report, "title", "") or "").strip()),
        (f"Термін здачі студентом {w['finished']}:", get("deadline")),
        (f"Вхідні дані до {w['noun']}:", get("input_data")),
        ("Зміст розрахунково-пояснювальної записки (перелік питань, які підлягають розробці):", get("contents")),
        ("Перелік графічного матеріалу (з точним визначенням обов’язкових креслень):", get("graphics")),
        ("Дата видачі завдання:", get("issue_date")),
    ]


def calendar_rows(report) -> list[dict]:
    """Stages numbered 1, 2, ...; sub-stages under a stage get "а)", "б)" and no number."""
    rows, n, sub = [], 0, 0
    for item in report_meta(report).get("calendar") or []:
        if not isinstance(item, dict) or not str(item.get("stage") or "").strip():
            continue
        stage = str(item["stage"]).strip()
        if item.get("sub"):
            letter = SUB_LETTERS[sub % len(SUB_LETTERS)]
            sub += 1
            if not stage[:2].rstrip().endswith(")"):
                stage = f"{letter}) {stage}"
            no = ""
        else:
            n += 1
            sub = 0
            no = str(n)
        rows.append({"no": no, "stage": stage, "sub": bool(item.get("sub")),
                     "deadline": str(item.get("deadline") or "").strip(), "note": str(item.get("note") or "").strip()})
    return rows


DEFAULT_CALENDAR = [
    {"stage": "Отримання завдання, вибір і узгодження теми", "sub": False},
    {"stage": "Аналіз предметної області та джерел", "sub": False},
    {"stage": "Основна частина: розробка, розрахунки, дослідження", "sub": False},
    {"stage": "Оформлення пояснювальної записки", "sub": False},
    {"stage": "Захист курсового проєкту", "sub": False},
]


# ── РЕФЕРАТ of a thesis ──────────────────────────────────────────────────────

def _plural_uk(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def _plural_sk(n: int, one: str, few: str, many: str) -> str:
    """1 tabuľka, 2–4 tabuľky, 5 tabuliek (and 0)."""
    return one if n == 1 else few if 2 <= n <= 4 else many


def abstract_counts_line(report, counts: dict, language: str = "") -> str:
    """«Кваліфікаційна робота: 75 с., 8 табл., 15 рис., 45 джерел, 1 додаток.» (ДСТУ 3008:2015: the
    volume, figures, tables, sources, appendices). counts: pages, tables, figures, sources, appendices;
    a count of none is left out, the pages never."""
    language = language or doc_locale.of_report(report).language
    pages, tables, figures = counts.get("pages", 0), counts.get("tables", 0), counts.get("figures", 0)
    sources, appendices = counts.get("sources", 0), counts.get("appendices", 0)
    if language == "uk":
        head, parts = "Кваліфікаційна робота", [f"{pages} с."]
        parts += [f"{tables} табл."] if tables else []
        parts += [f"{figures} рис."] if figures else []
        parts += [f"{sources} {_plural_uk(sources, 'джерело', 'джерела', 'джерел')}"] if sources else []
        parts += [f"{appendices} {_plural_uk(appendices, 'додаток', 'додатки', 'додатків')}"] if appendices else []
    elif language == "it":
        head, parts = "Tesi", [f"{pages} pp."]
        parts += [f"{tables} {'tabella' if tables == 1 else 'tabelle'}"] if tables else []
        parts += [f"{figures} {'figura' if figures == 1 else 'figure'}"] if figures else []
        parts += [f"{sources} {'fonte' if sources == 1 else 'fonti'}"] if sources else []
        parts += [f"{appendices} {'appendice' if appendices == 1 else 'appendici'}"] if appendices else []
    elif language == "sk":
        head, parts = "Záverečná práca", [f"{pages} s."]
        parts += [f"{tables} {_plural_sk(tables, 'tabuľka', 'tabuľky', 'tabuliek')}"] if tables else []
        parts += [f"{figures} {_plural_sk(figures, 'obrázok', 'obrázky', 'obrázkov')}"] if figures else []
        parts += [f"{sources} {_plural_sk(sources, 'zdroj', 'zdroje', 'zdrojov')}"] if sources else []
        parts += [f"{appendices} {_plural_sk(appendices, 'príloha', 'prílohy', 'príloh')}"] if appendices else []
    else:
        head, parts = "Thesis", [f"{pages} p."]
        parts += [f"{tables} table{'s' if tables != 1 else ''}"] if tables else []
        parts += [f"{figures} figure{'s' if figures != 1 else ''}"] if figures else []
        parts += [f"{sources} reference{'s' if sources != 1 else ''}"] if sources else []
        parts += [f"{appendices} appendi{'ces' if appendices != 1 else 'x'}"] if appendices else []
    line = f"{head}: {', '.join(parts)}"
    return line if line.endswith(".") else line + "."      # «… 12 с.», not «12 с..»


_UK_ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"


def _alphabetical(word: str, language: str) -> tuple:
    """A key word's place in the alphabet of its language: Ukrainian letters in their own order (і, ї, є, ґ
    are not where Unicode puts them), before Latin ones; accents do not count; case, apostrophes and hyphens
    neither."""
    key = []
    for ch in word.casefold():
        if language == "uk" and ch in _UK_ALPHABET:
            key.append((0, _UK_ALPHABET.index(ch), 0))
        elif ch.isalnum():
            base = unicodedata.normalize("NFD", ch)[0]
            key.append((1 if base.isascii() else 2, ord(base), ord(ch)))
    return tuple(key)


def abstract_keywords(report, english: bool = False) -> str:
    """The key words in capitals, as ДСТУ 3008:2015 wants them; in alphabetical order when the methodology
    says so (LayoutSpec.keywords_sorted), then separated by commas."""
    words = " ".join(str(report_meta(report).get("keywords_en" if english else "keywords") or "").split())
    loc = doc_locale.of_report(report)
    if words and loc.layout.keywords_sorted:
        items = [w.strip().rstrip(".").strip() for w in re.split(r"[,;]", words)]
        language = "en" if english else loc.language
        words = ", ".join(sorted((w for w in items if w), key=lambda w: _alphabetical(w, language)))
    return words.upper()


def abstract_paragraphs(report, english: bool = False) -> list[str]:
    text = str(report_meta(report).get("abstract_en" if english else "abstract") or "")
    return [line.strip() for line in text.replace("\r\n", "\n").split("\n") if line.strip()]


def english_abstract(report) -> bool:
    """An ABSTRACT in English after the thesis's own РЕФЕРАТ: when the methodology wants it
    (KindRules.abstract_english) or the student wrote one; never for a thesis in English."""
    if not is_thesis(report):
        return False
    loc = doc_locale.of_report(report)
    if loc.language == "en":
        return False
    meta = report_meta(report)
    written = any(str(meta.get(k) or "").strip() for k in ("abstract_en", "keywords_en"))
    return loc.kind_rules("thesis").abstract_english or written
