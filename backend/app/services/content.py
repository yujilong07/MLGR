"""Content of a section / subsection as an ordered list of blocks:

    {"type": "text",    "text": "...one paragraph per line, inline formulas as $...$"}
    {"type": "code",    "code": "...", "language": "python"}
    {"type": "formula", "latex": "E = mc^2"}        "numbered": false — a formula without a number
    {"type": "table",   "caption": "...", "rows": [["Заголовок", ...], ["1", ...]], "header": 1}

Sections nest four levels deep (розділ -> підрозділ -> пункт -> підпункт: 1, 1.1, 1.1.1, 1.1.1.1).
A top-level section with "appendix": true is an appendix (ДОДАТОК А, Б, ...).

Older reports store one "text" and one "code" field per section instead; item_blocks()
reads both shapes, so everything downstream only deals with blocks."""
import re

BLOCK_TYPES = ("text", "code", "formula", "table")

# ДСТУ 3008:2015: appendices use the Ukrainian alphabet without Ґ, Є, З, І, Ї, Й, О, Ч, Ь
APPENDIX_LETTERS = "АБВГДЕЖИКЛМНПРСТУФХЦШЩЮЯ"
MAX_DEPTH = 4                 # 1.1.1.1 — a підпункт (ДСТУ 3008:2015); not in ЗМІСТ
TOC_DEPTH = 3

# $...$ — an inline formula; \$ is a literal dollar sign
_INLINE_MATH = re.compile(r"(?<!\\)\$(.+?)(?<!\\)\$")


def item_blocks(item: dict) -> list[dict]:
    blocks = item.get("blocks")
    if isinstance(blocks, list):
        return [b for b in blocks if isinstance(b, dict) and b.get("type") in BLOCK_TYPES]
    legacy = []
    if (item.get("text") or "").strip():
        legacy.append({"type": "text", "text": item["text"]})
    if (item.get("code") or "").strip():
        legacy.append({"type": "code", "code": item["code"], "language": item.get("language") or "python"})
    return legacy


def formula_numbered(block: dict) -> bool:
    """Formulas are numbered unless the student switched the number off (methodology: only the
    formulas referred to in the text are numbered)."""
    return block.get("numbered", True) is not False


# A formula of several lines: rows split at \\, a row's parts at & (aligned: the first part
# right-aligned, the rest after the alignment point). Its number stands at the level of the last
# row (methodology: «у багаторядкових — на рівні останнього рядка»), so the builders draw the rows
# themselves. Mirrored in frontend/app.js (formulaRows).
_ROWS_ENV = re.compile(r"\\begin\{(aligned|gathered|split|align\*?|gather\*?|multline\*?|eqnarray\*?)\}"
                       r"(?:\[[^\]]*\])?(.*)\\end\{\1\}", re.S)
_ENV_MARK = re.compile(r"\\(begin|end)\{[^{}]*\}")


