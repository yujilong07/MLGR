import os
import time
import structlog
from openai import OpenAI, RateLimitError
from app.config import settings
from app.services.content import (
    APPENDIX_LETTERS, MAX_DEPTH, children, item_blocks, main_and_appendices, strip_inline_math, table_rows,
)

_MAX_TABLE_ROWS = 25

client = OpenAI(
    api_key=settings.groq_api_key,
    base_url="https://api.groq.com/openai/v1",
    # 429 / 5xx / dropped connections are retried with backoff (honouring Retry-After)
    max_retries=int(os.getenv("AI_MAX_RETRIES", "3")),
    timeout=float(os.getenv("AI_TIMEOUT_SECONDS", "120")),
)

logger = structlog.get_logger().bind(service="ai")

# Groq retires models periodically: list available ones via GET /openai/v1/models
_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# Groq limits every model separately. When the main model's limit is used up, requests go to
# this one (same family: same parameters such as reasoning_effort). Empty = no fallback.
_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")


def _complete(retries: int | None = None, fallback: bool = True, **kwargs):
    """chat.completions.create on the main model, on the fallback one when the main model is rate limited
    (unless `fallback` is off: the caller would rather wait for the main model)."""
    api = client if retries is None else client.with_options(max_retries=retries)
    try:
        return api.chat.completions.create(model=_MODEL, **kwargs)
    except RateLimitError:
        if not fallback or not _FALLBACK_MODEL or _FALLBACK_MODEL == _MODEL:
            raise
        logger.warning("ai_rate_limited", model=_MODEL, fallback=_FALLBACK_MODEL)
        return api.chat.completions.create(model=_FALLBACK_MODEL, **kwargs)
_LANG_RULE = (
    "Відповідай ВИКЛЮЧНО українською мовою. Не використовуй жодних слів іншими мовами. "
    # Text goes straight into a .docx, so markdown symbols would show up literally
    "Пиши звичайним суцільним текстом без Markdown: без **, #, `, таблиць і маркованих списків."
)


_ESSAY_INTRO_PROMPT = (
    "Ти досвідчений викладач, який допомагає написати розділ «Вступ» до реферату або курсової роботи "
    "студента чи учня (тип роботи й рівень закладу зазначено в описі). "
    "Для курсової роботи вступ обов’язково містить: актуальність теми, мету, задачі (що послідовно "
    "розв’язується в розділах), об’єкт і предмет дослідження — лише якщо їх можна вивести з матеріалу. "
    "Тобі дають тему, дисципліну та назви розділів (і, можливо, їхній зміст). "
    "Напиши 2–3 абзаци (120–220 слів): актуальність теми, мета реферату та коротко — які питання "
    "розглянуто в розділах. Не вигадуй фактів, чисел і джерел, яких немає у матеріалі. "
    "Безособова форма, академічний стиль. Не додавай заголовок «Вступ». "
    + _LANG_RULE
)


# ── English, Italian and Slovak documents ────────────────────────────────────────────
# The Ukrainian prompts above are tuned and stay as they are; documents in another language
# get the same instructions in English, with the answer required in the document's language.
_RULE = {
    "en": "Write ONLY in English.",
    "it": "Scrivi ESCLUSIVAMENTE in italiano (write ONLY in Italian).",
    "sk": "Píš VÝLUČNE po slovensky, spisovnou slovenčinou (write ONLY in Slovak).",
}
_PLAIN = " Plain continuous text without Markdown: no **, #, `, tables or bullet lists."


def _rule(language: str) -> str:
    return _RULE.get(language, _RULE["en"]) + _PLAIN


