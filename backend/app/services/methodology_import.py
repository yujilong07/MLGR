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
from app.services.methodology_text import group, segments
from app.services.profiles import KINDS, PRESETS, ProfileData

logger = structlog.get_logger().bind(service="methodology")

PROMPT_VERSION = "4"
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
# The model reads the English descriptions (Cyrillic costs the model's limit three times as much);
# the student sees the Ukrainian ones.

# name -> (where in ProfileData, for the model, for the student, value type)
SETTINGS = {
    "font_pt": ("layout.font_pt", "body text size, pt", "кегль тексту", "int"),
    "line_spacing": ("layout.line_spacing", "line spacing (1, 1.5, 2)", "міжрядковий інтервал", "float"),
    "margin_top_mm": ("layout.margins_mm.0", "top margin, mm", "верхнє поле, мм", "float"),
    "margin_right_mm": ("layout.margins_mm.1", "right margin, mm", "праве поле, мм", "float"),
    "margin_bottom_mm": ("layout.margins_mm.2", "bottom margin, mm", "нижнє поле, мм", "float"),
    "margin_left_mm": ("layout.margins_mm.3", "left margin, mm", "ліве поле, мм", "float"),
    "indent_cm": ("layout.indent_cm", "paragraph first-line indent, cm", "абзацний відступ, см", "float"),
    "justify": ("layout.justify", "text justified (false: left-aligned)", "вирівнювання за шириною", "bool"),
    "h1_upper": ("layout.h1_upper", "section headings in capitals", "заголовки розділів великими літерами", "bool"),
    "h1_align": ("layout.h1_align", "section headings: \"center\" or \"left\"", "заголовки розділів", "str"),
    "sub_indent": ("layout.sub_indent", "subsection headings at the paragraph indent", "заголовки підрозділів з абзацного відступу", "bool"),
    "h3_italic": ("layout.h3_italic", "level-3 headings italic", "заголовки третього рівня курсивом", "bool"),
    "caption_sep": ("layout.caption_sep", "caption separator: \" – \", \": \" or \". \"", "розділювач у підписі", "str"),
    "table_caption_align": ("layout.table_caption_align", "table caption: \"left\", \"center\" or \"indent\" (at the paragraph indent)", "підпис таблиці", "str"),
    "page_number": ("layout.page_number", "page number: \"top-right\" or \"bottom-center\"", "номер сторінки", "str"),
    "code_pt": ("layout.code_pt", "code listing size, pt", "кегль коду", "int"),
    "table_pt": ("layout.table_pt", "text size in tables, pt", "кегль у таблицях", "int"),
    "reference_format": ("layout.reference_format", "reference list numbering: \"{n}. {text}\" or \"[{n}] {text}\"", "нумерація джерел", "str"),
    "toc_upper": ("layout.toc_upper", "table of contents repeats capitals of section headings", "зміст великими літерами", "bool"),
    "formula_where_indent": ("layout.formula_where_indent", "the \"where …\" line under a formula starts at the paragraph indent", "рядок «де …» з абзацного відступу", "bool"),
    "hyphenation": ("layout.hyphenation", "word hyphenation allowed", "переноси слів", "bool"),
    "local_numbering": ("kind.local_numbering", "figures/tables numbered within the section (2.1)", "нумерація в межах розділу", "bool"),
    "new_page_sections": ("kind.new_page_sections", "every section and structural part starts on a new page", "розділи з нової сторінки", "bool"),
    "h1_space_after": ("kind.h1_space_after", "blank lines after a section heading (0-4)", "порожніх рядків після заголовка розділу", "int"),
    "sub_space_before": ("kind.sub_space_before", "blank lines before a subsection heading (0-4)", "порожніх рядків перед підрозділом", "int"),
    "sub_space_after": ("kind.sub_space_after", "blank lines after a subsection heading (0-4)", "порожніх рядків після заголовка підрозділу", "int"),
    "tight_headings": ("kind.tight_headings", "no blank lines between two headings in a row", "без порожніх рядків між заголовками поспіль", "bool"),
    "spaced_blocks": ("kind.spaced_blocks", "a blank line above and below figures, formulas, tables", "порожній рядок довкола рисунків, формул, таблиць", "bool"),
    "numbers_from_body": ("kind.numbers_from_body", "title page, task sheet, contents counted but carry no page number", "титулка й зміст без номерів сторінок", "bool"),
    "always_references": ("kind.always_references", "the reference list is required", "перелік джерел обов’язковий", "bool"),
    "references_title": ("kind.references_title", "reference list heading: \"references\" (Перелік посилань) or \"references_course\" (Перелік джерел посилання)", "заголовок переліку джерел", "str"),
    "page_number_pt": ("kind.page_number_pt", "page number size, pt", "кегль номера сторінки", "int"),
}

