"""An uploaded methodology (методичка) → a format profile with every one of its instructions.

Nothing is selected by keywords: the whole text is cut into numbered sentences
(methodology_text.segments) and the model classifies every one of them, part by part — a
heading, not an instruction (title page, contents, an example, a sample reference), or an
instruction together with how MLGR follows it, chosen ONLY from fixed lists (SETTINGS, AUTO,
PLANNED below). The text of an instruction is the methodology's own sentence, not a retelling.
The code checks that every sentence got an answer and asks again about the ones that did not;
a sentence still without one is listed for the student to check. The code builds the profile and
checks every value against its schema: an answer outside the lists, a value that does not fit or
contradicts an earlier one becomes "manual" — MLGR does not pretend.

The job keeps its state in the database (models.report.MethodologyImport) and every finished
part with it, so a restart of the server resumes the reading; the same text is never read twice."""
import copy
import hashlib
import json
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock

import structlog
from openai import APIError, RateLimitError
from pydantic import ValidationError
from sqlmodel import Session

from app.database import engine
from app.models.report import MethodologyImport
from app.services import ai_service
from app.services.methodology_text import RULE_WORDS, group, segments, set_aside
from app.services.profiles import ADDED_HOW, CHECKER_HOW, KINDS, PRESETS, ProfileData

logger = structlog.get_logger().bind(service="methodology")

PROMPT_VERSION = "10"
QUEUED, RUNNING, DONE, ERROR = "queued", "running", "done", "error"
READING, CHECKING, WAITING = "reading", "checking", "waiting"
STALE = timedelta(minutes=12)            # a part never takes that long: the job's process is gone
MAX_RATE_WAITS = int(os.getenv("METHODOLOGY_RATE_WAITS", "30"))
MAX_DAY_WAIT = timedelta(hours=float(os.getenv("METHODOLOGY_MAX_DAY_WAIT_HOURS", "6")))
DAY = "day:"     # stage "day:<unix time>": the model's daily limit is used up, reading goes on at that time
_executor = ThreadPoolExecutor(max_workers=max(1, int(os.getenv("METHODOLOGY_CONCURRENCY", "1"))))
_active: set[int] = set()        # running in this process
_submitted: set[int] = set()     # waiting for the executor or running
_active_lock = Lock()

# ── what MLGR can do, the only answers the model may give ──────────────────
# The model reads the short English descriptions (they go with every request, and Cyrillic costs
# more tokens); the student sees the Ukrainian ones.

# name -> (where in ProfileData, for the model, for the student, value type)
SETTINGS = {
    "font_pt": ("layout.font_pt", "text size pt", "кегль тексту", "int"),
    "line_spacing": ("layout.line_spacing", "line spacing", "міжрядковий інтервал", "float"),
    "margin_top_mm": ("layout.margins_mm.0", "top margin mm", "верхнє поле, мм", "float"),
    "margin_right_mm": ("layout.margins_mm.1", "right margin mm", "праве поле, мм", "float"),
    "margin_bottom_mm": ("layout.margins_mm.2", "bottom margin mm", "нижнє поле, мм", "float"),
    "margin_left_mm": ("layout.margins_mm.3", "left margin mm", "ліве поле, мм", "float"),
    "indent_cm": ("layout.indent_cm", "first-line indent cm", "абзацний відступ, см", "float"),
    "justify": ("layout.justify", "justified text", "вирівнювання за шириною", "bool"),
    "h1_upper": ("layout.h1_upper", "section headings in capitals", "заголовки розділів великими літерами", "bool"),
    "h1_align": ("layout.h1_align", "section headings center|left", "заголовки розділів", "str"),
    "sub_indent": ("layout.sub_indent", "subsection headings at the indent", "заголовки підрозділів з абзацного відступу", "bool"),
    "h3_italic": ("layout.h3_italic", "level-3 headings italic", "заголовки третього рівня курсивом", "bool"),
    "caption_sep": ("layout.caption_sep", "caption separator \" – \"|\": \"|\". \"", "розділювач у підписі", "str"),
    "table_caption_align": ("layout.table_caption_align", "table caption left|center|indent", "підпис таблиці", "str"),
    "page_number": ("layout.page_number", "page number top-right|bottom-center", "номер сторінки", "str"),
    "code_pt": ("layout.code_pt", "code size pt", "кегль коду", "int"),
    "table_pt": ("layout.table_pt", "table text size pt", "кегль у таблицях", "int"),
    "reference_format": ("layout.reference_format", "entries of the reference list \"{n}. {text}\"|\"[{n}] {text}\" (not citations in the text)", "нумерація джерел", "str"),
    "toc_upper": ("layout.toc_upper", "contents repeat heading capitals", "зміст великими літерами", "bool"),
    "formula_where_indent": ("layout.formula_where_indent", "\"where\" line under a formula at the indent", "рядок «де …» з абзацного відступу", "bool"),
    "hyphenation": ("layout.hyphenation", "hyphenation allowed", "переноси слів", "bool"),
    "appendix_upper": ("layout.appendix_upper", "word ДОДАТОК in capitals (false: «Додаток А»)", "слово «Додаток» великими літерами", "bool"),
    "keywords_sorted": ("layout.keywords_sorted", "abstract key words in alphabetical order", "ключові слова за абеткою", "bool"),
    "local_numbering": ("kind.local_numbering", "figures/tables numbered within section", "нумерація в межах розділу", "bool"),
    "new_page_sections": ("kind.new_page_sections", "sections start on a new page", "розділи з нової сторінки", "bool"),
    "h1_space_after": ("kind.h1_space_after", "blank lines after section heading 0-4", "порожніх рядків після заголовка розділу", "int"),
    "sub_space_before": ("kind.sub_space_before", "blank lines before subsection heading 0-4", "порожніх рядків перед підрозділом", "int"),
    "sub_space_after": ("kind.sub_space_after", "blank lines after subsection heading 0-4", "порожніх рядків після заголовка підрозділу", "int"),
    "tight_headings": ("kind.tight_headings", "no blank lines between two headings", "без порожніх рядків між заголовками поспіль", "bool"),
    "spaced_blocks": ("kind.spaced_blocks", "blank line around figures/formulas/tables", "порожній рядок довкола рисунків, формул, таблиць", "bool"),
    "numbers_from_body": ("kind.numbers_from_body", "title, task, contents counted, no page number", "титулка й зміст без номерів сторінок", "bool"),
    "always_references": ("kind.always_references", "reference list required", "перелік джерел обов’язковий", "bool"),
    "numbers_start": ("kind.numbers_start", "with numbers_from_body, first page with a number body|contents|abstract", "перша сторінка з номером", "str"),
    "abstract_english": ("kind.abstract_english", "abstract also in English", "реферат і англійською", "bool"),
    "references_title": ("kind.references_title", "reference heading references|references_course (Перелік джерел посилання)", "заголовок переліку джерел", "str"),
    "page_number_pt": ("kind.page_number_pt", "page number size pt", "кегль номера сторінки", "int"),
}