_PROMPTS = {
    "conclusion": (
        "You are an experienced lecturer who writes the Conclusions section of a student's work at a "
        "university or college, or of a pupil's work at school (laboratory or practical work, essay or "
        "course work). Match the level and style to the institution given in the description. You get "
        "the full content of the work: topic, subject, aim, sections with text, code fragments and figure "
        "captions.\n\n"
        "First, silently analyse the work: decide what kind it is (practical work with code or a "
        "theoretical essay), what exactly was done, which methods, algorithms, technologies and tools were "
        "used, which results, numbers or observations are reported, and whether the stated aim was achieved.\n\n"
        "Then write conclusions about this particular work:\n"
        "- mention concrete things from the work: names of algorithms, libraries, methods, data structures, "
        "the results and numbers obtained; for code, what exactly it implements;\n"
        "- for an essay, summarise the key points developed in its sections;\n"
        "- relate the results to the aim of the work;\n"
        "- do NOT invent facts, numbers, results or experimental conditions that are not in the material, "
        "and do not describe the code inaccurately; if unsure, be more general;\n"
        "- avoid empty phrases such as \"practical skills were acquired\" unless something concrete from the "
        "work stands behind them.\n\n"
        "Before answering, check every statement: if it is not in the material or does not follow directly "
        "from it, remove it.\n\n"
        "Format: 1-3 paragraphs (120-250 words), impersonal academic style{example}. "
        "Do not add a heading. "
    ),
    "essay_intro": (
        "You are an experienced lecturer helping to write the Introduction of a student's or pupil's essay "
        "or course work (the type of work and the level of the institution are given in the description). "
        "For a course work the introduction must contain the relevance of the topic, the aim, the tasks "
        "(what is solved step by step in the sections), the object and the subject of the study, but only "
        "if they can be derived from the material. You get the topic, the subject and the section titles "
        "(possibly with their content). Write 2-3 paragraphs (120-220 words): relevance of the topic, the aim "
        "and briefly which questions the sections cover. Do not invent facts, numbers or sources that are "
        "not in the material. Impersonal academic style. Do not add a heading. "
    ),
    "lab_intro": "You write the introduction of a laboratory work from its aim. Write one short paragraph. ",
    "improve": (
        "You are an academic editor. Improve the academic style and wording of the given text. It is strictly "
        "forbidden to add facts, data or information that are not in the original: only improve how it is "
        "presented. Return only the edited text, without explanations or comments. "
    ),
    "part": (
        "You help a lecturer prepare the conclusions of a student's work. You get the topic and aim of the "
        "work and ONE of its parts (several sections). Briefly write down what exactly was done in this part: "
        "concrete methods, algorithms, technologies, what the code implements, results and numbers, "
        "observations. Only facts from the text: invent nothing and do not evaluate. Length: 60-150 words, "
        "continuous text. "
    ),
}
_CONCLUSION_EXAMPLE = {
    "en": ', e.g. "In the course of this laboratory work, ..."',
    "it": ", ad es. «Nel corso dell’esperienza di laboratorio è stato...»",
    "sk": ", napr. „V rámci laboratórneho cvičenia bolo...“",
}


def _prompt(name: str, language: str) -> str:
    text = _PROMPTS[name]
    if name == "conclusion":
        text = text.format(example=_CONCLUSION_EXAMPLE.get(language, ""))
    return text + _rule(language)


# Labels of the plain-text report the model reads
_LABELS = {
    "uk": {"kind": "Тип роботи", "institution": "Заклад", "school": "школа (учнівська робота)",
           "university": "університет / коледж", "topic": "Тема роботи", "subject": "Дисципліна",
           "aim": "Мета роботи", "intro": "Вступ", "untitled": "(без назви)", "formula": "Формула (LaTeX)",
           "code": "Код", "code_cut": "... (код скорочено)", "rows_more": "... ще {n} рядків", "table": "Таблиця",
           "figure": "Рисунок", "appendix": "Додаток", "cut": "... (решту роботи скорочено)",
           "section_cut": "... (розділ скорочено)", "part": "Частина {n} з {total}:", "sections": "Розділи роботи:",
           "long": "Робота велика, тому нижче — стислий виклад її частин по порядку.",
           "part_done": "Частина {n}. Що зроблено:", "language": "Мова документа: українська"},
    "en": {"kind": "Type of work", "institution": "Institution", "school": "school (pupil's work)",
           "university": "university / college", "topic": "Topic", "subject": "Subject",
           "aim": "Aim of the work", "intro": "Introduction", "untitled": "(untitled)", "formula": "Formula (LaTeX)",
           "code": "Code", "code_cut": "... (code shortened)", "rows_more": "... {n} more rows", "table": "Table",
           "figure": "Figure", "appendix": "Appendix", "cut": "... (the rest of the work is shortened)",
           "section_cut": "... (section shortened)", "part": "Part {n} of {total}:", "sections": "Sections of the work:",
           "long": "The work is long, so below is a condensed account of its parts, in order.",
           "part_done": "Part {n}. What was done:", "language": "Language of the document: {name}"},
}
_KIND_NAMES_EN = {"lab": "laboratory / practical work", "essay": "essay",
                  "course": "course work (course project)", "thesis": "bachelor's / master's thesis"}


def _language(report) -> str:
    language = getattr(report, "language", "uk") or "uk"
    return language if language in ("uk", "en", "it", "sk") else "uk"


def _labels(report) -> dict:
    return _LABELS["uk" if _language(report) == "uk" else "en"]