# what MLGR always does: name -> (for the model, for the student)
AUTO = {
    "a4": ("A4 pages", "Документ має сторінки A4."),
    "font_family": ("all text in Times New Roman", "Увесь текст — Times New Roman."),
    "black_text": ("black text of normal weight, bold headings", "Текст чорний, звичайної жирності; заголовки напівжирні."),
    "headings_plain": ("headings not underlined, no dot after the number", "Заголовки не підкреслюються, без крапки після номера."),
    "section_numbering": ("sections numbered 1, 2, 3 in Arabic numerals, no dot after", "Розділи нумеруються арабськими цифрами, без крапки після номера."),
    "sub_numbering": ("subsections and items numbered within the section: 1.1, 1.1.1", "Підрозділи й пункти нумеруються в межах розділу: 1.1, 1.1.1."),
    "structural_unnumbered": ("introduction, conclusions, references, contents, abbreviations are not numbered", "Вступ, висновки, перелік джерел, зміст і скорочення — без номерів."),
    "introduction_element": ("an introduction before the sections", "Вступ — окремий елемент перед розділами."),
    "conclusions_element": ("conclusions after the sections", "Висновки — окремий елемент після розділів."),
    "abbreviations_element": ("an optional list of abbreviations before the introduction", "Перелік скорочень — окремий елемент перед вступом (поле «Скорочення»)."),
    "toc": ("the table of contents is made automatically, with page numbers", "Зміст складається сам, з номерами сторінок."),
    "title_page": ("the title page comes first, by the institution's template", "Титульна сторінка — перша, за шаблоном закладу."),
    "pages_continuous": ("pages numbered continuously in Arabic numerals, the title page counted", "Сторінки нумеруються наскрізно арабськими цифрами, титульна теж рахується."),
    "keep_heading": ("a heading never stays alone at the bottom of a page (kept with 2+ lines)", "Заголовок не лишається внизу сторінки: переходить разом щонайменше з двома рядками тексту."),
    "no_hyphenation": ("Word and PDF do not hyphenate words", "Word і PDF не переносять слів."),
    "text_indent": ("the text of sections and subsections starts at the paragraph indent", "Текст розділів і підрозділів починається з абзацного відступу."),
    "figure_caption": ("\"Figure N – Title\" centred under the figure", "Під рисунком по центру — «Рисунок N – Назва»."),
    "figure_numbering": ("figures are numbered, a single one too", "Рисунки нумеруються; єдиний рисунок — теж."),
    "figure_one_page": ("a figure fits on one page and is never split", "Рисунок вміщується на одну сторінку й не розривається."),
    "table_caption": ("\"Table N – Title\" above the table", "Над таблицею — «Таблиця N – Назва»."),
    "table_numbering": ("tables are numbered, a single one too", "Таблиці нумеруються; єдина таблиця — теж."),
    "table_header_repeat": ("the table header row repeats on every page", "Шапка таблиці повторюється на кожній сторінці."),
    "table_spacing": ("single line spacing in tables", "У таблицях інтервал 1,0."),
    "formula_layout": ("a formula centred, its number in round brackets at the right margin", "Формула посередині рядка, номер у круглих дужках біля правого поля."),
    "formula_numbering": ("formulas numbered within the section (1.1), in an appendix with its letter (A.1)", "Формули нумеруються в межах розділу (1.1), у додатку — з його літерою (А.1)."),
    "formula_indices": ("indices and powers in formulas are uniform and smaller than the symbol", "Індекси й степені у формулах однакові й менші за символ."),
    "listing_caption": ("code listings are captioned and numbered", "Лістинги коду підписуються й нумеруються."),
    "references_list": ("the reference list is numbered and placed after the conclusions on a new page", "Перелік джерел нумерується й стоїть після висновків, з нової сторінки."),
    "appendix_heading": ("appendix: \"APPENDIX A\" centred, its title on the next line", "Додаток: «ДОДАТОК А» по центру, його назва на наступному рядку."),
    "appendix_new_page": ("every appendix starts on a new page", "Кожен додаток — з нової сторінки."),
    "appendix_letters": ("appendices lettered by the alphabet (Ukrainian without Ґ Є З І Ї Й О Ч Ь)", "Додатки позначаються літерами абетки (українська — без Ґ, Є, З, І, Ї, Й, О, Ч, Ь)."),
    "appendix_numbering": ("subsections, figures, tables, formulas of an appendix numbered with its letter (A.1)", "Підрозділи, рисунки, таблиці, формули додатка нумеруються з його літерою (А.1)."),
    "appendix_pages": ("appendices are included in the page numbering", "Додатки входять до наскрізної нумерації сторінок."),
}