# what MLGR always does: name -> (for the model, for the student)
AUTO = {
    "a4": ("A4", "Документ має сторінки A4."),
    "font_family": ("Times New Roman", "Увесь текст — Times New Roman."),
    "black_text": ("black normal text, bold headings", "Текст чорний, звичайної жирності; заголовки напівжирні."),
    "headings_plain": ("headings not underlined, no dot after number", "Заголовки не підкреслюються, без крапки після номера."),
    "section_numbering": ("sections 1, 2, 3", "Розділи нумеруються арабськими цифрами, без крапки після номера."),
    "sub_numbering": ("subsections/items 1.1, 1.1.1", "Підрозділи й пункти нумеруються в межах розділу: 1.1, 1.1.1."),
    "structural_unnumbered": ("introduction, conclusions, references, contents, abbreviations unnumbered", "Вступ, висновки, перелік джерел, зміст і скорочення — без номерів."),
    "introduction_element": ("introduction before sections", "Вступ — окремий елемент перед розділами."),
    "conclusions_element": ("conclusions after sections", "Висновки — окремий елемент після розділів."),
    "abbreviations_element": ("optional abbreviations list before introduction", "Перелік скорочень — окремий елемент перед вступом (поле «Скорочення»)."),
    "toc": ("automatic contents with pages", "Зміст складається сам, з номерами сторінок."),
    "title_page": ("title page first, by template", "Титульна сторінка — перша, за шаблоном закладу."),
    "pages_continuous": ("continuous Arabic page numbers, title counted", "Сторінки нумеруються наскрізно арабськими цифрами, титульна теж рахується."),
    "keep_heading": ("heading kept with 2+ lines of text", "Заголовок не лишається внизу сторінки: переходить разом щонайменше з двома рядками тексту."),
    "no_hyphenation": ("no hyphenation", "Word і PDF не переносять слів."),
    "text_indent": ("section text starts at the indent", "Текст розділів і підрозділів починається з абзацного відступу."),
    "figure_caption": ("\"Figure N – Title\" centred below", "Під рисунком по центру — «Рисунок N – Назва»."),
    "figure_numbering": ("figures numbered, a single one too", "Рисунки нумеруються; єдиний рисунок — теж."),
    "figure_one_page": ("figure on one page, not split", "Рисунок вміщується на одну сторінку й не розривається."),
    "table_caption": ("\"Table N – Title\" above", "Над таблицею — «Таблиця N – Назва»."),
    "table_numbering": ("tables numbered, a single one too", "Таблиці нумеруються; єдина таблиця — теж."),
    "table_header_repeat": ("table header repeats on each page", "Шапка таблиці повторюється на кожній сторінці."),
    "table_spacing": ("single spacing in tables", "У таблицях інтервал 1,0."),
    "formula_layout": ("formula centred, (number) at right margin", "Формула посередині рядка, номер у круглих дужках біля правого поля; у формулі з кількох рядків — на рівні останнього."),
    "formula_numbering": ("formulas 1.1, in appendix A.1", "Формули нумеруються в межах розділу (1.1), у додатку — з його літерою (А.1)."),
    "formula_indices": ("uniform smaller indices/powers", "Індекси й степені у формулах однакові й менші за символ."),
    "listing_caption": ("code listings captioned, numbered", "Лістинги коду підписуються й нумеруються."),
    "references_list": ("numbered reference list after conclusions, new page", "Перелік джерел нумерується й стоїть після висновків, з нової сторінки."),
    "appendix_heading": ("\"APPENDIX A\" centred, title below", "Додаток: «ДОДАТОК А» по центру, його назва на наступному рядку."),
    "appendix_new_page": ("appendix on a new page", "Кожен додаток — з нової сторінки."),
    "appendix_letters": ("appendices lettered (Ukrainian without Ґ Є З І Ї Й О Ч Ь)", "Додатки позначаються літерами абетки (українська — без Ґ, Є, З, І, Ї, Й, О, Ч, Ь)."),
    "appendix_numbering": ("appendix parts/figures/tables/formulas A.1", "Підрозділи, рисунки, таблиці, формули додатка нумеруються з його літерою (А.1)."),
    "appendix_pages": ("appendices in page numbering", "Додатки входять до наскрізної нумерації сторінок."),
    "thesis": ("thesis: abstract with page/table/figure/source/appendix counts and key words, task sheet counted as one page, chapter conclusions",
               "Кваліфікаційна робота: РЕФЕРАТ з підрахунком сторінок, таблиць, рисунків, джерел і додатків, ключові слова великими літерами; аркуш завдання рахується як одна сторінка; «Висновки до розділу» в кінці розділів і в змісті."),
}

