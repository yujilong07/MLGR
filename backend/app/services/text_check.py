"""Text checker: the rules of a methodology about how the student's own text is written, which MLGR
cannot simply lay out — numbers and units, signs, lists, headings, references to figures, tables,
formulas and sources, and the order of the sources (ДСТУ 3008:2015 and the методички built on it).

check(report, images) reads the saved report the way the builders do (report_outline), so figure,
table and formula numbers are exactly the ones in the document, and returns what it found. Every
finding says where it is (Block.at: a section path with "#k" for its k-th block, or a field of the
report), shows the words around it and explains the rule; nothing is changed in the text.

The rules depend on the document's language: decimal comma, digit groups, signs in words and the
colon before a list are Ukrainian (ДСТУ) conventions; an English text keeps its decimal point."""
import re
from dataclasses import dataclass

from app.services import locale as doc_locale
from app.services.content import MAX_DEPTH, UNITS_LATIN, UNITS_UK, children, main_and_appendices, units_pattern
from app.services.report_outline import (
    Figure, Formula, Heading, References, Table, Text, iter_report_blocks, report_meta, text_lines,
)

# (key, title) in the order they are shown; a finding of a rule outside `rules` is never made
RULES = (
    ("headings", "Назви розділів і підрозділів"),
    ("captions", "Назви рисунків і таблиць"),
    ("units", "Одиниці після чисел"),
    ("numbers", "Запис чисел"),
    ("signs", "Знаки =, <, > у тексті"),
    ("lists", "Двокрапка перед переліком"),
    ("figure_refs", "Посилання на рисунки"),
    ("table_refs", "Посилання на таблиці"),
    ("formula_refs", "Посилання на формули"),
    ("ref_style", "Однаковий запис посилань"),
    ("source_refs", "Посилання на джерела"),
    ("source_order", "Порядок джерел"),
)
MAX_PER_RULE = 40          # a text with hundreds of «45%» needs no hundreds of rows

SIGN_WORDS = {"=": "дорівнює", "<": "менше", ">": "більше", "≈": "приблизно", "≤": "не більше",
              "≥": "не менше", "≠": "не дорівнює"}

# references in the text: a full word, a short one, a number or several («рисунки 2.1–2.3, 2.5»)
_REF_WORDS = {
    "uk": {"figure": (r"рисун\w*", r"рис\."), "table": (r"таблиц\w*", r"табл\."), "formula": (r"формул\w*", None)},
    "en": {"figure": (r"figures?", r"figs?\."), "table": (r"tables?", r"tab\."),
           "formula": (r"(?:formulas?|equations?)", r"eqs?\.")},
    "it": {"figure": (r"figur[ae]", r"figg?\."), "table": (r"tabell[ae]", r"tabb?\."),
           "formula": (r"(?:formul[ae]|equazion[ei])", r"eq\.")},
    # obrázok, obrázku, obrázky…; tabuľka, tabuliek…; vzorec, vzorca…, rovnica, rovníc…
    "sk": {"figure": (r"obráz(?:ok|k\w*)", r"obr\."), "table": (r"tabu(?:ľ\w*|liek)", r"tab\."),
           "formula": (r"(?:vzor(?:ec|c\w*)|rovn(?:ic\w*|íc))", None)},
}
# the full and the short word, as the reference-style message names them
_STYLE_WORDS = {
    "uk": {"figure": ("рисунок", "рис."), "table": ("таблиця", "табл.")},
    "en": {"figure": ("Figure", "Fig."), "table": ("Table", "Tab.")},
    "it": {"figure": ("figura", "fig."), "table": ("tabella", "tab.")},
    "sk": {"figure": ("obrázok", "obr."), "table": ("tabuľka", "tab.")},
}
_NUM = r"(?:[A-ZА-ЯҐЄІЇ]\.)?\d+(?:\.\d+)*"
_JOIN = r"(?:\s*[–—-]\s*|\s*,\s*(?:(?:та|і|й|and|e|a)\s+)?|\s+(?:та|і|й|and|e|ed|a)\s+)"
_SEQ = rf"{_NUM}(?:{_JOIN}{_NUM})*"