# what MLGR will do: name -> (for the model, for the student)
PLANNED = {
    "checker": ("a checker of the text: units, numbers, decimal comma, signs, references to figures/tables/sources, their order", "Буде в перевірці тексту (наступний етап): MLGR знайде такі місця й попередить."),
    "diploma": ("thesis pieces: abstract (реферат) with counted pages/figures/tables/sources, task sheet, conclusions to each chapter", "Буде з кваліфікаційною (дипломною) роботою: реферат з підрахунком, завдання, висновки до розділів."),
    "heading_level4": ("a 4th heading level (1.1.1.1)", "Четвертий рівень нумерації (1.1.1.1) буде додано."),
    "figure_legend": ("explanatory data under a figure, above its caption", "Окреме поле для пояснювальних даних рисунка буде додано."),
    "table_continuation": ("\"Continuation of table N\" above a table's continuation", "Напис «Продовження таблиці …» буде додано; поки його можна вписати у Word."),
    "formula_unnumbered": ("leaving a formula without a number", "Можливість не нумерувати окрему формулу буде додано."),
    "nested_lists": ("nested lists with their own indents", "Вкладені переліки з власними відступами буде додано."),
    "abbreviations_columns": ("abbreviations sorted alphabetically in two columns", "Сортування скорочень за абеткою і два стовпці буде додано."),
    "pdf_appendix": ("a ready document (PDF) inserted as an appendix", "Вставлення готового документа (PDF) як додатка буде додано."),
}

STATUS_FROM_TYPE = {"setting": "applied", "auto": "applied", "planned": "planned", "student": "student",
                    "manual": "manual", "info": "info"}
UNANSWERED = "Модель не розібрала це речення — прочитайте його в методичці й виконайте, якщо це вимога."


def _catalogue() -> str:
    settings = "\n".join(f"  {name}: {desc}" for name, (_, desc, _, _) in SETTINGS.items())
    auto = "\n".join(f"  {name}: {desc}" for name, (desc, _) in AUTO.items())
    planned = "\n".join(f"  {name}: {desc}" for name, (desc, _) in PLANNED.items())
    return f"SETTINGS:\n{settings}\nAUTO:\n{auto}\nPLANNED:\n{planned}"