# what MLGR checks in the student's text (services/text_check.py): name -> (for the model, for the student)
CHECKED = {
    "checker": ("text checker: units, numbers, decimal comma, signs, references to figures/tables/sources and their order", CHECKER_HOW),
}

# what MLGR does since PROMPT_VERSION 9 (listed under AUTO for the model): name -> (for the model, for the student)
ADDED = {
    "heading_level4": ("4th heading level 1.1.1.1", ADDED_HOW["heading_level4"]),
    "figure_legend": ("explanatory data under a figure, above its caption", ADDED_HOW["figure_legend"]),
    "table_continuation": ("table split across pages: header repeated, \"Continuation of table N\" above", ADDED_HOW["table_continuation"]),
    "formula_unnumbered": ("a formula may be left without a number", ADDED_HOW["formula_unnumbered"]),
    "nested_lists": ("nested lists, each level indented further", ADDED_HOW["nested_lists"]),
    "abbreviations_columns": ("abbreviations sorted alphabetically (Ukrainian first), two columns", ADDED_HOW["abbreviations_columns"]),
    "pdf_appendix": ("a stand-alone document (PDF) as an appendix: its copy after the APPENDIX sheet, pages numbered on", ADDED_HOW["pdf_appendix"]),
    "units_nbsp": ("no-break space between a number and its unit", ADDED_HOW["units_nbsp"]),
}

# what MLGR will do: name -> (for the model, for the student)
PLANNED = {}

STATUS_FROM_TYPE = {"setting": "applied", "auto": "applied", "checker": "check", "check": "check", "planned": "planned", "student": "student",
                    "manual": "manual", "info": "info"}
UNANSWERED = "Модель не розібрала це речення — прочитайте його в методичці й виконайте, якщо це вимога."
UNREAD = "Прочитано без моделі: схоже на вимогу — перевірте й виконайте самі."




def _catalogue() -> str:
    line = lambda table, at: "; ".join(f"{name}: {entry[at]}" for name, entry in table.items())
    planned = f"\nPLANNED: {line(PLANNED, 0)}" if PLANNED else ""
    return f"SETTINGS: {line(SETTINGS, 1)}\nAUTO: {line({**AUTO, **ADDED}, 0)}\nCHECKER: {line(CHECKED, 0)}" + planned


_SYSTEM = """Classify the numbered sentences [n] of a university methodology (rules for formatting students' works) for MLGR, an app that lays works out.

Every number must be in an item. Each item has "w": the first two words of its first sentence, copied. Types:
heading: a heading of the methodology.
none: no instruction (title page, contents, page numbers, sample entries or texts, an example of a rule stated elsewhere). Consecutive none sentences: ONE item, range ["a-b"].
An instruction (requirement, recommendation, permission, prohibition; also about content, printing, signatures; also a rule shown only by an example) gets the FIRST of these that fits:
1. setting + "set": {NAME: value} from SETTINGS (mm, cm, pt, true/false), ONLY values the sentence states; + "kinds" (lab|essay|course) only if just for some kinds (lab = lab/practical/control work, course = course work/thesis).
2. auto + "auto": an AUTO NAME that does it. Most layout rules are in AUTO or SETTINGS: numbering of sections, subsections, items, figures, tables, formulas, appendices, pages; captions; contents; title page; new pages; hyphenation; blank lines; headings kept with text; appendix headings; tables over pages; abbreviation lists; documents as appendices.
3. checker + "checker": a CHECKER NAME, only when MLGR's text checker finds the places: how numbers, units, signs are written, references to figures/tables/sources.
4. student: what or how the student writes or chooses (wording, names, which figures or tables to include, capital letters in what they write).
5. manual + "note": ONLY a layout rule no SETTINGS or AUTO name does, which the student must do in Word by hand; note = what to do, at most 10 words.
6. info: background, or a permission that changes nothing.
Several rules in a sentence: one item per rule, same "s", each with a short "text" naming its rule. Otherwise no "text": never copy a sentence.
Write "note" and "text" in the methodology's language (Ukrainian for a Ukrainian one), never in English unless it is English.

JSON only: {"title": "<methodology title or \"\">", "language": "<ISO 639-1>", "items": [{"s": [n] or ["a-b"], "w": "...", "type": "...", <only the keys this type needs>}]}

""" + _catalogue()

_PART = "Part {n} of {total}.{context}"
_AGAIN = "These sentences got no item before; return an item for each of them."
_RECHECK = ("These sentences were classified as info or none, but they read like rules. Classify each again "
            "(setting, auto, checker, student, manual); info or none only if it really is no rule.")
_RECHECK_MANUAL = ("These sentences were classified manual (done by hand in Word) or named nothing from the lists, but MLGR lays the work out itself. "
                   "Classify each again: look for SETTINGS values the sentence states and for an AUTO name that does it; "
                   "student if it is about what the student writes; manual only if nothing of that does it.")


