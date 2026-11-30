"""Language and formatting standard of a document.

language — what the document is written in: headings, captions, title page words, AI text.
standard — how it is laid out: font, spacing, margins, heading style, captions, title page.

They are chosen separately (an English-taught programme at a Ukrainian university writes in
English but formats by ДСТУ); a new report takes the standard that goes with its language.

    dstu  ДСТУ 3008:2015 (Ukraine): Times New Roman 14, 1.5 spacing, margins 30/20/20/20 mm,
          headings in capitals, «Рисунок 1 – Назва».
    it    Italian university conventions (there is no national standard): Times New Roman 12,
          1.5 spacing, 2.5 cm margins, «Figura 1: Titolo», page numbers at the bottom.
    intl  International, APA-like: Times New Roman 12, double spacing, 1 inch margins,
          «Figure 1. Title», left-aligned text.

The builders read the current locale with current(); build_scope() sets it for one build
(builds run in parallel threads, hence a context variable rather than a global)."""
import contextvars
from contextlib import contextmanager
from dataclasses import dataclass

LANGUAGES = ("uk", "en", "it")
STANDARDS = ("dstu", "it", "intl")
DEFAULT_STANDARD = {"uk": "dstu", "en": "intl", "it": "it"}

LATIN_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

TEXT = {
    "uk": {
        "goal": "Мета роботи", "introduction": "Вступ", "conclusions": "Висновки", "contents": "Зміст",
        "references": "Перелік посилань", "references_course": "Перелік джерел посилання",
        "abbreviations": "Скорочення та умовні познаки", "appendix": "Додаток",
        "figure": "Рисунок", "table": "Таблиця", "listing": "Лістинг",
        "section": "Розділ", "subsection": "Підрозділ", "item": "Пункт", "untitled": "Без назви",
        # ДСТУ 3008:2015: the Ukrainian alphabet without Ґ, Є, З, І, Ї, Й, О, Ч, Ь
        "appendix_letters": "АБВГДЕЖИКЛМНПРСТУФХЦШЩЮЯ",
        "language_name": "українська",
    },
    "en": {
        "goal": "Aim", "introduction": "Introduction", "conclusions": "Conclusions", "contents": "Contents",
        "references": "References", "references_course": "References",
        "abbreviations": "Abbreviations", "appendix": "Appendix",
        "figure": "Figure", "table": "Table", "listing": "Listing",
        "section": "Section", "subsection": "Subsection", "item": "Subsection", "untitled": "Untitled",
        "appendix_letters": LATIN_LETTERS,
        "language_name": "English",
    },
    "it": {
        "goal": "Obiettivo", "introduction": "Introduzione", "conclusions": "Conclusioni", "contents": "Indice",
        "references": "Bibliografia", "references_course": "Bibliografia",
        "abbreviations": "Abbreviazioni", "appendix": "Appendice",
        "figure": "Figura", "table": "Tabella", "listing": "Listato",
        "section": "Sezione", "subsection": "Sottosezione", "item": "Paragrafo", "untitled": "Senza titolo",
        "appendix_letters": LATIN_LETTERS,
        "language_name": "italiano",
    },
}

# Word / hyphenation language of the text
WORD_LANG = {"uk": "uk-UA", "en": "en-US", "it": "it-IT"}


@dataclass(frozen=True)
class Layout:
    font_pt: int
    line_spacing: float
    margins_mm: tuple            # top, right, bottom, left
    indent_cm: float             # first line of a paragraph
    justify: bool
    h1_upper: bool               # «1 ХІД РОБОТИ»
    h1_align: str                # center | left
    sub_indent: bool             # level 2-3 headings start at the paragraph indent (ДСТУ)
    h3_italic: bool              # APA level 3: bold italic
    caption_sep: str             # «Рисунок 1 – Назва» / «Figura 1: Titolo» / «Figure 1. Title»
    table_caption_align: str     # left | center
    page_number: str             # top-right | bottom-center
    code_pt: int
    table_pt: int
    hint_pt: int                 # hints under title page fields
    reference_format: str        # how a reference list entry is numbered

    @property
    def text_width_mm(self) -> float:
        return 210 - self.margins_mm[1] - self.margins_mm[3]

    @property
    def text_height_mm(self) -> float:
        return 297 - self.margins_mm[0] - self.margins_mm[2]

    @property
    def line_pt(self) -> float:
        """Height of one line of body text (Times New Roman line = 1.15 em)."""
        return self.font_pt * 1.15 * self.line_spacing


LAYOUTS = {
    "dstu": Layout(14, 1.5, (20, 20, 20, 30), 1.25, True, True, "center", True, False, " – ", "left",
                   "top-right", 12, 12, 10, "{n}. {text}"),
    "it": Layout(12, 1.5, (25, 25, 25, 25), 0.5, True, False, "left", False, False, ": ", "center",
                 "bottom-center", 10, 11, 9, "[{n}] {text}"),
    "intl": Layout(12, 2.0, (25.4, 25.4, 25.4, 25.4), 1.27, False, False, "center", False, True, ". ", "left",
                   "top-right", 10, 11, 9, "[{n}] {text}"),
}


@dataclass(frozen=True)
class DocLocale:
    language: str
    standard: str

    @property
    def text(self) -> dict:
        return TEXT[self.language]

    @property
    def layout(self) -> Layout:
        return LAYOUTS[self.standard]

    def caption(self, kind: str, number, title: str = "") -> str:
        """«Рисунок 1.2 – Назва», «Figura 1.2: Titolo», «Table 3. Results»."""
        label = f"{self.text[kind]} {number}"
        return f"{label}{self.layout.caption_sep}{title}" if title else label

    def reference(self, n: int, text: str) -> str:
        return self.layout.reference_format.format(n=n, text=text)

    @property
    def is_ukrainian_dstu(self) -> bool:
        """Course-work task sheet and calendar plan exist only for Ukrainian ДСТУ works."""
        return self.language == "uk" and self.standard == "dstu"


def normalize(language, standard=None) -> DocLocale:
    language = language if language in LANGUAGES else "uk"
    standard = standard if standard in STANDARDS else DEFAULT_STANDARD[language]
    return DocLocale(language, standard)


def of_report(report) -> DocLocale:
    return normalize(getattr(report, "language", None), getattr(report, "standard", None))


_current: contextvars.ContextVar = contextvars.ContextVar("doc_locale", default=DocLocale("uk", "dstu"))


def current() -> DocLocale:
    return _current.get()


@contextmanager
def build_scope(report):
    """Everything built inside uses the report's language and standard."""
    token = _current.set(of_report(report))
    try:
        yield _current.get()
    finally:
        _current.reset(token)


def public_locales() -> dict:
    """For the browser preview (GET /templates): the same words and layout numbers."""
    return {
        "languages": list(LANGUAGES),
        "standards": list(STANDARDS),
        "default_standard": DEFAULT_STANDARD,
        "text": TEXT,
        "layouts": {name: {
            "font_pt": l.font_pt, "line_spacing": l.line_spacing, "margins_mm": list(l.margins_mm),
            "indent_cm": l.indent_cm, "justify": l.justify, "h1_upper": l.h1_upper, "h1_align": l.h1_align,
            "sub_indent": l.sub_indent, "h3_italic": l.h3_italic, "caption_sep": l.caption_sep,
            "table_caption_align": l.table_caption_align, "page_number": l.page_number,
            "code_pt": l.code_pt, "table_pt": l.table_pt, "reference_format": l.reference_format,
        } for name, l in LAYOUTS.items()},
    }