def generate_introduction(goal: str, essay_context: str | None = None, language: str = "uk") -> str:
    """Lab: a short introduction from the goal. Essay: the ВСТУП section from the topic and outline."""
    t0 = time.perf_counter()
    logger.info("ai_request_start", fn="generate_introduction", model=_MODEL, essay=bool(essay_context),
                language=language)
    if language != "uk":
        messages = [
            {"role": "system", "content": _prompt("essay_intro" if essay_context else "lab_intro", language)},
            {"role": "user", "content": essay_context or f"Aim of the work: {goal}"},
        ]
    elif essay_context:
        messages = [
            {"role": "system", "content": _ESSAY_INTRO_PROMPT},
            {"role": "user", "content": essay_context},
        ]
    else:
        messages = [
            {
                "role": "system",
                "content": (
                    "Ти асистент який пише вступ до лабораторної роботи на основі її мети. "
                    "Напиши один короткий абзац вступу. "
                    + _LANG_RULE
                ),
            },
            {"role": "user", "content": f"Мета роботи: {goal}"},
        ]
    try:
        response = _complete(
            temperature=0.3,
            messages=messages,
        )
        logger.info(
            "ai_request_done",
            fn="generate_introduction",
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
            total_tokens=response.usage.total_tokens,
        )
        return _strip_markdown(response.choices[0].message.content)
    except Exception:
        logger.error(
            "ai_request_failed",
            fn="generate_introduction",
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
            exc_info=True,
        )
        raise


def improve_section_text(text: str, language: str = "uk") -> str:
    t0 = time.perf_counter()
    logger.info("ai_request_start", fn="improve_section_text", model=_MODEL)
    try:
        response = _complete(
            temperature=0.3,
            messages=[
                {
                    "role": "system",
                    "content": _prompt("improve", language) if language != "uk" else (
                        "Ти науковий редактор. Покращуй академічний стиль і формулювання "
                        "наданого тексту. "
                        "Суворо заборонено додавати нові факти, дані або інформацію, "
                        "яких немає в оригіналі — лише покращуй подачу того що вже є. "
                        "Повертай виключно відредагований текст без пояснень і коментарів. "
                        + _LANG_RULE
                    ),
                },
                {"role": "user", "content": text},
            ]
        )
        logger.info(
            "ai_request_done",
            fn="improve_section_text",
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
            total_tokens=response.usage.total_tokens,
        )
        return response.choices[0].message.content
    except Exception:
        logger.error(
            "ai_request_failed",
            fn="improve_section_text",
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
            exc_info=True,
        )
        raise


# Keeps the prompt within model limits on long reports
_MAX_CODE_CHARS = 1500
_MAX_CONTEXT_CHARS = 14000

CONCLUSION_PROMPT_VERSION = "5"

_CONCLUSION_SYSTEM_PROMPT = (
    "Ти досвідчений викладач, який пише розділ «Висновки» до навчальної роботи студента "
    "університету чи коледжу або учня школи (лабораторної, практичної або реферату). "
    "Рівень і стиль висновків відповідай рівню закладу, зазначеному в описі роботи. "
    "Тобі дають повний зміст роботи: тему, дисципліну, мету, розділи з текстом, "
    "фрагменти коду та підписи рисунків.\n\n"
    "Спочатку мовчки проаналізуй роботу: визначи її тип (практична робота з кодом чи "
    "теоретичний реферат), що саме було зроблено, які методи, алгоритми, технології, "
    "інструменти використано, які результати, числа чи спостереження наведено, "
    "і чи досягнуто поставленої мети.\n\n"
    "Потім напиши висновки, які стосуються саме цієї роботи:\n"
    "- згадуй конкретні речі з роботи: назви алгоритмів, бібліотек, методів, структур даних, "
    "отримані результати та числа; для коду — що саме він реалізує;\n"
    "- для реферату підсумуй ключові положення та думки, розкриті в розділах;\n"
    "- співвіднеси результати з метою роботи;\n"
    "- НЕ вигадуй фактів, чисел, результатів чи умов експерименту (тип даних, обладнання тощо), "
    "яких немає в матеріалі, і не переказуй код неточно — якщо не впевнений, пиши загальніше;\n"
    "- уникай загальних фраз без змісту на кшталт «набуто практичних навичок» або "
    "«робота є актуальною», якщо за ними не стоїть щось конкретне з роботи.\n\n"
    "Перед відповіддю перевір кожне твердження висновку: якщо його немає в матеріалі "
    "або воно не випливає з нього напряму — прибери його.\n\n"
    "Формат: 1–3 абзаци (120–250 слів), безособова форма, академічний стиль, наприклад "
    "«У ході виконання лабораторної роботи було...». Не додавай заголовок «Висновки». "
    + _LANG_RULE
)