_SYSTEM = """You classify the sentences of a university methodology (guidelines for formatting students' works) for MLGR, an app that lays such works out. The user gives numbered sentences [n].

EVERY sentence number must be in at least one item. Each item has "w": the first two words of its first sentence, copied exactly (this checks the numbers). Types:
- "heading": a heading of the methodology itself.
- "none": not an instruction: title page, authors, contents, page numbers, an example that only shows a rule stated in another sentence, a sample bibliographic entry, a sample text.
- An instruction (a requirement, recommendation, permission or prohibition, also about content, wording, printing, signatures, deadlines; also a rule shown only by an example) gets one of:
  "setting" + "set": {NAME: value} from SETTINGS (mm, cm, pt, true/false) - ONLY values the sentence itself states, never assumed ones (a sentence about something else sets nothing), + "kinds" (subset of "lab", "essay", "course") only if it is for some kinds of work only (lab = lab/practical/control work, essay = essay, course = course work/project/thesis);
  "auto" + "auto": NAME, only if that AUTO entry fully covers it;
  "planned" + "planned": NAME, only if that PLANNED entry covers it;
  "student": depends on what the student writes or does;
  "manual" + "note": a rule nothing above covers; note = what the student must do, a short plain sentence in the methodology's language (never a code name);
  "info": background, or a permission that changes nothing.
Look through AUTO and SETTINGS first: numbering of sections, subsections, figures, tables, formulas and pages, captions, contents, appendices are usually there. If unsure between auto and manual: manual. Consecutive "none" sentences (a sample list, a sample contents, a sample text) go in ONE item with a range ["a-b"], "w" = the first words of sentence a. A sentence with several rules: one item per rule, same "s", each with a short "text" restating its rule in the methodology's language.

JSON only: {"title": "<the methodology's title if shown, else \"\">", "language": "<ISO 639-1>", "items": [{"s": [n, ...] or ["a-b"], "w": "...", "type": "...", "set": {...}, "kinds": [...], "auto": "...", "planned": "...", "note": "...", "text": "..."}]}

""" + _catalogue()

_PART = "Part {n} of {total}.{context}\n\n{sentences}"
_AGAIN = "\n\nThese sentences got no item: {missing}. Return items ONLY for them (all of them)."


class ImportFailed(Exception):
    pass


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
                max_completion_tokens=3500,   # the request (with the answer) must fit 8000 tokens a minute
            )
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


def _aligned(numbers: list[int], w, sentences: list[str], first: int, last: int) -> list[int] | None:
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
        if first <= numbers[0] + delta <= last and fits(numbers[0] + delta):
            return [k + delta for k in numbers if first <= k + delta <= last]
    return None


def _items(answer: dict, first: int, last: int, sentences: list[str] | None = None) -> list[dict]:
    out = []
    for item in answer.get("items") or []:
        if isinstance(item, dict):
            numbers = _numbers(item.get("s"), first, last)
            if numbers:
                numbers = _aligned(numbers, item.get("w"), sentences, first, last)
            if numbers:
                out.append({**item, "s": numbers})
    return out


def read_part(sentences: list[str], start: int, end: int, n: int, total: int, previous_section: str = "",
              import_id: int | None = None) -> dict:
    """Every sentence of one part classified; asks again about the sentences left without an answer."""
    first, last = start + 1, end      # sentence numbers are 1-based through the document
    context = f" The previous part ended in the section «{previous_section}»." if previous_section else ""
    prompt = _PART.format(n=n, total=total, context=context,
                          sentences="\n".join(f"[{k}] {sentences[k - 1]}" for k in range(first, last + 1)))
    answer = _ask(prompt, import_id)
    items = _items(answer, first, last, sentences)
    if len(items) < len(answer.get("items") or []):
        logger.info("methodology_items_dropped", part=n, given=len(answer.get("items") or []), kept=len(items))
    for _ in range(2):
        covered = {k for item in items for k in item["s"]}
        missing = [k for k in range(first, last + 1) if k not in covered]
        if not missing:
            break
        if import_id:
            _touch(import_id, stage=CHECKING)
        again = _ask(prompt + _AGAIN.format(missing=", ".join(map(str, missing))), import_id)
        items += [i for i in _items(again, first, last, sentences) if set(i["s"]) & set(missing)]
    covered = {k for item in items for k in item["s"]}
    headings = [i for i in items if i.get("type") == "heading"]
    last_section = " ".join(sentences[k - 1] for k in headings[-1]["s"]) if headings else previous_section
    return {"title": str(answer.get("title") or "").strip(),
            "language": str(answer.get("language") or "").strip().lower()[:5],
            "last_section": last_section[:200], "items": items,
            "missing": [k for k in range(first, last + 1) if k not in covered]}