# masked before checking: inline formulas ($...$ are formulas, where signs and points belong), links
_MASK = re.compile(r"(?<!\\)\$.+?(?<!\\)\$|https?://\S+|www\.\S+|\S+@\S+\.\w+")

_DIGITS = r"\d+(?:[.,]\d+)?"
_NOT_BEFORE = r"(?<![\w.,:/\-+№])"
# a number written in some code: standards, document numbers, phones, accounts
_CODE_BEFORE = re.compile(r"(?:ДСТУ|ГОСТ|ISO|IEC|EN|DIN|IEEE|ISBN|ISSN|DOI|УДК|UDC|ЄДРПОУ|ІПН|IBAN|№|N|код\w*|"
                          r"тел\.?|телефон\w*|рахун\w*|артикул\w*|patent\w*|патент\w*)[\s:.]*$", re.I)
# «у підрозділі 2.3», «рисунок 1.2», «Python 3.11»: a number, not a fraction
_STRUCTURE_BEFORE = re.compile(r"(?<!\w)(?:рис\w*|табл\w*|формул\w*|розд\w*|підрозд\w*|пункт\w*|підпункт\w*|п|пп|"
                               r"додат\w*|верс\w*|глав\w*|section\w*|chapter\w*|fig\w*|tab\w*|eq\w*|sezion\w*|"
                               r"capitol\w*|version\w*|ver|v|obr\w*|kapitol\w*|podkapitol\w*|čas[tť]\w*|"
                               r"podčas[tť]\w*|príloh\w*|vzor\w*|rovnic\w*|verzi\w*)\.?\s*(?:№\s*)?\(?$", re.I)
# a name before a number in Latin letters: «Python 3.10» in Cyrillic text; in Latin-script text only
# a capitalised one, so that «hodnota 0.75» is still found
_NAME_BEFORE = {"uk": re.compile(r"[A-Za-z][\w+#-]*\s+$"), "": re.compile(r"(?<!\w)[A-Z][\w+#-]*\s+$")}
# the caption an uploaded image gets (routes/upload.py) until the student writes one
_PLACEHOLDER_CAPTION = re.compile(r"^Зображення [\d.]+$")
_LIST_ITEM = re.compile(r"^(?:[–—\-•·]\s|[а-яіїєґa-z]\)\s|\d{1,2}\)\s)\s*")


@dataclass
class Finding:
    rule: str
    message: str
    at: str
    excerpt: str = ""
    mark: tuple = (0, 0)       # the part of the excerpt it is about

    def out(self) -> dict:
        return {"rule": self.rule, "message": self.message, "at": self.at, "excerpt": self.excerpt,
                "mark": list(self.mark)}


def _excerpt(line: str, start: int, end: int, around: int = 40) -> tuple[str, tuple]:
    left = max(0, start - around)
    right = min(len(line), end + around)
    if left > 0:                              # start at a word
        space = line.find(" ", left, start)
        left = space + 1 if space != -1 else left
    if right < len(line):
        space = line.rfind(" ", end, right)
        right = space if space != -1 else right
    head = "…" if left > 0 else ""
    tail = "…" if right < len(line) else ""
    text = head + line[left:right] + tail
    return text, (len(head) + start - left, len(head) + end - left)


def _masked(line: str) -> str:
    """The line with formulas and links blanked out, the same length (positions stay)."""
    return _MASK.sub(lambda m: "\x00" * len(m.group(0)), line)