def _strip_markdown(text):
    """The text goes into Word as-is; drop inline markdown marks the model may still emit."""
    return text.replace('`', '').replace('*', '') if text else text


def _report_header(report) -> str:
    L = _labels(report)
    kinds = _KIND_NAMES if _language(report) == "uk" else _KIND_NAMES_EN
    level = L["school"] if getattr(report, "level", "university") == "school" else L["university"]
    lines = [
        f"{L['kind']}: {kinds.get(getattr(report, 'kind', 'lab'), kinds['lab'])}",
        f"{L['institution']}: {level}",
        f"{L['topic']}: {report.title}",
        f"{L['subject']}: {report.discipline}",
    ]
    if _language(report) != "uk":
        from app.services.locale import TEXT
        lines.append(L["language"].format(name=TEXT[_language(report)]["language_name"]))
    if (report.goal or "").strip():
        lines.append(f"{L['aim']}: {report.goal}")
    if (getattr(report, "introduction", None) or "").strip():
        lines.append(f"{L['intro']}: {strip_inline_math(report.introduction)}")
    return "\n".join(lines)


_KIND_NAMES = {"lab": "лабораторна / практична робота", "essay": "реферат",
               "course": "курсова робота (курсовий проєкт)", "thesis": "кваліфікаційна (дипломна) робота"}


def report_section_blocks(report) -> list[str]:
    """One plain-text block per top-level section (with its sub-items, code, tables and
    figure captions); appendices come last as "Додаток А"."""
    images_by_path = {}
    for img in getattr(report, "images", None) or []:
        images_by_path.setdefault(img.section_path, []).append(img.caption)
    L = _labels(report)
    from app.services.locale import TEXT
    letters = TEXT[_language(report)]["appendix_letters"]

    def block(number, item, path):
        title = (item.get("title") or "").strip() or L["untitled"]
        lines = [f"\n{number} {title}"]
        for b in item_blocks(item):
            if b["type"] == "text" and (b.get("text") or "").strip():
                lines.append(strip_inline_math(b["text"].strip()))
            elif b["type"] == "formula" and (b.get("latex") or "").strip():
                lines.append(f"{L['formula']}: {b['latex'].strip()}")
            elif b["type"] == "code" and (b.get("code") or "").strip():
                code = b["code"].strip()
                if len(code) > _MAX_CODE_CHARS:
                    code = code[:_MAX_CODE_CHARS] + "\n" + L["code_cut"]
                lines.append(f"{L['code']} ({b.get('language') or 'code'}):\n{code}")
            elif b["type"] == "table":
                rows = table_rows(b)
                if rows:
                    shown = "\n".join(" | ".join(strip_inline_math(c) for c in row) for row in rows[:_MAX_TABLE_ROWS])
                    more = ("\n" + L["rows_more"].format(n=len(rows) - _MAX_TABLE_ROWS)
                            if len(rows) > _MAX_TABLE_ROWS else "")
                    lines.append(f"{L['table']} «{(b.get('caption') or '').strip()}»:\n{shown}{more}")
        for caption in images_by_path.get(path, []):
            lines.append(f"{L['figure']}: {caption}")
        return "\n".join(lines)

    def walk(item, label, path, depth):
        parts = [block(label, item, path)]
        if depth < MAX_DEPTH:
            for k, sub in enumerate(children(item)):
                parts += walk(sub, f"{label}.{k + 1}", f"{path}.{k}", depth + 1)
        return parts

    main, appendices = main_and_appendices(report.sections)
    blocks = ["\n".join(walk(s, str(n), str(idx), 1)) for n, (idx, s) in enumerate(main, start=1)]
    blocks += ["\n".join(walk(s, f"{L['appendix']} {letters[k % len(letters)]}", str(idx), 1))
               for k, (idx, s) in enumerate(appendices)]
    return blocks


def build_report_context(report, limit: int | None = _MAX_CONTEXT_CHARS) -> str:
    """Readable plain-text view of the whole report for the model (instead of a raw dict dump)."""
    context = "\n".join([_report_header(report), *report_section_blocks(report)])
    if limit and len(context) > limit:
        context = context[:limit] + "\n" + _labels(report)["cut"]
    return context


# ── Long reports: summarise in parts first ───────────────────────────────────
# One request with the whole of a big report sometimes comes back empty (the model
# spends its budget reasoning, or the request hits the provider's token limit).
# Above these limits each part is condensed separately and the conclusion is
# written from the condensed parts.
CHUNK_SECTIONS_THRESHOLD = 4
_MAX_PART_CHARS = 6000
_MAX_SECTIONS_PER_PART = 3

