"""A methodology read without the model, in a moment: the key settings (margins, font, spacing, indent,
page numbers, headings, blank lines) are found by rules; every other sentence that reads like a rule is
listed for the student to check. A result to start from when the model's daily limit is used up, or
when there is no time to wait.

The rules give answers of the same shape as the model's, so the profile is built, checked and shown by
methodology_import.assemble just the same."""
import re

from app.services.methodology_import import assemble
from app.services.methodology_text import RULE_WORDS, segments, set_aside

NUMBER = r"(\d+(?:[,.]\d+)?)"
# a sentence that may hold a requirement though it has no word of RULE_WORDS ("Нумерація ведеться …")
RULE_LIKE = re.compile(RULE_WORDS.pattern + r"|\b\w{3,}(ться|ються|яться|ється)\b|\b(бажано|можна|обов[’'ʼ]язков\w*|"
                       r"повинн\w*|мож\w*|не\s+допуска\w*|без\s+\w+)\b", re.I)
WORDS = {"один": 1, "одного": 1, "одному": 1, "одна": 1, "два": 2, "дві": 2, "двох": 2, "три": 3, "трьох": 3,
         "чотири": 4}


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def table_context(sentence: str) -> bool:
    return _context(sentence) == "table"


def _context(sentence: str) -> str:
    """What a size or a spacing in the sentence is about: the text, the tables, the code, page numbers."""
    low = sentence.lower()
    if re.search(r"таблиц", low):
        return "table"
    if re.search(r"лістинг|програмн\w* код|\bкод\w*\b", low):
        return "code"
    if re.search(r"номер\w* сторін|нумер\w* сторін", low):
        return "page"
    return "text"


def _margins(sentence: str) -> dict:
    low = sentence.lower()
    if not re.search(r"\bпол[яеіь]\w*\b|margin", low):
        return {}
    found = {}
    names = {"прав": "margin_right_mm", "лів": "margin_left_mm", "верхн": "margin_top_mm", "нижн": "margin_bottom_mm"}
    for m in re.finditer(r"\b(прав|лів|верхн|нижн)\w*(?:\s+поле)?\s*[–—:-]?\s*(?:не\s+менше\s*)?" + NUMBER +
                         r"\s*(мм|см)?", low):
        unit = m.group(3)
        if not unit:          # "верхнє – 2,5 та нижнє – 2 см": the unit said once, after the last
            later = re.search(r"\b(мм|см)\b", low[m.end():])
            unit = later.group(1) if later else ("см" if _num(m.group(2)) < 10 else "мм")
        value = _num(m.group(2)) * (10 if unit == "см" else 1)
        found[names[m.group(1)]] = round(value, 1)
    return found


def _sizes(sentence: str) -> dict:
    low = sentence.lower()
    m = (re.search(r"(?:кегл\w*|розмір\w*\s+шрифт\w*|шрифт\w*)[^.;\d]{0,40}?(\d{1,2})(?!\s*[,.]\d)(?:\s*(?:пт|pt))?\b", low)
         or re.search(r"\b(\d{1,2})\s*(?:-?\s*(?:им|й)\s*)?(?:кегл\w*|пт\b|pt\b)", low))
    if not m or not 8 <= int(m.group(1)) <= 16:
        return {}
    return {{"text": "font_pt", "table": "table_pt", "code": "code_pt", "page": "page_number_pt"}[_context(sentence)]:
            int(m.group(1))}


def _spacing(sentence: str) -> dict:
    low = sentence.lower()
    if "інтервал" not in low or _context(sentence) != "text":      # in tables: single, MLGR does it so
        return {}
    m = re.search(r"інтервал\w*[^.;\d]{0,20}?(\d(?:[,.]\d{1,2})?)\b", low)
    if m and 1 <= _num(m.group(1)) <= 2:
        return {"line_spacing": _num(m.group(1))}
    for word, value in (("полуторн", 1.5), ("одинарн", 1.0), ("подвійн", 2.0)):
        if word in low:
            return {"line_spacing": value}
    return {}


def _indent(sentence: str) -> dict:
    m = re.search(r"абзацн\w*\s+відступ\w*[^.;]*?" + NUMBER + r"\s*(см|мм)\b", sentence.lower())
    if not m:
        return {}
    value = _num(m.group(1)) / (10 if m.group(2) == "мм" else 1)
    return {"indent_cm": value} if 0.5 <= value <= 2.5 else {}