def _expand(numbers: str) -> list[str]:
    """«2.1–2.3, 2.5» -> ["2.1", "2.2", "2.3", "2.5"]; «1–3» -> ["1", "2", "3"]."""
    out, previous, dash = [], None, False
    for m in re.finditer(rf"({_NUM})|([–—-])", numbers):
        if m.group(2):
            dash = previous is not None
            continue
        current = m.group(1)
        if dash and previous:
            prefix, _, first = previous.rpartition(".")
            last_prefix, _, last = current.rpartition(".")
            if (last_prefix in ("", prefix)) and first.isdigit() and last.isdigit() and 0 < int(last) - int(first) <= 50:
                head = f"{prefix}." if prefix else ""
                out += [f"{head}{k}" for k in range(int(first) + 1, int(last) + 1)]
                previous, dash = current, False
                continue
        out.append(current)
        previous, dash = current, False
    return out


class _Checker:
    def __init__(self, report, images):
        self.report = report
        self.loc = doc_locale.of_report(report)
        self.lang = self.loc.language
        self.kind = getattr(report, "kind", "lab") or "lab"
        self.blocks = list(iter_report_blocks(report, images))
        self.findings: list[Finding] = []
        uk = self.lang == "uk"
        self.rules = ["headings", "captions", "units"]
        if self.lang in ("uk", "it", "sk"):          # decimal comma, digits grouped by spaces
            self.rules.append("numbers")
        if uk:
            self.rules += ["signs", "lists"]
        if self.kind != "lab":       # a lab report's screenshots and listings speak for themselves
            self.rules += ["figure_refs", "table_refs", "formula_refs"]
        self.rules.append("ref_style")
        self.sources = next((b.items for b in self.blocks if isinstance(b, References)), [])
        if self.sources:
            self.rules.append("source_refs")
            if self.loc.standard == "dstu":      # numbered by first mention (an APA-like list is not)
                self.rules.append("source_order")
        # «5кг», «45%» (Ukrainian: «45 %»), «20°С»; never «30°» (an angle). Left out: what is often no
        # unit right after a number — «1990s», «5А» (a school class), «4N»
        units = [u for u in (UNITS_UK + UNITS_LATIN if uk else UNITS_LATIN) if u not in ("s", "t", "l", "A", "N")]
        self.unit_glued = re.compile(rf"{_NOT_BEFORE}({_DIGITS})({'%|‰|' if uk else ''}{units_pattern(units)})")
        self.degree_glued = re.compile(rf"{_NOT_BEFORE}({_DIGITS})(°\s*[СCF])(?!\w)")
        # «5 кг. маси»: a dot after a unit inside a sentence («26 с.» — сторінок — and «тис.» keep theirs)
        dotted = [u for u in UNITS_UK if len(u) > 1 and u != "тис"] + ["м", "л"]
        self.unit_dot = re.compile(rf"{_NOT_BEFORE}{_DIGITS}\s?({units_pattern(dotted, word_end=False)})\."
                                   r"(?=\s+[а-яіїєґ]|\s*[,;:)])")

    def add(self, rule, message, at, line="", start=0, end=0):
        if rule not in self.rules:
            return
        if sum(1 for f in self.findings if f.rule == rule) >= MAX_PER_RULE:
            return
        excerpt, mark = _excerpt(line, start, end) if line else ("", (0, 0))
        self.findings.append(Finding(rule, message, at, excerpt, mark))

    # ── the text, line by line ──
    def lines(self):
        """(at, line, what) of all the student's text in document order; what: text / table / caption."""
        for block in self.blocks:
            if isinstance(block, Text):
                for line in text_lines(block.text):
                    yield block.at, line, "text"
            elif isinstance(block, Table):
                if block.caption:
                    yield block.at, block.caption, "caption"
                for row in block.rows:
                    for cell in row:
                        for line in text_lines(cell):
                            yield block.at, line, "table"
            elif isinstance(block, Figure) and not block.full_page:
                for line in text_lines(block.legend):
                    yield block.at, line, "caption"
                if (block.caption or "").strip():
                    yield block.at, block.caption.strip(), "caption"
        if self.kind == "thesis":
            for line in text_lines(report_meta(self.report).get("abstract")):
                yield "abstract", line, "abstract"

    # ── numbers, units, signs ──
    def numbers_and_units(self, at, line, what):
        plain = _masked(line)
        for m in self.unit_glued.finditer(plain):
            self.add("units", f"Між числом і позначенням одиниці потрібен пробіл: «{m.group(1)} {m.group(2)}».",
                     at, line, m.start(), m.end())
        for m in self.degree_glued.finditer(plain):
            self.add("units", f"Між числом і позначенням одиниці потрібен пробіл: «{m.group(1)} °{m.group(2)[-1]}».",
                     at, line, m.start(), m.end())
        if self.lang == "uk":
            for m in self.unit_dot.finditer(plain):
                self.add("units", f"Після позначення одиниці крапку не ставлять: «{m.group(1)}».", at, line,
                         m.start(), m.end())
        if self.lang == "uk":
            for m in re.finditer(rf"{_NOT_BEFORE}(\d{{5,}})(?![\w:/\-])|{_NOT_BEFORE}(\d{{4}})(?=\s?{units_pattern(UNITS_UK)})",
                                 plain):
                if _CODE_BEFORE.search(plain[max(0, m.start() - 16):m.start()]):
                    continue
                digits = m.group(1) or m.group(2)
                grouped = f"{int(digits):,}".replace(",", " ") if not digits.startswith("0") else digits
                if grouped != digits:
                    self.add("numbers", f"Числа з чотирьох і більше цифр ділять пробілами на групи по три: «{grouped}».",
                             at, line, m.start(), m.end())
        if self.lang in ("uk", "it", "sk"):
            for m in re.finditer(r"(?<![\w.,/\-])(\d+)\.(\d+)(?![\w]|\.\d)", plain):
                before = plain[max(0, m.start() - 24):m.start()]
                name = _NAME_BEFORE["uk" if self.lang == "uk" else ""]
                if _STRUCTURE_BEFORE.search(before) or name.search(before) or m.group(0) in self.structure_numbers:
                    continue
                if before.endswith("(") and plain[m.end():m.end() + 1] == ")":      # «(1.3)»: a formula
                    continue
                self.add("numbers", f"Десятковий дріб пишуть з комою: «{m.group(1)},{m.group(2)}». "
                         "Якщо це номер (розділу, версії), пропустіть.", at, line, m.start(), m.end())
        if self.lang == "uk" and what == "text":
            for m in re.finditer(r"[=<>≈≤≥≠]", plain):
                near = plain[max(0, m.start() - 1):m.end() + 1]
                if re.search(r"[=<>!+\-*/:|&]{2}", near.replace(" ", "")) and m.group(0) in "=<>":
                    continue                       # ->, =>, ==, <= : code, an arrow
                if re.fullmatch(r"<\/?[A-Za-z][^<>]*>", plain[m.start():plain.find(">", m.start()) + 1] or ""):
                    continue                       # <div>
                if m.group(0) == ">" and re.search(r"[A-ZА-ЯІЇЄҐ][\w.]*\s*$", plain[:m.start()]) \
                        and re.match(r"\s*[A-ZА-ЯІЇЄҐ]", plain[m.end():]):
                    continue                       # «Файл > Зберегти»: a menu path
                if not re.search(r"[\w)]\s*$", plain[max(0, m.start() - 3):m.start()]) or \
                        not re.match(r"\s*[\w(−-]", plain[m.end():m.end() + 3]):
                    continue
                sign = m.group(0)
                self.add("signs", f"Знак «{sign}» у тексті пишуть словом («{SIGN_WORDS[sign]}») "
                         "або ставлять у формулу $…$.", at, line, m.start(), m.end())

    # ── lists: a colon before them ──
    def lists(self):
        previous, previous_at = None, None
        for block in self.blocks:
            if not isinstance(block, Text):
                previous = None
                continue
            section = block.at.split("#")[0]
            if section != previous_at:
                previous = None
            for line in text_lines(block.text):
                item = _LIST_ITEM.match(line)
                if item and previous is not None and not previous[1] and not previous[0].rstrip().endswith(":"):
                    self.add("lists", "Перед переліком ставлять двокрапку.", block.at, previous[0],
                             max(0, len(previous[0]) - 1), len(previous[0]))
                if item:
                    # «– Швидкість;»: an item starts with a small letter (not an abbreviation or a name in Latin)
                    word = re.match(r"\w+", line[item.end():])
                    if word and word.group(0)[0].isupper() and re.match(r"[А-ЯІЇЄҐ]", word.group(0)) \
                            and not any(ch.isupper() for ch in word.group(0)[1:]):
                        start = item.end()
                        self.add("lists", "Позицію переліку починають з малої літери (якщо це не власна назва).",
                                 block.at, line, start, start + 1)
                previous = (line, bool(item))
            previous_at = section

    # ── headings ──
    def headings(self):
        main, appendices = main_and_appendices(self.report.sections)

        def walk(item, path, depth):
            title = (item.get("title") or "").strip()
            if title:
                self.heading(title, path)
            for k, sub in enumerate(children(item) if depth < MAX_DEPTH else []):
                walk(sub, f"{path}.{k}", depth + 1)
        for idx, section in main + appendices:
            walk(section, str(idx), 1)

    def heading(self, title, at):
        if title.endswith(".") and not title.endswith("..") and not re.search(r"\b(?:ін|тощо|т\.\s?п|etc)\.$", title):
            self.add("headings", "У кінці назви крапку не ставлять.", at, title, len(title) - 1, len(title))
        letters = [ch for ch in title if ch.isalpha()]
        words = [w for w in re.findall(r"\w+", title) if len(w) > 1]
        if len(letters) >= 8 and len(words) >= 2 and all(ch.isupper() for ch in letters):
            self.add("headings", "Назву написано великими літерами — пишіть звичайно, з великої лише першу "
                     "(де треба, MLGR сам зробить великі).", at, title, 0, len(title))
        elif letters and title[0].isalpha() and title[0].islower():
            first = re.match(r"\w+", title).group(0)
            if not any(ch.isupper() for ch in first[1:]):          # «iOS», «eBay» stay as they are
                self.add("headings", "Назва має починатися з великої літери.", at, title, 0, len(first))

    # ── captions ──
    def captions(self):
        for block in self.blocks:
            figure = isinstance(block, Figure) and not block.full_page
            caption = (block.caption or "").strip() if figure else ""
            if figure and (not caption or _PLACEHOLDER_CAPTION.match(caption)):
                self.add("captions", f"Рисунок {block.number} без назви — допишіть її під рисунком.", block.at)
            elif isinstance(block, Table) and not block.caption:
                self.add("captions", f"Таблиця {block.number} без назви — допишіть її над таблицею.", block.at)

    # ── references to figures, tables, formulas ──
    def references(self, text_lines_):
        words = _REF_WORDS.get(self.lang, _REF_WORDS["uk"])
        cited = {"figure": set(), "table": set(), "formula": set()}
        styles = {"figure": {}, "table": {}}
        for at, line, _ in text_lines_:
            plain = _masked(line)
            for kind, (full, short) in words.items():
                pattern = full + (f"|{short}" if short else "")
                for m in re.finditer(rf"(?<!\w)({pattern})\s*(?:№\s*)?\(?({_SEQ})", plain, re.I):
                    cited[kind].update(_expand(m.group(2)))
                    if kind in styles:
                        style = "short" if short and re.fullmatch(short, m.group(1), re.I) else "full"
                        styles[kind].setdefault(style, (at, line, m.start(), m.start() + len(m.group(1))))
            for m in re.finditer(rf"\(({_NUM})\)", plain):          # «з (1.2) випливає»
                cited["formula"].add(m.group(1))
        for block in self.blocks:
            if isinstance(block, Figure) and block.number and block.number not in cited["figure"]:
                self.add("figure_refs", f"На рисунок {block.number} немає посилання в тексті.", block.at)
            elif isinstance(block, Table) and block.number not in cited["table"]:
                self.add("table_refs", f"На таблицю {block.number} немає посилання в тексті.", block.at)
            elif isinstance(block, Formula) and block.number and block.number not in cited["formula"]:
                self.add("formula_refs", f"На формулу ({block.number}) немає посилання в тексті.", block.at)
        for kind, found in styles.items():
            if len(found) == 2:
                at, line, start, end = found["short"]
                full_word, short_word = _STYLE_WORDS.get(self.lang, _STYLE_WORDS["en"])[kind]
                what = "рисунки" if kind == "figure" else "таблиці"
                self.add("ref_style", f"Посилання на {what} записано і повністю («{full_word}»), і скорочено "
                         f"(«{short_word}») — оберіть один варіант.", at, line, start, end)

    # ── sources: [n] in the text ──
    def sources_cited(self, text_lines_):
        total = len(self.sources)
        first_seen: dict[int, tuple] = {}
        for at, line, what in text_lines_:
            if what == "abstract":
                continue
            plain = _masked(line)
            for m in re.finditer(r"\[([^\[\]\n]{1,100})\]", plain):
                numbers = []
                for part in m.group(1).split(";"):
                    head = re.match(r"\s*(\d+(?:\s*[–—-]\s*\d+)?(?:\s*,\s*\d+(?:\s*[–—-]\s*\d+)?)*)\s*(?:$|,\s*\D)", part)
                    if not head:
                        break
                    for piece in re.split(r"\s*,\s*", head.group(1).strip()):
                        ends = [int(x) for x in re.split(r"\s*[–—-]\s*", piece)]
                        numbers += list(range(ends[0], ends[-1] + 1)) if len(ends) == 2 and 0 < ends[1] - ends[0] <= 50 \
                            else ends
                if not numbers or 0 in numbers:          # «[0, 1]»: an interval, not a reference
                    continue
                for n in numbers:
                    if n > total:
                        self.add("source_refs", f"Посилання [{n}] — такого джерела в переліку немає.", at, line,
                                 m.start(), m.end())
                    elif n not in first_seen:
                        first_seen[n] = (at, line, m.start(), m.end())
        for n in range(1, total + 1):
            if n not in first_seen:
                self.add("source_refs", f"На джерело {n} немає посилання в тексті.", f"bibliography#{n - 1}",
                         self.sources[n - 1], 0, 0)
        order = list(first_seen)
        expected = sorted(order)
        for seen, wanted in zip(order, expected):
            if seen != wanted:
                at, line, start, end = first_seen[seen]
                self.add("source_order", f"Джерела мають іти в порядку першого посилання: [{seen}] згадано "
                         f"в тексті раніше за [{wanted}].", at, line, start, end)
                break

    def run(self) -> list[Finding]:
        self.structure_numbers = {b.number for b in self.blocks if isinstance(b, (Figure, Table, Formula)) and b.number}
        self.structure_numbers |= {h.text.split(" ", 1)[0] for h in self.blocks if isinstance(h, Heading)}
        text = list(self.lines())
        self.headings()
        self.captions()
        for at, line, what in text:
            self.numbers_and_units(at, line, what)
        self.lists()
        self.references(text)
        if self.sources:
            self.sources_cited(text)
        order = {key: n for n, (key, _) in enumerate(RULES)}
        return sorted(self.findings, key=lambda f: order[f.rule])


def check(report, images=None) -> dict:
    checker = _Checker(report, images)
    findings = checker.run()
    titles = dict(RULES)
    return {
        "rules": [{"key": key, "title": titles[key], "count": sum(1 for f in findings if f.rule == key)}
                  for key, _ in RULES if key in checker.rules],
        "issues": [f.out() for f in findings],
    }