_PART_SYSTEM_PROMPT = (
    "Ти допомагаєш викладачу підготувати висновки до студентської роботи. "
    "Тобі дають тему й мету роботи та ОДНУ її частину (кілька розділів). "
    "Стисло випиши, що саме зроблено в цій частині: конкретні методи, алгоритми, технології, "
    "що реалізує код, отримані результати й числа, спостереження. "
    "Лише факти з тексту — нічого не вигадуй і не оцінюй. "
    "Обсяг: 60–150 слів, суцільний текст. "
    + _LANG_RULE
)


def needs_chunking(report) -> bool:
    sections = report.sections or []
    return (
        len(sections) > CHUNK_SECTIONS_THRESHOLD
        or len(build_report_context(report, limit=None)) > _MAX_CONTEXT_CHARS
    )


def split_report_parts(report) -> list[str]:
    """Groups consecutive sections into parts of at most _MAX_SECTIONS_PER_PART
    sections / _MAX_PART_CHARS characters (a single huge section is cut)."""
    parts, current, size = [], [], 0
    for block in report_section_blocks(report):
        if len(block) > _MAX_PART_CHARS:
            block = block[:_MAX_PART_CHARS] + "\n" + _labels(report)["section_cut"]
        if current and (len(current) >= _MAX_SECTIONS_PER_PART or size + len(block) > _MAX_PART_CHARS):
            parts.append("\n".join(current))
            current, size = [], 0
        current.append(block)
        size += len(block)
    if current:
        parts.append("\n".join(current))
    return parts


def summarize_part(report, part_text: str, index: int, total: int) -> str:
    t0 = time.perf_counter()
    logger.info("ai_request_start", fn="summarize_part", part=index, total=total, model=_MODEL)
    try:
        response = _complete(
            retries=4,
            temperature=0.2,
            reasoning_effort="low",
            messages=[
                {"role": "system", "content": _PART_SYSTEM_PROMPT if _language(report) == "uk"
                 else _prompt("part", _language(report))},
                {"role": "user", "content": f"{_report_header(report)}\n\n"
                                            f"{_labels(report)['part'].format(n=index, total=total)}\n{part_text}"},
            ],
        )
        logger.info(
            "ai_request_done",
            fn="summarize_part",
            part=index,
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
            total_tokens=response.usage.total_tokens if response.usage else None,
        )
        return _strip_markdown((response.choices[0].message.content or "").strip())
    except Exception:
        logger.error("ai_request_failed", fn="summarize_part", part=index, exc_info=True)
        raise


def condensed_report_context(report, summaries: list[str]) -> str:
    """What the conclusion model sees for a long report: header + section titles + part summaries."""
    L = _labels(report)
    titles = [
        f"{i + 1} {(s.get('title') or '').strip() or L['untitled']}"
        for i, s in enumerate(report.sections or [])
    ]
    body = "\n\n".join(f"{L['part_done'].format(n=i + 1)}\n{text}" for i, text in enumerate(summaries))
    return (
        f"{_report_header(report)}\n\n{L['sections']}\n" + "\n".join(titles)
        + f"\n\n{L['long']}\n\n" + body
    )


def _conclusion_stream(report_context: str, effort: str, language: str = "uk"):
    response = _complete(
        temperature=0.2,
        reasoning_effort=effort,
        messages=[
            {"role": "system", "content": _CONCLUSION_SYSTEM_PROMPT if language == "uk"
             else _prompt("conclusion", language)},
            {"role": "user", "content": report_context},
        ],
        stream=True,
    )
    for chunk in response:
        if not chunk.choices:
            continue
        text = _strip_markdown(chunk.choices[0].delta.content)
        if text:
            yield text


def stream_conclusion(report_context: str, language: str = "uk"):
    t0 = time.perf_counter()
    logger.info("ai_stream_start", fn="stream_conclusion", model=_MODEL, language=language)
    produced = False
    try:
        # With "high" reasoning a long input sometimes ends with no text at all;
        # in that case ask again with less reasoning instead of returning nothing
        for effort in ("high", "medium"):
            for text in _conclusion_stream(report_context, effort, language):
                produced = True
                yield text
            if produced:
                break
            logger.warning("ai_stream_empty", fn="stream_conclusion", effort=effort)
    except Exception:
        logger.error(
            "ai_stream_failed",
            fn="stream_conclusion",
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
            exc_info=True,
        )
        raise
    else:
        logger.info(
            "ai_stream_done",
            fn="stream_conclusion",
            produced=produced,
            elapsed_ms=round((time.perf_counter() - t0) * 1000),
        )