def _layout(sentence: str) -> dict:
    low = sentence.lower()
    found = {}
    if re.search(r"номер\w* сторін|сторінк\w*[^.]{0,30}(нумер|номер)", low):
        if re.search(r"прав\w*\s+верхн\w*\s+кут|верхн\w*\s+прав\w*\s+кут", low):
            found["page_number"] = "top-right"
        elif re.search(r"(внизу|нижн\w*)[^.]{0,40}(посередин|по центру|центр)|(посередин|по центру)[^.]{0,40}(внизу|нижн)",
                       low):
            found["page_number"] = "bottom-center"
    if re.search(r"перенос\w*\s+слів", low) and re.search(r"не\s+допуска|не\s+дозволя|заборон|без\s+перенос", low):
        found["hyphenation"] = False
    if re.search(r"вирівн\w*\s+(по|за)\s+ширин", low):
        found["justify"] = True
    if re.search(r"заголовк\w*[^.]{0,80}розділ", low) and re.search(r"великими\s+літер|прописними", low):
        found["h1_upper"] = True
        if re.search(r"по\s+центру|посередині|симетрично", low):
            found["h1_align"] = "center"
    if re.search(r"заголовк\w*\s+підрозділ", low) and re.search(r"з\s+абзацн\w*\s+відступ", low):
        found["sub_indent"] = True
    if re.search(r"(розділ|структурн\w*\s+частин)\w*[^.]{0,60}з\s+нової\s+сторінки", low):
        found["new_page_sections"] = True
    if re.search(r"(в|у)\s+межах\s+розділу", low) and re.search(r"нумер|номер", low):
        found["local_numbering"] = True
    if re.search(r"між\s+двома\s+заголовк", low) and re.search(r"як\s+у\s+тексті|не\s+залиша|без\s+порожн", low):
        found["tight_headings"] = True
    lines = re.search(r"відстань\s+між\s+заголовк\w*[^.]{0,80}?[–—-]?\s*(\d|" + "|".join(WORDS) + r")\s+рядк", low)
    if lines:
        n = int(lines.group(1)) if lines.group(1).isdigit() else WORDS[lines.group(1)]
        if "наступн" in low or "текст" in low:
            found["h1_space_after"] = n
            found["sub_space_after"] = n
        if "попередн" in low:
            found["sub_space_before"] = n
    if re.search(r"(вище|перед)\s+(та|і|й)\s+(нижче|після)\s+[^.]{0,40}(рисунк|таблиц|формул)", low) \
            and re.search(r"(вільн|порожн|пуст)\w*\s*\)?\s*рядк", low):
        found["spaced_blocks"] = True
    # «Таблиця 2.1» over the table: at the paragraph indent, or centred
    if re.search(r"(словом|слово|надпис\w*)\s+«таблиц", low):
        if re.search(r"з\s+абзацн\w*\s+відступ", low):
            found["table_caption_align"] = "indent"
        elif re.search(r"посередині|по\s+центру|симетрично", low):
            found["table_caption_align"] = "center"
    # the explanation under a formula begins with «де»: at the indent or not
    if re.search(r"«де»", low):
        if re.search(r"без\s+абзацн\w*\s+відступ", low):
            found["formula_where_indent"] = False
        elif re.search(r"з\s+абзацн\w*\s+відступ", low):
            found["formula_where_indent"] = True
    # every sheet is counted from the title page, but numbers are put from a later one
    if re.search(r"починаючи\s+з\s+титульн", low) and \
            re.search(r"номер\w*\s+сторін\w*[^.]{0,40}(лише|тільки)\s+з", low):
        found["numbers_from_body"] = True
    if re.search(r"перелік\w*\s+джерел\s+посилання", low) and re.search(r"заголов", low):     # its heading
        found["references_title"] = "references_course"
    # the title page and the task have no number, the next pages have (the РЕФЕРАТ of a thesis on)
    if re.search(r"титульн\w*\s+аркуш\w*\s+(та|і|й)\s+(аркуш\w*\s+)?завданн\w*[^.]{0,100}"
                 r"(номер\w*\s+не\s+(ставлять|проставляють)|не\s+ставлять\s+номер|без\s+номер)", low):
        found.update(numbers_from_body=True, numbers_start="abstract")
    # «усі структурні елементи до «Змісту» … включають до загальної нумерації»: ЗМІСТ is numbered
    if re.search(r"до\s+«?змісту»?[^.]{0,160}(включають|входять)\s+до\s+загальн\w*\s+нумерац", low):
        found.update(numbers_from_body=True, numbers_start="contents")
    # «слово «Додаток» … малими літерами з першої великої» (ДСТУ 3008:2015) or in capitals
    if re.search(r"слово\s+«додаток", low):
        if re.search(r"мал\w*\s+літер", low):
            found["appendix_upper"] = False
        elif re.search(r"велик\w*\s+літер", low) or "«ДОДАТОК" in sentence:
            found["appendix_upper"] = True
    # «ключові слова … за абеткою», or «… перед текстом реферату … за абеткою» (the key words of the sentence before)
    if re.search(r"(ключов\w*\s+сл[іо]\w*|перед\s+текстом\s+реферат\w*)[^.]{0,250}"
                 r"(за\s+абеткою|в\s+алфавітн\w*\s+порядк|абетков\w*\s+порядк)", low):
        found["keywords_sorted"] = True
    if re.search(r"(реферат|анотаці)\w*[^.]{0,120}(українською|державною)\s+(та|і|й)\s+англійською", low):
        found["abstract_english"] = True
    return found


