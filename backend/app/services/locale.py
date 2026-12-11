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
    sk    Slovak university conventions (each university has its own smernica; these are the
          usual values): Times New Roman 12, 1.5 spacing, margins 25/20/25/35 mm (binding on the
          left), «Obrázok 1: Názov» below a figure, «Tabuľka 1: Názov» above a table, references
          by STN ISO 690 numbered [1], page numbers at the bottom.

The layout numbers live in format profiles (services/profiles.py): these three standards are
the built-in profiles, and a report may carry a profile of its own (report.format_profile, a
copy of the user's profile) — then its layout and structure rules come from there.

The builders read the current locale with current(); build_scope() sets it for one build
(builds run in parallel threads, hence a context variable rather than a global)."""
import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import Optional

from app.services import profiles as format_profiles

LANGUAGES = ("uk", "en", "it", "sk")
STANDARDS = ("dstu", "it", "intl", "sk")
DEFAULT_STANDARD = {"uk": "dstu", "en": "intl", "it": "it", "sk": "sk"}

LATIN_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

TEXT = {
    "uk": {
        "goal": "Мета роботи", "introduction": "Вступ", "conclusions": "Висновки", "contents": "Зміст",
        "references": "Перелік посилань", "references_course": "Перелік джерел посилання",
        "abbreviations": "Скорочення та умовні познаки", "appendix": "Додаток",
        "abstract": "Реферат", "section_conclusions": "Висновки до розділу",
        "figure": "Рисунок", "table": "Таблиця", "listing": "Лістинг", "table_continued": "Продовження таблиці {0}",
        "section": "Розділ", "subsection": "Підрозділ", "item": "Пункт", "subitem": "Підпункт", "untitled": "Без назви",
        # ДСТУ 3008:2015: the Ukrainian alphabet without Ґ, Є, З, І, Ї, Й, О, Ч, Ь
        "appendix_letters": "АБВГДЕЖИКЛМНПРСТУФХЦШЩЮЯ",
        "language_name": "українська",
    },
    "en": {
        "goal": "Aim", "introduction": "Introduction", "conclusions": "Conclusions", "contents": "Contents",
        "references": "References", "references_course": "References",
        "abbreviations": "Abbreviations", "appendix": "Appendix",
        "abstract": "Abstract", "section_conclusions": "Conclusions to chapter",
        "figure": "Figure", "table": "Table", "listing": "Listing", "table_continued": "Table {0} (continued)",
        "section": "Section", "subsection": "Subsection", "item": "Subsection", "subitem": "Subsection", "untitled": "Untitled",
        "appendix_letters": LATIN_LETTERS,
        "language_name": "English",
    },
    "it": {
        "goal": "Obiettivo", "introduction": "Introduzione", "conclusions": "Conclusioni", "contents": "Indice",
        "references": "Bibliografia", "references_course": "Bibliografia",
        "abbreviations": "Abbreviazioni", "appendix": "Appendice",
        "abstract": "Abstract", "section_conclusions": "Conclusioni del capitolo",
        "figure": "Figura", "table": "Tabella", "listing": "Listato", "table_continued": "Tabella {0} (continua)",
        "section": "Sezione", "subsection": "Sottosezione", "item": "Paragrafo", "subitem": "Sottoparagrafo", "untitled": "Senza titolo",
        "appendix_letters": LATIN_LETTERS,
        "language_name": "italiano",
    },
    "sk": {
        "goal": "Cieľ práce", "introduction": "Úvod", "conclusions": "Záver", "contents": "Obsah",
        "references": "Zoznam použitej literatúry", "references_course": "Zoznam použitej literatúry",
        "abbreviations": "Zoznam skratiek a značiek", "appendix": "Príloha",
        "abstract": "Abstrakt", "section_conclusions": "Zhrnutie kapitoly",
        "figure": "Obrázok", "table": "Tabuľka", "listing": "Výpis", "table_continued": "Pokračovanie tabuľky {0}",
        "section": "Kapitola", "subsection": "Podkapitola", "item": "Časť", "subitem": "Podčasť", "untitled": "Bez názvu",
        "appendix_letters": LATIN_LETTERS,
        "language_name": "slovenčina",
    },
}

# Word / hyphenation language of the text
WORD_LANG = {"uk": "uk-UA", "en": "en-US", "it": "it-IT", "sk": "sk-SK"}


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
    toc_upper: bool = True       # ЗМІСТ repeats the capitals of section headings
    formula_where_indent: bool = True   # «де …» under a formula at the paragraph indent
    hyphenation: bool = True     # LaTeX may hyphenate words
    appendix_upper: bool = True  # «ДОДАТОК А» when headings are in capitals; else «Додаток А»
    keywords_sorted: bool = False  # the abstract's key words in alphabetical order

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


def _mm(value):
    """20.0 -> 20, so that 20 mm stays "20mm" in the PDF and LaTeX output."""
    return int(value) if float(value).is_integer() else value


def layout_of(profile: "format_profiles.ProfileData") -> Layout:
    spec = profile.layout
    return Layout(spec.font_pt, spec.line_spacing, tuple(_mm(m) for m in spec.margins_mm), spec.indent_cm,
                  spec.justify, spec.h1_upper, spec.h1_align, spec.sub_indent, spec.h3_italic, spec.caption_sep,
                  spec.table_caption_align, spec.page_number, spec.code_pt, spec.table_pt, spec.hint_pt,
                  spec.reference_format, spec.toc_upper, spec.formula_where_indent, spec.hyphenation,
                  spec.appendix_upper, spec.keywords_sorted)


LAYOUTS = {name: layout_of(profile) for name, profile in format_profiles.PRESETS.items()}


@dataclass(frozen=True)
class DocLocale:
    language: str
    standard: str                  # the profile's family when the report has a profile of its own
    custom: Optional["format_profiles.ProfileData"] = field(default=None, compare=False, hash=False)

    @cached_property
    def text(self) -> dict:
        """The words of the language; a profile may name the abbreviations list and the reference list its own
        way (ProfileData.titles) — the reference list then has that name for every kind of work."""
        own = self.custom.titles.get(self.language) if self.custom else None
        if not own:
            return TEXT[self.language]
        words = dict(TEXT[self.language])
        if own.get("abbreviations"):
            words["abbreviations"] = own["abbreviations"]
        if own.get("references"):
            words["references"] = words["references_course"] = own["references"]
        return words

    @property
    def profile(self) -> "format_profiles.ProfileData":
        return self.custom or format_profiles.PRESETS[self.standard]

    @cached_property
    def layout(self) -> Layout:
        return layout_of(self.custom) if self.custom else LAYOUTS[self.standard]

    def kind_rules(self, kind: str) -> "format_profiles.KindRules":
        kinds = self.profile.kinds
        # a profile saved before the thesis kind existed: a thesis is laid out like a course work
        return kinds.get(kind) or (kinds.get("course") if kind == "thesis" else None) or kinds["lab"]

    def caption(self, kind: str, number, title: str = "") -> str:
        """«Рисунок 1.2 – Назва», «Figura 1.2: Titolo», «Table 3. Results»."""
        label = f"{self.text[kind]} {number}"
        return f"{label}{self.layout.caption_sep}{title}" if title else label

    def continued(self, number) -> str:
        """«Продовження таблиці 1.2» — above the part of a table on the next page."""
        return self.text["table_continued"].format(number)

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
    loc = normalize(getattr(report, "language", None), getattr(report, "standard", None))
    custom = format_profiles.parse(getattr(report, "format_profile", None))
    return DocLocale(loc.language, custom.family, custom) if custom else loc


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
            "appendix_upper": l.appendix_upper, "keywords_sorted": l.keywords_sorted,
        } for name, l in LAYOUTS.items()},
        # the built-in profiles, whole (layout + the rules of each kind of work)
        "presets": format_profiles.public_presets(),
    }