class ImportFailed(Exception):
    pass


class Truncated(Exception):
    """The answer was cut off at its length limit."""


# ── the model ───────────────────────────────────────────────────────────────

def _touch(import_id: int, **fields):
    with Session(engine) as session:
        job = session.get(MethodologyImport, import_id)
        if job:
            for key, value in fields.items():
                setattr(job, key, value)
            job.updated_at = datetime.now(timezone.utc)
            session.add(job)
            session.commit()


def _daily(ex: RateLimitError) -> bool:
    """The limit for the day (tokens or requests), not the one for the minute."""
    return bool(re.search(r"per day|\(TPD\)|\(RPD\)", str(ex)))


def _seconds(retry_after, message: str) -> float:
    if retry_after:
        try:
            return float(retry_after)
        except ValueError:
            pass
    m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", message)
    if m and any(m.groups()):
        h, mi_, sec = (float(g or 0) for g in m.groups())
        return h * 3600 + mi_ * 60 + sec
    return 600.0


def _wait_for_the_day(ex: RateLimitError, retry_after, import_id: int | None):
    """Sleeps until the daily limit lets us go on (the user sees when); too long a wait ends the job."""
    seconds = _seconds(retry_after, str(ex)) + 5
    if seconds > MAX_DAY_WAIT.total_seconds():
        raise ImportFailed("Денний ліміт безкоштовної моделі вичерпано — спробуйте завтра, прочитане збережено") from ex
    until = time.time() + seconds
    logger.warning("methodology_daily_limit", wait_seconds=round(seconds))
    while (left := until - time.time()) > 0:
        if import_id:   # touched every minute, so that the job is not taken for a lost one
            _touch(import_id, stage=f"{DAY}{int(until)}")
        time.sleep(min(60.0, left))