# what MLGR always does, by the words of a rule (names of methodology_import.AUTO / ADDED): the model
# answers "manual" or "student" for some of them however it is asked. Only plain wordings: a rule
# taken for one MLGR does not do would tell the student it is done.
AUTO_RULES = [
    ("headings_plain", r"після\s+номер\w*\s+(розділ|підрозділ|пункт)\w*[^.]{0,20}крапк\w*\s+не\s+став"),
    ("keep_heading", r"(внизу|нижн\w*\s+частин\w*)\s+сторінки[^.]{0,80}(один|лише|тільки)\s+рядок"),
    ("pdf_appendix", r"(копі\w+\s+документа|документ\w*,?\s+(який|що)\s+ма\w+\s+самостійне\s+значення)"),
    ("appendix_heading", r"слово\s+«додаток[^»]*»[^.]{0,40}(посередині|по\s+центру|симетрично)|"
                         r"(посередині|по\s+центру|симетрично)[^.]{0,40}слово\s+«додаток|"
                         r"заголов\w*[^.]{0,40}на\s+наступному\s+рядку\s+під\s+словом\s+«додаток"),
    ("abbreviations_columns", r"скорочен\w*[^.]{0,80}(за\s+абеткою|абетков\w*\s+порядк)|"
                              r"абетков\w*\s+порядк\w*[^.]{0,40}скорочен"),
    ("figure_legend", r"пояснювальн\w*\s+дан\w*[^.]{0,40}під\s+рисунком|під\s+рисунком[^.]{0,40}пояснювальн\w*\s+дан"),
    ("figure_numbering", r"номер\w*\s+рисунка\s+склада\w*\s+з\s+номера\s+розділу"),
    ("table_continuation", r"«продовження\s+таблиці"),
    ("nested_lists", r"позиції\s+переліку[^.]{0,80}відступ\w*\s+відносно\s+попереднього"),
    ("references_list", r"перелік\w*\s+джерел[^.]{0,120}після\s+[^.]{0,30}«?висновк"),
    ("units_nbsp", r"нерозривн\w*\s+пробіл"),
    ("appendix_numbering", r"нумерувати\s+в\s+межах\s+кожного\s+додатка|перед\s+кожним\s+номером\s+вказують\s+літеру\s+додатка"),
    ("appendix_pages", r"додатк\w*\s+входять\s+до\s+(загальної|наскрізної)\s+нумерації"),
    ("formula_indices", r"індекс\w*[^.]{0,80}(однаков\w*\s+розмір|менш\w*\s+за)"),
    ("black_text", r"шрифт\w*\s+друку[^.]{0,80}(чітк|чорн)|щільність\s+тексту[^.]{0,30}однаков"),
    ("table_caption", r"слово\s+«таблиця»[^.]{0,60}(пишуть|друкують)|заголов\w*\s+таблиці[^.]{0,120}над\s+таблиц"),
    ("formula_layout", r"формул\w*\s+розміщують[^.]{0,80}посередині\s+рядка|"
                       r"номер\w*\s+формул\w*[^.]{0,60}праворуч[^.]{0,60}дужках|"
                       r"багаторядков\w*\s+формул[^.]{0,80}номер\w*[^.]{0,40}останн\w*\s+рядк"),
]