# ── the profile ─────────────────────────────────────────────────────────────

FAMILY_OF_LANGUAGE = {"uk": "dstu", "it": "it"}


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


def _shown(value, kind: str) -> str:
    if kind == "bool":
        return "так" if value else "ні"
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


def assemble(sentences: list[str], parts: list[dict]) -> tuple[dict, str]:
    """(ProfileData as JSON, title) from the model's answers about every sentence."""
    language = next((p["language"] for p in parts if p.get("language")), "uk")
    family = FAMILY_OF_LANGUAGE.get(language, "intl")
    data = PRESETS[family].model_dump(mode="json")
    title = next((p["title"] for p in parts if p.get("title")), "")

    items = [item for part in parts for item in part.get("items", [])]
    items += [{"s": [k], "type": "unanswered"} for part in parts for k in part.get("missing", [])]
    items.sort(key=lambda i: i["s"][0])
    headings = sorted((i["s"][0], " ".join(sentences[k - 1] for k in i["s"])) for i in items if i.get("type") == "heading")
    covered_by_instructions = set()

    instructions, set_by = [], {}
    for raw in items:
        kind_of = str(raw.get("type") or "").strip()
        if kind_of in ("heading", "none"):
            continue
        n = str(len(instructions) + 1)
        covered_by_instructions.update(raw["s"])
        section = next((h for at, h in reversed(headings) if at <= raw["s"][0]), "")
        text = str(raw.get("text") or "").strip() or " ".join(sentences[k - 1] for k in raw["s"])
        status = STATUS_FROM_TYPE.get(kind_of, "manual")
        how = ""
        if kind_of == "auto":
            how = AUTO.get(str(raw.get("auto") or ""), (None, ""))[1]
            if not how:
                status, how = "manual", "MLGR цього сам не робить — зробіть у Word."
        elif kind_of == "planned":
            how = PLANNED.get(str(raw.get("planned") or ""), (None, ""))[1]
            if not how:
                status, how = "manual", "MLGR цього поки не робить — зробіть у Word."
        elif kind_of == "student":
            how = str(raw.get("note") or "").strip() or "Залежить від того, що ви напишете чи зробите."
        elif kind_of == "manual":
            how = str(raw.get("note") or "").strip() or "MLGR цього не робить — зробіть у Word."
        elif kind_of == "setting":
            status, how = _apply_settings(data, raw, n, set_by)
        elif kind_of == "unanswered":
            status, how = "manual", UNANSWERED
        elif kind_of != "info":
            status, how = "manual", "Не вдалося визначити, як це виконати — перевірте самі."
        instructions.append({"id": n, "section": section[:200], "text": text[:2000], "status": status,
                             "how": how[:600]})

    data["source"] = {"title": (title or "Завантажена методичка")[:400], "url": "", "instructions": instructions,
                      "sentences": len(sentences), "skipped": len(sentences) - len(covered_by_instructions)}
    profile = ProfileData.model_validate(data)        # every value was checked on the way
    return profile.model_dump(mode="json"), title


def skipped_sentences(sentences: list[str], parts: list[dict]) -> list[dict]:
    """The sentences the model did not take for instructions (headings, contents, examples), so that
    the student can look through them too."""
    kinds = {}
    for part in parts:
        for item in part.get("items", []):
            for k in item["s"]:
                kinds.setdefault(k, set()).add(str(item.get("type")))
    return [{"n": k, "text": sentences[k - 1], "heading": "heading" in kinds.get(k, set())}
            for k in range(1, len(sentences) + 1) if kinds.get(k) and kinds[k] <= {"heading", "none"}]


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
        parts = group(sentences)
        _touch(import_id, status=RUNNING, stage=READING, parts_total=len(parts), parts_done=len(done), error="")
        for n in range(len(done) + 1, len(parts) + 1):
            previous = done[-1]["last_section"] if done else ""
            start, end = parts[n - 1]
            done.append(read_part(sentences, start, end, n, len(parts), previous, import_id))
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
