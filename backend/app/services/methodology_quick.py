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
    if re.search(r"номер\w* сторін|сторінк\w*[^.]{0,30}нумер", low):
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
    return found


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
    return "it" if len(re.findall(r"\b(della|delle|che|sono|il|la)\b", sample)) > 20 else "en"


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