# what the text checker (services/text_check.py) finds, by the words of a rule. The model calls many
# other rules about numbers and words "checker" too: only these are checked.
CHECK_RULES = [
    r"позначен\w*\s+одиниц\w*[^.]{0,120}(крапк|проміж|пробіл)|(крапк|проміж|пробіл)\w*[^.]{0,80}позначен\w*\s+одиниц",
    r"(багатозначн|4-значн|чотиризначн)\w*[^.]{0,80}груп",
    r"десят\w*\s+дроб\w*[^.]{0,80}ком",
    r"математичн\w*\s+позначен\w*[^.]{0,80}(тільки|лише)\s+у\s+формулах",
    r"перед\s+переліком\s+ставлять\s+двокрапку",
    r"позиці\w*\s+переліку[^.]{0,40}з\s+малої\s+літери",
    r"^(?![^.]*таблиц)[^.]*заголовк\w*[^.]{0,60}крапк\w*\s+(в|у)\s+кінці\s+не\s+став",
    r"(рисунок|таблиц\w*)\s+(повин\w*|має|мають)\s+мати\s+(назву|заголов)",
    r"на\s+(всі|кожн\w*)\s+(ілюстрац|рисун|таблиц|формул)\w*[^.]{0,40}посилан",
    r"посиланн\w*[^.]{0,80}одноманітн",
    r"у\s+відповідних\s+місцях\s+тексту\s+мають\s+бути\s+посилання|посиланн\w*\s+в\s+тексті\s+на\s+джерела",
    r"в\s+порядку,?\s+в\s+якому\s+вони\s+вперше\s+згадуються",
    r"нумерують\s+(лише|тільки)\s+ті\s+формули[^.]{0,40}посилан",
]


def checked(sentence: str) -> bool:
    """Whether the text checker finds what this rule asks for."""
    low = sentence.lower()
    return any(re.search(rule, low) for rule in CHECK_RULES)


def auto_of(sentence: str) -> str | None:
    """The name of what MLGR does for this rule, by its words; None if no rule says so plainly."""
    low = sentence.lower()
    return next((name for name, rule in AUTO_RULES if re.search(rule, low)), None)


def settings_of(sentence: str) -> dict:
    """The profile settings one sentence gives, by rules; {} if none was recognised."""
    found = {}
    for part in (_margins, _sizes, _spacing, _indent, _layout):
        found.update(part(sentence))
    return found


def _is_heading(sentence: str) -> bool:
    letters = [c for c in sentence if c.isalpha()]
    return 4 <= len(letters) and len(sentence) <= 120 and all(c.isupper() for c in letters) \
        and not sentence.rstrip().endswith((",", ";", ":"))


def _language(text: str) -> str:
    sample = text[:20000].lower()
    cyrillic = len(re.findall(r"[а-яіїєґ]", sample))
    if cyrillic > len(sample) / 10:
        return "uk"
    if len(re.findall(r"\b(della|delle|che|sono|il|la)\b", sample)) > 20:
        return "it"
    return "sk" if len(re.findall(r"\b(je|sa|na|ktor\w+|alebo|práce)\b", sample)) > 20 else "en"


def read(text: str, title: str = "") -> tuple[dict, list[dict]]:
    """(profile as JSON, its source instructions) of a methodology, without the model."""
    sentences = segments(text)
    aside = set(set_aside(sentences))
    items = []
    for k, sentence in enumerate(sentences, 1):
        if k in aside:
            continue
        found = settings_of(sentence)
        if found:
            items.append({"s": [k], "type": "setting", "set": found})
        elif _is_heading(sentence):
            items.append({"s": [k], "type": "heading"})
        elif RULE_LIKE.search(sentence):
            items.append({"s": [k], "type": "unread"})
        else:
            items.append({"s": [k], "type": "none"})
    part = {"title": title, "language": _language(text), "items": items, "missing": [], "last_section": ""}
    profile, _ = assemble(sentences, [part])
    for instruction in profile["source"]["instructions"]:
        if instruction["status"] == "applied":
            instruction["how"] = f"{instruction['how']} Розпізнано без моделі — звірте з текстом; іншу вимогу цього речення, якщо вона є, виконайте самі."[:600]
    return profile, [part]