def _split_top(text: str, sep: str) -> list[str]:
    """text split at sep ("\\\\" or "&") outside braces and inner environments (cases, matrix…)."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        env = _ENV_MARK.match(text, i)
        if env:
            depth += 1 if env.group(1) == "begin" else -1
            i = env.end()
        elif text.startswith("\\\\", i):
            i += 2
            if sep == "\\\\" and depth == 0:
                parts.append(text[start:i - 2])
                space = re.match(r"\s*\[[^\]]*\]", text[i:])          # \\[4pt]
                i = start = i + (space.end() if space else 0)
        elif text[i] == "\\":
            i += 2                                                    # \& \{ \} and commands
        else:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            elif text[i] == "&" and sep == "&" and depth == 0:
                parts.append(text[start:i])
                start = i + 1
            i += 1
    parts.append(text[start:])
    return parts


def formula_rows(latex: str) -> list[list[str]] | None:
    """[[left, right], …] (aligned) or [[row], …]; None for a formula of one line."""
    text = (latex or "").strip()
    env = _ROWS_ENV.fullmatch(text)
    rows = [row.strip() for row in _split_top(env.group(2) if env else text, "\\\\")]
    rows = [row for row in rows if row]
    if len(rows) < 2:
        return None
    cells = [[cell.strip() for cell in _split_top(row, "&")] for row in rows]
    if all(len(row) == 1 for row in cells):
        return cells
    # the parts after the first & run on after the alignment point: further pairs (alignat) a \quad apart
    def rest(parts):
        return "".join((r" \quad " if k % 2 else " ") + part if k else part for k, part in enumerate(parts))
    return [[row[0], rest(row[1:])] if len(row) > 1 else ["", row[0]] for row in cells]


def block_is_empty(block: dict) -> bool:
    if block["type"] == "table":
        return not any((c or "").strip() for row in table_rows(block) for c in row)
    key = {"text": "text", "code": "code", "formula": "latex"}[block["type"]]
    return not (block.get(key) or "").strip()


def table_rows(block: dict) -> list[list[str]]:
    """Rows padded to the same number of columns; fully empty trailing rows dropped."""
    rows = [[str(c if c is not None else "") for c in row] for row in (block.get("rows") or []) if isinstance(row, list)]
    while rows and not any(c.strip() for c in rows[-1]):
        rows.pop()
    width = max((len(r) for r in rows), default=0)
    return [r + [""] * (width - len(r)) for r in rows]


def table_header_rows(block: dict, rows: list) -> int:
    try:
        n = int(block.get("header", 1))
    except (TypeError, ValueError):
        n = 1
    return max(0, min(n, len(rows)))


def main_and_appendices(sections) -> tuple[list, list]:
    """[(index, section)] of the numbered sections and of the appendices; indexes are the
    positions in report.sections, which image section_paths refer to."""
    main, apps = [], []
    for idx, s in enumerate(sections or []):
        (apps if s.get("appendix") else main).append((idx, s))
    return main, apps


def children(item: dict) -> list:
    return [c for c in (item.get("subsections") or []) if isinstance(c, dict)]


def split_inline(text: str) -> list[tuple[str, str]]:
    """[("text", "Маса "), ("math", "m"), ("text", " тіла")] — for one paragraph."""
    parts, pos = [], 0
    for m in _INLINE_MATH.finditer(text):
        if m.start() > pos:
            parts.append(("text", text[pos:m.start()]))
        parts.append(("math", m.group(1).strip()))
        pos = m.end()
    if pos < len(text):
        parts.append(("text", text[pos:]))
    return [(kind, value.replace("\\$", "$") if kind == "text" else value) for kind, value in parts]


def strip_inline_math(text: str) -> str:
    """Plain text for the AI prompt: keeps the LaTeX of inline formulas readable."""
    return _INLINE_MATH.sub(lambda m: m.group(1), text or "").replace("\\$", "$")


# ── units after numbers (ДСТУ 3008:2015, the методичка: «20 °С», «45 %», «760 мм») ──────────
# Unit symbols that follow a number. Between the number and the unit there is a no-break space;
# the builders put one in (bind_units), and the text checker finds a number written right against
# its unit («45%», «5кг»).
UNITS_UK = ("мм см дм км мкм нм мг г кг т ц л мл мс с хв год Вт кВт МВт ГВт мВ кВ мА Гц кГц МГц ГГц "
            "Па кПа МПа ГПа Дж кДж МДж Н кН Ом кОм МОм КБ МБ ГБ ТБ Кб Мб Гб Кбіт Мбіт Гбіт біт байт "
            "грн коп тис млн млрд дол").split()
UNITS_LATIN = ("mm cm dm km µm nm mg g kg t l ml ms s min h W kW MW GW mV kV V mA A Hz kHz MHz GHz "
               "Pa kPa MPa GPa J kJ MJ N kN Ω kΩ MΩ KB MB GB TB kB Kb Mb Gb kbit Mbit Gbit bit").split()


def units_pattern(units, word_end: bool = True) -> str:
    """Alternation of unit symbols, the longest first; word_end: and the word ends there."""
    alternation = "(?:" + "|".join(re.escape(u) for u in sorted(set(units), key=len, reverse=True)) + ")"
    return alternation + r"(?!\w)" if word_end else alternation


# «%», «‰» and «°С» take the space too; an angle («30°») does not
_BIND = re.compile(rf"(?<=\d) (?=%|‰|°\s?[СCF](?!\w)|{units_pattern(UNITS_UK + UNITS_LATIN)})")


def bind_units(text: str) -> str:
    """«20 кг» -> «20 кг»: a number never stays at the end of a line without its unit."""
    return _BIND.sub(" ", text) if text else text


# ── lists (ДСТУ 3008:2015, the методичка 9.3–9.4) ──────────────────────────────
# A list item is a line of its own starting with «а)», «1)» or «–». In a complex list «а)» is the
# first level, «1)» the second and «–» the third; each level starts one paragraph indent further
# than the one above it. A list of one kind of marks has one level.
_LIST_KINDS = (("letter", re.compile(r"^[а-яіїєґa-z]\)\s")), ("number", re.compile(r"^\d{1,2}[.)]\s")),
               ("dash", re.compile(r"^[–—\-•·]\s")))


def _list_kind(line: str):
    return next((kind for kind, pattern in _LIST_KINDS if pattern.match(line)), None)


def list_levels(lines) -> list[int]:
    """For each line: 0 — not a list item; 1, 2, 3 — the level of the item in its list."""
    order = [kind for kind, _ in _LIST_KINDS]
    kinds = [_list_kind(line) for line in lines]
    levels = [0] * len(lines)
    start = 0
    while start < len(lines):
        if kinds[start] is None:
            start += 1
            continue
        end = start
        while end < len(lines) and kinds[end] is not None:
            end += 1
        present = sorted(set(kinds[start:end]), key=order.index)
        for k in range(start, end):
            levels[k] = present.index(kinds[k]) + 1
        start = end
    return levels


def extra_indents(lines) -> list[int]:
    """How many paragraph indents a line starts further than a paragraph: a nested list item's level - 1."""
    return [max(level - 1, 0) for level in list_levels(lines)]


# ── abbreviations (ДСТУ 3008:2015, the методичка 12.2) ────────────────────────────
# A column in alphabetical order: Ukrainian abbreviations first, then those in other languages;
# on the left the abbreviation, on the right what it stands for.
_UK_ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"
_SPLIT = re.compile(r"\s+[–—-]\s+|\s*[–—]\s*|\s+=\s+")


def _alphabet_key(text: str):
    word = text.casefold()
    first = next((ch for ch in word if ch.isalpha()), "")
    group = 0 if first in _UK_ALPHABET else 1 if "a" <= first <= "z" else 2
    return group, [(_UK_ALPHABET.index(ch) if ch in _UK_ALPHABET else 100 + ord(ch)) for ch in word]


def abbreviation_rows(text: str) -> list[tuple[str, str]]:
    """«КП – курсовий проєкт» lines -> [("КП", "курсовий проєкт"), ...], sorted."""
    rows = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        parts = _SPLIT.split(line, maxsplit=1)
        rows.append((parts[0].strip(), parts[1].strip()) if len(parts) == 2 else (line, ""))
    return sorted(rows, key=lambda row: _alphabet_key(row[0]))