def _ask(prompt: str, import_id: int | None = None) -> dict:
    """One answer of the model as JSON; waits out the rate limit instead of giving up."""
    waits = errors = 0
    while True:
        try:
            response = ai_service._complete(
                retries=0,
                fallback=False,    # the small model misreads sentence numbers: wait for the main one
                messages=[{"role": "system", "content": _SYSTEM}, {"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                reasoning_effort="low",
                max_completion_tokens=3000,   # with the request it must fit 8000 tokens a minute;
                                              # a longer answer: the part is read in halves
            )
            if response.choices[0].finish_reason == "length":
                raise Truncated()
            data = json.loads(response.choices[0].message.content or "")
            if not isinstance(data, dict) or not isinstance(data.get("items", []), list):
                raise ValueError("unexpected JSON")
            return data
        except RateLimitError as ex:
            retry_after = getattr(getattr(ex, "response", None), "headers", {}).get("retry-after")
            if _daily(ex):
                _wait_for_the_day(ex, retry_after, import_id)
                continue
            waits += 1
            if waits > MAX_RATE_WAITS:
                raise ImportFailed("Модель зайнята довше, ніж зазвичай — спробуйте пізніше, прочитане збережено") from ex
            if import_id:
                _touch(import_id, stage=WAITING)
            time.sleep(min(90.0, float(retry_after) + 1) if retry_after else 20.0)
        except (APIError, ValueError) as ex:   # JSONDecodeError is a ValueError
            errors += 1
            logger.warning("methodology_ask_failed", error=str(ex)[:200], attempt=errors)
            if errors >= 4:
                raise ImportFailed("Модель не змогла прочитати частину методички — спробуйте ще раз") from ex
            time.sleep(10 * errors)


def _numbers(value, first: int, last: int) -> list[int]:
    """Sentence numbers of an item ([3, "5-7"]) that belong to the part."""
    out = []
    for v in value if isinstance(value, list) else [value]:
        match = re.fullmatch(r"\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*", str(v))
        if match:
            a = int(match.group(1))
            b = int(match.group(2) or a)
            out.extend(n for n in range(a, min(b, last) + 1) if first <= n <= last)
    return sorted(set(out))


def _words(text: str, n: int = 2) -> list[str]:
    return re.findall(r"\w+", text.lower())[:n]


def _aligned(numbers: list[int], w, sentences: list[str], asked: set[int]) -> list[int] | None:
    """The item's numbers checked against "w", the first words of its first sentence as the model
    copied them. A number off by a few is moved back; an item that fits nowhere is dropped
    (its sentences are then asked about again)."""
    words = _words(re.sub(r"^\s*\[\d+\]\s*", "", str(w or "")))     # the model may copy the [n] tag too
    if not words or sentences is None:
        return numbers                                         # nothing to check by
    fits = lambda k: _words(sentences[k - 1], len(words)) == words
    if fits(numbers[0]):
        return numbers
    for delta in (1, -1, 2, -2, 3, -3):
        if numbers[0] + delta in asked and fits(numbers[0] + delta):
            return [k + delta for k in numbers if k + delta in asked]
    return None


def _items(answer: dict, asked: list[int], sentences: list[str] | None = None) -> list[dict]:
    """The answer's items, each with only the numbers that were asked about."""
    out, allowed = [], set(asked)
    for item in answer.get("items") or []:
        if isinstance(item, dict):
            numbers = [k for k in _numbers(item.get("s"), asked[0], asked[-1]) if k in allowed]
            if numbers:
                numbers = _aligned(numbers, item.get("w"), sentences, allowed)
            if numbers:
                out.append({**item, "s": numbers})
    return out


def _classify(sentences: list[str], asked: list[int], header: str, import_id: int | None) -> dict:
    """One request about the given sentences; an answer cut off for its length: the two halves apart."""
    prompt = header + "\n\n" + "\n".join(f"[{k}] {sentences[k - 1]}" for k in asked)
    try:
        answer = _ask(prompt, import_id)
    except Truncated:
        if len(asked) < 2:
            return {"items": []}           # stays unanswered, and is listed so
        half = len(asked) // 2
        a = _classify(sentences, asked[:half], header, import_id)
        b = _classify(sentences, asked[half:], header, import_id)
        return {"title": a.get("title") or b.get("title"), "language": a.get("language") or b.get("language"),
                "items": a["items"] + b["items"]}
    items = _items(answer, asked, sentences)
    if len(items) < len(answer.get("items") or []):
        logger.info("methodology_items_dropped", given=len(answer.get("items") or []), kept=len(items))
    return {**answer, "items": items}


NO_RULE = ("info", "none")
NAMED = ("auto", "checker", "check", "planned")       # types answered with a name from the lists


def _name(item: dict) -> str:
    kind_of = str(item.get("type") or "")
    return str(item.get(kind_of) or item.get("auto") or item.get("checker") or item.get("check") or "").strip()


def _known(name: str) -> bool:
    return any(name in table or any(re.search(rf"(^|_){known}(_|$)", name) for known in table)
               for table in (AUTO, ADDED, CHECKED, PLANNED, SETTINGS)) if name else False


def _unsure(item: dict) -> bool:
    """Answered "manual", or with a name that is in none of the lists: worth asking once more."""
    return item.get("type") == "manual" or (item.get("type") in NAMED and not _known(_name(item)))


def _recheck(sentences: list[str], items: list[dict], n: int, total: int, import_id: int | None,
             doubt, question: str, rule_like: bool) -> list[dict]:
    """Sentences answered only with the given types (info / none though they read like rules; manual
    though MLGR may do it) are asked about once more; a new answer replaces the old one."""
    by_sentence: dict[int, list] = {}
    for item in items:
        for k in item["s"]:
            by_sentence.setdefault(k, []).append(doubt(item))
    doubtful = [k for k, doubts in sorted(by_sentence.items())
                if all(doubts) and (not rule_like or RULE_WORDS.search(sentences[k - 1]))]
    if not doubtful:
        return items
    if import_id:
        _touch(import_id, stage=CHECKING)
    again = [i for i in _classify(sentences, doubtful, _PART.format(n=n, total=total, context="") + " " + question,
                                  import_id)["items"] if i.get("type") != "heading"]
    answered = {k for item in again for k in item["s"]}
    logger.info("methodology_rechecked", part=n, question=question[:30], doubtful=len(doubtful), answered=len(answered))
    kept = []
    for item in items:
        if doubt(item) and set(item["s"]) <= answered:
            continue
        if doubt(item) and set(item["s"]) & answered:
            item = {**item, "s": [k for k in item["s"] if k not in answered]}
        kept.append(item)
    return kept + again


def _recheck_no_rule(sentences, items, n, total, import_id):
    return _recheck(sentences, items, n, total, import_id, lambda i: i.get("type") in NO_RULE, _RECHECK, rule_like=True)


def _recheck_manual(sentences, items, n, total, import_id):
    return _recheck(sentences, items, n, total, import_id, _unsure, _RECHECK_MANUAL, rule_like=False)


def read_part(sentences: list[str], numbers: list[int], n: int, total: int, previous_section: str = "",
              import_id: int | None = None) -> dict:
    """Every sentence of one part (their numbers, 1-based through the document) classified; asks again,
    about them only, for the sentences left without an answer."""
    context = f" The previous part ended in the section «{previous_section}»." if previous_section else ""
    answer = _classify(sentences, list(numbers), _PART.format(n=n, total=total, context=context), import_id)
    items = answer["items"]
    for _ in range(2):
        covered = {k for item in items for k in item["s"]}
        missing = [k for k in numbers if k not in covered]
        if not missing:
            break
        if import_id:
            _touch(import_id, stage=CHECKING)
        before = [i for i in items if i.get("type") == "heading" and i["s"][0] < missing[0]]
        section = " ".join(sentences[k - 1] for k in before[-1]["s"]) if before else previous_section
        where = f" They are in the section «{section[:200]}»." if section else ""
        items += _classify(sentences, missing, _PART.format(n=n, total=total, context=where) + " " + _AGAIN,
                           import_id)["items"]
    items = _recheck_no_rule(sentences, items, n, total, import_id)
    items = _recheck_manual(sentences, items, n, total, import_id)
    covered = {k for item in items for k in item["s"]}
    headings = [i for i in items if i.get("type") == "heading"]
    last_section = " ".join(sentences[k - 1] for k in headings[-1]["s"]) if headings else previous_section
    return {"title": str(answer.get("title") or "").strip(),
            "language": str(answer.get("language") or "").strip().lower()[:5],
            "last_section": last_section[:200], "items": items,
            "missing": [k for k in numbers if k not in covered]}


# ── the profile ─────────────────────────────────────────────────────────────

FAMILY_OF_LANGUAGE = {"uk": "dstu", "it": "it", "sk": "sk"}


def _coerce(value, kind: str):
    if kind == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("true", "так", "yes", "1")
        return bool(value)
    if kind in ("int", "float"):
        if isinstance(value, str):
            value = float(value.replace(",", ".").strip().split()[0])
        return int(round(float(value))) if kind == "int" else float(value)
    return str(value)


def _set(data: dict, path: str, kinds: list[str], value):
    area, name = path.split(".", 1)
    if area == "layout":
        if name.startswith("margins_mm."):
            margins = list(data["layout"]["margins_mm"])
            margins[int(name.rsplit(".", 1)[1])] = value
            data["layout"]["margins_mm"] = margins
        else:
            data["layout"][name] = value
    else:
        for kind in kinds:
            data["kinds"][kind][name] = value


def _get(data: dict, path: str, kind: str = "lab"):
    area, name = path.split(".", 1)
    if area == "layout":
        if name.startswith("margins_mm."):
            return data["layout"]["margins_mm"][int(name.rsplit(".", 1)[1])]
        return data["layout"][name]
    return data["kinds"][kind][name]


_VALUES_UK = {"top-right": "справа вгорі", "bottom-center": "унизу по центру", "center": "по центру",
              "left": "зліва", "indent": "з абзацного відступу", "references": "«Перелік посилань»",
              "references_course": "«Перелік джерел посилання»", "body": "після змісту", "contents": "зміст",
              "abstract": "реферат"}


def _shown(value, kind: str) -> str:
    if kind == "bool":
        return "так" if value else "ні"
    if kind == "str" and value in _VALUES_UK:
        return _VALUES_UK[value]
    return str(value).replace(".", ",") if kind == "float" else str(value)


def _apply_settings(data: dict, raw: dict, n: str, set_by: dict) -> tuple[str, str]:
    kinds = [k for k in (raw.get("kinds") or []) if k in KINDS] or list(KINDS)
    applied, problems = [], []
    values = raw.get("set") if isinstance(raw.get("set"), dict) else {}
    for name, given in values.items():
        if name not in SETTINGS:
            problems.append(f"невідоме налаштування «{name}»")
            continue
        path, _, label, value_kind = SETTINGS[name]
        try:
            value = _coerce(given, value_kind)
        except (TypeError, ValueError, IndexError):
            problems.append(f"незрозуміле значення «{given}» для «{label}»")
            continue
        targets = kinds if path.startswith("kind.") else ["*"]
        clash = [set_by[(name, k)] for k in targets if (name, k) in set_by and set_by[(name, k)][1] != value]
        if clash:
            other, other_value = clash[0]
            problems.append(f"«{label}» суперечить вказівці {other} (там {_shown(other_value, value_kind)}); "
                            f"залишено значення з {other}")
            continue
        trial = copy.deepcopy(data)
        _set(trial, path, kinds, value)
        try:
            ProfileData.model_validate(trial)
        except ValidationError:
            problems.append(f"значення {_shown(value, value_kind)} не підходить для «{label}»")
            continue
        _set(data, path, kinds, value)
        for k in targets:
            set_by[(name, k)] = (n, value)
        applied.append(f"{label} — {_shown(value, value_kind)}")
    if problems:
        done = f"Профіль: {'; '.join(applied)}. " if applied else ""
        return "manual", done + "Перевірте: " + "; ".join(problems) + "."
    if not applied:
        return "manual", "Не вдалося визначити значення — налаштуйте вручну."
    return "applied", f"Профіль: {'; '.join(applied)}."


def _named(data: dict, raw: dict, name: str, n: str, set_by: dict) -> tuple[str, str]:
    """An "auto" or "planned" answer, by the name it gives — which may be from any of the lists."""
    if name not in AUTO and name not in ADDED and name not in PLANNED and name not in CHECKED and name not in SETTINGS:
        # "checker_units", "auto_toc": the known name inside the one the model gave
        found = [known for known in (*AUTO, *CHECKED, *ADDED, *PLANNED, *SETTINGS) if re.search(rf"(^|_){known}(_|$)", name)]
        name = max(found, key=len) if found else name
    if name in AUTO:
        return "applied", AUTO[name][1]
    if name in CHECKED:
        return "check", CHECKED[name][1]
    if name in ADDED:
        return "applied", ADDED[name][1]
    if name in PLANNED:
        return "planned", PLANNED[name][1]
    if name in SETTINGS:
        path, _, label, value_kind = SETTINGS[name]
        if value_kind == "bool":       # "MLGR does this": the setting is on
            return _apply_settings(data, {**raw, "set": {name: True}}, n, set_by)
        current = _get(data, path)
        return "manual", (f"У профілі є налаштування «{label}» (зараз: {_shown(current, value_kind)}) — "
                          "перевірте, чи це те, що вимагає методичка.")
    return "manual", "Модель не визначила, як MLGR це виконує — перевірте й зробіть самі, якщо потрібно."


_HEADING_LINE = re.compile(r"^\s*(\d+(\.\d+)*\.?\s+)?[^a-zа-яіїєґ]{3,120}$")


def looks_like_heading(text: str) -> bool:
    """«2 НУМЕРАЦІЯ СТОРІНОК», «ВСТУП»: a line in capitals, no instruction of its own."""
    return bool(_HEADING_LINE.match(text)) and bool(re.search(r"[A-ZА-ЯІЇЄҐ]{3}", text))


def _text_of(sentences: list[str], raw: dict) -> str:
    return " ".join(sentences[k - 1] for k in raw["s"])


def _unknown_value(value) -> bool:
    """"?", "", null: the model did not know the value, so it gave none."""
    return value is None or str(value).strip().lower() in ("", "?", "none", "null", "unknown", "n/a")


def assemble(sentences: list[str], parts: list[dict]) -> tuple[dict, str]:
    """(ProfileData as JSON, title) from the model's answers about every sentence."""
    language = next((p["language"] for p in parts if p.get("language")), "uk")
    family = FAMILY_OF_LANGUAGE.get(language, "intl")
    data = PRESETS[family].model_dump(mode="json")
    title = next((p["title"] for p in parts if p.get("title")), "")

    items = [item for part in parts for item in part.get("items", [])]
    # left without an answer however asked: a rule as far as it reads like one, else no instruction
    from app.services.methodology_quick import RULE_LIKE
    items += [{"s": [k], "type": "unanswered" if RULE_LIKE.search(sentences[k - 1]) else "none"}
              for part in parts for k in part.get("missing", [])]
    items.sort(key=lambda i: i["s"][0])
    headings = sorted((i["s"][0], " ".join(sentences[k - 1] for k in i["s"])) for i in items if i.get("type") == "heading")
    covered_by_instructions = set()

    instructions, set_by = [], {}
    shared = Counter(tuple(i["s"]) for i in items if i.get("type") not in ("heading", "none"))
    # what the rules of the quick reading find: a setting the model did not give is applied all the same
    from app.services.methodology_quick import auto_of, checked, settings_of, table_context

    def net_of(raw) -> dict:
        found = {}
        for k in raw["s"]:
            found.update(settings_of(sentences[k - 1]))
        return found

    # The rules are exact where the model is not (it read "spacing as in the text" as "no blank
    # line after a heading"): a value the rules find anywhere overrules the model's other value
    # a value the rules find on the model's own sentence backs it: then a contradiction between two
    # sentences of the methodology is shown, not decided
    nets = {tuple(raw["s"]): net_of(raw) for raw in items
            if raw.get("type") not in ("heading", "none") and not looks_like_heading(_text_of(sentences, raw))}
    net_values = {}
    for found in nets.values():
        for name, value in found.items():
            net_values.setdefault(name, value)

    def agrees(name, given, key) -> bool:
        if name not in net_values or name not in SETTINGS or name in nets.get(key, {}):
            return True
        kind = SETTINGS[name][3]
        try:
            return _coerce(given, kind) == _coerce(net_values[name], kind)
        except (TypeError, ValueError, IndexError):
            return False

    netted, named_net = set(), set()
    for raw in items:
        kind_of = str(raw.get("type") or "").strip()
        if kind_of in ("heading", "none"):
            continue
        if looks_like_heading(_text_of(sentences, raw)):
            continue     # «2 НУМЕРАЦІЯ СТОРІНОК»: a heading of the methodology, whatever the model said
        n = str(len(instructions) + 1)
        covered_by_instructions.update(raw["s"])
        section = next((h for at, h in reversed(headings) if at <= raw["s"][0]), "")
        text = " ".join(sentences[k - 1] for k in raw["s"])           # the methodology's own words
        rule = str(raw.get("text") or "").strip()                      # one of several rules in them
        status = STATUS_FROM_TYPE.get(kind_of, "manual")
        how, own = "", set()
        if kind_of in NAMED:
            status, how = _named(data, raw, _name(raw), n, set_by)
        elif kind_of == "student":
            how = str(raw.get("note") or "").strip() or "Залежить від того, що ви напишете чи зробите."
        elif kind_of == "manual":
            how = str(raw.get("note") or "").strip() or "MLGR цього не робить — зробіть у Word."
        elif kind_of == "setting":
            values = raw.get("set") if isinstance(raw.get("set"), dict) else {}
            values = {k: v for k, v in values.items() if not _unknown_value(v)}
            in_tables = "line_spacing" in values and table_context(text)     # the spacing in tables, not of the text
            if in_tables:
                values = {k: v for k, v in values.items() if k != "line_spacing"}
            if "reference_format" in values and re.search(r"посиланн\w*\s+(в|у)\s+тексті", text.lower()):
                values = {k: v for k, v in values.items() if k != "reference_format"}   # citations, not the list
            values = {k: v for k, v in values.items() if agrees(k, v, tuple(raw["s"]))}
            own = set(values)
            other = [name for name in values if name not in SETTINGS]
            if in_tables and not values:
                status, how = _named(data, raw, "table_spacing", n, set_by)
            elif values and len(other) == len(values):      # a name from AUTO or PLANNED given as a setting
                status, how = _named(data, raw, str(other[0]), n, set_by)
            else:
                status, how = _apply_settings(data, {**raw, "set": values}, n, set_by)
                if in_tables and status == "applied":
                    how = f"{how} {AUTO['table_spacing'][1]}"
        elif kind_of == "unanswered":
            status, how = "manual", UNANSWERED
        elif kind_of == "unread":            # the quick reading, without the model
            status, how = "manual", UNREAD
        elif kind_of != "info":
            status, how = "manual", "Не вдалося визначити, як це виконати — перевірте самі."
        found = {}
        if tuple(raw["s"]) not in netted:
            # a value already set the same way counts too: this instruction is done all the same
            # (but what this instruction already names is not named twice)
            found = {name: v for name, v in net_of(raw).items()
                     if name not in own and f"{SETTINGS[name][2]} —" not in how}
        if found:
            netted.add(tuple(raw["s"]))
            done, done_how = _apply_settings(data, {"set": found}, n, set_by)
            if done == "applied" and status == "applied" and how:
                how = f"{done_how} {how}"
            elif done == "applied" or status not in ("applied", "check"):
                status, how = done, done_how
        # what MLGR does by the words of the rule, if the model sent the student to do it
        # (a setting the model made up, which only clashes with others, too)
        if not found and tuple(raw["s"]) not in named_net and (
                status == "student" or (status == "manual" and not how.startswith("Профіль:"))
                or (kind_of == "info" and RULE_WORDS.search(text))):
            name = auto_of(text)
            if name:
                named_net.add(tuple(raw["s"]))
                status, how = _named(data, raw, name, n, set_by)
        # the text checker: only for what it finds
        if status == "check" and not checked(text):
            status, how = "student", "Залежить від того, що ви напишете чи зробите."
        elif status in ("student", "manual", "info") and not how.startswith("Профіль:") and checked(text) \
                and (status != "info" or RULE_WORDS.search(text)):
            status, how = "check", CHECKED["checker"][1]
        if rule and shared[tuple(raw["s"])] > 1:
            how = f"Правило: {rule}. {how}".strip()
        instructions.append({"id": n, "section": section[:200], "text": text[:2000], "status": status,
                             "how": how[:600]})

    data["source"] = {"title": (title or "Завантажена методичка")[:400], "url": "", "instructions": instructions,
                      "sentences": len(sentences), "skipped": len(sentences) - len(covered_by_instructions)}
    profile = ProfileData.model_validate(data)        # every value was checked on the way
    return profile.model_dump(mode="json"), title


def skipped_sentences(sentences: list[str], parts: list[dict]) -> list[dict]:
    """The sentences not taken for instructions (headings, contents, examples), so that the student
    can look through them too: by the model, or set aside by their look before it ("aside")."""
    kinds = {k: {"aside"} for k in set_aside(sentences)}
    from app.services.methodology_quick import RULE_LIKE
    for part in parts:
        for item in part.get("items", []):
            for k in item["s"]:
                kinds.setdefault(k, set()).add(str(item.get("type")))
        for k in part.get("missing", []):           # no answer, and it does not read like a rule
            if not RULE_LIKE.search(sentences[k - 1]):
                kinds.setdefault(k, set()).add("none")
    for part in parts:                               # as assemble() takes them: headings, not rules
        for item in part.get("items", []):
            if looks_like_heading(_text_of(sentences, item)):
                for k in item["s"]:
                    kinds[k] = {"heading"}
    return [{"n": k, "text": sentences[k - 1], "heading": "heading" in kinds[k], "aside": kinds[k] == {"aside"}}
            for k in range(1, len(sentences) + 1) if kinds.get(k) and kinds[k] <= {"heading", "none", "aside"}]


# ── the job ─────────────────────────────────────────────────────────────────

def text_hash(text: str) -> str:
    return hashlib.sha256(f"{PROMPT_VERSION}\n{text}".encode()).hexdigest()


def saved_parts(partial: dict | None) -> list[dict]:
    """The parts read so far; none if they were read by another version (their numbers may differ)."""
    partial = partial or {}
    return partial.get("parts") or [] if partial.get("v") == PROMPT_VERSION else []


def run(import_id: int):
    """Reads the methodology from the first part not read yet; the result goes to the database."""
    with _active_lock:
        if import_id in _active:
            return
        _active.add(import_id)
    try:
        with Session(engine) as session:
            job = session.get(MethodologyImport, import_id)
            if not job or job.status == DONE:
                return
            text = job.text
            done = list(saved_parts(job.partial))
        sentences = segments(text)
        aside = set(set_aside(sentences))     # plainly no instructions: not worth the model's tokens
        parts = group(sentences, numbers=[k for k in range(1, len(sentences) + 1) if k not in aside])
        _touch(import_id, status=RUNNING, stage=READING, parts_total=len(parts), parts_done=len(done), error="")
        for n in range(len(done) + 1, len(parts) + 1):
            previous = done[-1]["last_section"] if done else ""
            done.append(read_part(sentences, parts[n - 1], n, len(parts), previous, import_id))
            _touch(import_id, partial={"v": PROMPT_VERSION, "parts": done}, parts_done=n, stage=READING)
            logger.info("methodology_part_read", import_id=import_id, part=n, total=len(parts),
                        items=len(done[-1]["items"]), missing=len(done[-1]["missing"]))
        profile, title = assemble(sentences, done)
        _touch(import_id, status=DONE, stage="", profile=profile, title=title[:400])
    except ImportFailed as ex:
        _touch(import_id, status=ERROR, stage="", error=str(ex)[:500])
    except Exception:   # the job must end in a state the user sees
        logger.exception("methodology_import_failed", import_id=import_id)
        _touch(import_id, status=ERROR, stage="", error="Не вдалося прочитати методичку — спробуйте ще раз")
    finally:
        with _active_lock:
            _active.discard(import_id)
            _submitted.discard(import_id)


def dispatch(import_id: int):
    with _active_lock:
        if import_id in _submitted:
            return
        _submitted.add(import_id)
    _executor.submit(run, import_id)


def resume_if_stale(job: MethodologyImport) -> bool:
    """A job whose process is gone (a restart) continues from its last finished part."""
    if job.status not in (QUEUED, RUNNING) or job.id in _submitted:
        return False
    updated = job.updated_at if job.updated_at.tzinfo else job.updated_at.replace(tzinfo=timezone.utc)
    if job.status == RUNNING and datetime.now(timezone.utc) - updated < STALE:
        return False
    dispatch(job.id)
    return True
