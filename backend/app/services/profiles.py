"""Format profiles: every rule of how a document is laid out, as data.

A profile is what a methodology (методичка) says about formatting: the page, headings,
captions, page numbers and, for each kind of work, the rules of its structure. The three
built-in profiles reproduce the formatting standards of services/locale.py (ДСТУ, Italian
conventions, APA-like, Slovak conventions); a user's own profiles live in the database (FormatProfile)
and start as a copy of one of them.

The words of a document (headings, captions) still come from its language; a profile only
says how they are laid out. `family` picks the title page set and whether the Ukrainian
course-work task sheet exists (ДСТУ only)."""
import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Family = Literal["dstu", "it", "intl", "sk"]
KINDS = ("lab", "essay", "course", "thesis")


class LayoutSpec(BaseModel):
    """The page and its typography."""
    model_config = ConfigDict(extra="forbid")

    font_pt: int = Field(ge=8, le=20)
    line_spacing: float = Field(ge=1.0, le=3.0)
    margins_mm: tuple[float, float, float, float]          # top, right, bottom, left
    indent_cm: float = Field(ge=0, le=3)                      # first line of a paragraph
    justify: bool                                             # justified (else left-aligned)
    h1_upper: bool                                            # «1 ХІД РОБОТИ»
    h1_align: Literal["center", "left"]
    sub_indent: bool                                          # level 2-3 headings at the paragraph indent
    h3_italic: bool                                           # level 3 headings bold italic (APA)
    caption_sep: Literal[" – ", ": ", ". "]                   # «Рисунок 1 – …», «Figura 1: …», «Figure 1. …»
    table_caption_align: Literal["left", "center", "indent"]  # indent: on the left, at the paragraph indent
    page_number: Literal["top-right", "bottom-center"]
    code_pt: int = Field(ge=7, le=16)
    table_pt: int = Field(ge=7, le=16)
    hint_pt: int = Field(default=10, ge=6, le=14)             # hints under title page fields
    reference_format: Literal["{n}. {text}", "[{n}] {text}"]
    toc_upper: bool = True                                    # ЗМІСТ repeats the capitals of section headings
    formula_where_indent: bool = True                         # «де …» under a formula at the paragraph indent
    hyphenation: bool = True                                  # words may be hyphenated (LaTeX; Word and PDF never do)
    appendix_upper: bool = False                              # «ДОДАТОК А» (with h1_upper); else «Додаток А» (ДСТУ 3008:2015)
    keywords_sorted: bool = False                             # key words of the abstract in alphabetical order

    @field_validator("margins_mm")
    @classmethod
    def _margins(cls, value):
        if any(not 5 <= m <= 60 for m in value):
            raise ValueError("Поля сторінки мають бути від 5 до 60 мм")
        return value


class KindRules(BaseModel):
    """How one kind of work (lab / essay / course) is structured."""
    model_config = ConfigDict(extra="forbid")

    local_numbering: bool          # figures, tables, listings numbered within the section (2.1)
    new_page_sections: bool        # every section starts on a new page
    h1_space_after: int = Field(ge=0, le=4)     # blank lines after a section heading
    sub_space_before: int = Field(ge=0, le=4)   # blank lines before a subsection that follows text
    sub_space_after: int = Field(default=0, ge=0, le=4)    # blank lines after a subsection heading
    spaced_blocks: bool            # a blank line around figures, formulas and tables
    numbers_from_body: bool        # title page, task sheet and contents carry no page number
    always_references: bool        # the reference list is there even when empty
    right_margin_mm: Optional[float] = Field(default=None, ge=5, le=60)   # overrides the page's
    page_number_pt: Optional[int] = Field(default=None, ge=8, le=20)       # overrides the font size
    tight_headings: bool = False   # no blank lines between two headings that follow each other
    references_title: Optional[Literal["references", "references_course"]] = None   # else the kind's own
    # with numbers_from_body: the first front page that does carry a number (the abstract, the contents)
    numbers_start: Literal["body", "contents", "abstract"] = "body"
    abstract_english: bool = False  # a thesis not in English: an ABSTRACT in English after its own abstract


# the titles of structural elements a methodology names its own way: language -> element -> title
TITLE_KEYS = ("abbreviations", "references")


Status = Literal["applied", "check", "planned", "student", "manual", "info"]

# what an instruction the text checker covers says (services/text_check.py)
CHECKER_HOW = "Перевіряється: кнопка «Перевірити» в картці «Перевірка тексту» редактора знайде такі місця й покаже їх."
# ...and what it said while the checker was only planned; profiles and readings saved then still have it
_CHECKER_PLANNED = "Буде в перевірці тексту (наступний етап): MLGR знайде такі місця й попередить."


class Instruction(BaseModel):
    """One instruction of a methodology and what MLGR does about it.

    applied — MLGR does it itself; check — MLGR checks the text and warns; planned — not yet
    supported (`how` says when); student — depends on what the student writes or does;
    manual — a formatting rule MLGR does not follow, to be done by hand in Word;
    info — not a requirement (background, a permission)."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=20)
    section: str = Field(default="", max_length=200)
    text: str = Field(min_length=1, max_length=2000)
    status: Status
    how: str = Field(default="", max_length=600)

    @model_validator(mode="before")
    @classmethod
    def _checker_is_here(cls, value):
        """Saved while the text checker was planned: «Буде в перевірці тексту…» — now it checks."""
        if isinstance(value, dict):
            value = upgrade_instruction(value)
        return value


# what was planned and MLGR does now (a methodology's reading: methodology_import.ADDED)
ADDED_HOW = {
    "heading_level4": "Кнопка «+ Підпункт» у пункті додає четвертий рівень (1.1.1.1); до змісту підпункти не входять.",
    "figure_legend": "Поле «Пояснення під рисунком» у картці рисунка: дані стануть під рисунком, над його назвою.",
    "table_continuation": "Де таблиця переходить на наступну сторінку, над її частиною стає «Продовження таблиці N», "
                          "шапка повторюється.",
    "formula_unnumbered": "Номер окремої формули вимикає кнопка з номером біля неї; формули без посилань покаже "
                          "перевірка тексту.",
    "nested_lists": "Глибші рівні переліку отримують відступ ще на один абзацний відступ.",
    "abbreviations_columns": "Скорочення стають за абеткою (спершу українські, потім латиницею) у два стовпці.",
    "pdf_appendix": "Кнопка «Вставити PDF-документ» у додатку: кожна сторінка документа — окрема сторінка додатка, "
                    "нумерація наскрізна.",
    "units_nbsp": "Між числом і позначенням одиниці (5 кг, 20 °C) документ сам ставить нерозривний пробіл; пробіл, "
                  "якого бракує, покаже перевірка тексту.",
}
# ...and what readings saved while they were planned say
_WAS_PLANNED = {
    "Четвертий рівень нумерації (1.1.1.1) буде додано.": "heading_level4",
    "Окреме поле для пояснювальних даних рисунка буде додано.": "figure_legend",
    "Напис «Продовження таблиці …» буде додано; поки його можна вписати у Word.": "table_continuation",
    "Можливість не нумерувати окрему формулу буде додано.": "formula_unnumbered",
    "Вкладені переліки з власними відступами буде додано.": "nested_lists",
    "Сортування скорочень за абеткою і два стовпці буде додано.": "abbreviations_columns",
    "Вставлення готового документа (PDF) як додатка буде додано.": "pdf_appendix",
}
_UPGRADES = {_CHECKER_PLANNED: ("check", CHECKER_HOW),
             **{old: ("applied", ADDED_HOW[name]) for old, name in _WAS_PLANNED.items()}}


def upgrade_instruction(item: dict) -> dict:
    """An instruction saved as "planned" for what MLGR does or checks now (alone, or as «Правило: …» of a
    sentence with several rules) gets the status it has now; one that waits for something else stays planned."""
    if item.get("status") != "planned":
        return item
    how = str(item.get("how") or "")
    from app.services.profile_library import WAS_PLANNED   # a profile made from the library before
    if how.strip() in WAS_PLANNED:
        now = WAS_PLANNED[how.strip()]
        return {**item, "status": now.status, "how": now.how}
    for old, (status, new) in _UPGRADES.items():
        at = how.find(old)
        if at == -1:
            continue
        before = how[:at].strip()
        if before and not before.startswith("Правило:"):
            return item
        return {**item, "status": status, "how": how.replace(old, new)}
    return item


def upgrade(data):
    """A stored profile or reading as JSON, its instructions brought up to date (for showing it)."""
    source = data.get("source") if isinstance(data, dict) else None
    if not isinstance(source, dict) or not isinstance(source.get("instructions"), list):
        return data
    instructions = [upgrade_instruction(i) if isinstance(i, dict) else i for i in source["instructions"]]
    return {**data, "source": {**source, "instructions": instructions}}


class Source(BaseModel):
    """The methodology a profile was made from: every one of its instructions, none left out."""
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=400)
    url: str = Field(default="", max_length=500)
    instructions: list[Instruction] = Field(default_factory=list, max_length=2000)
    sentences: int = Field(default=0, ge=0)   # an uploaded one: sentences read
    skipped: int = Field(default=0, ge=0)     # of them not instructions (headings, contents, examples)


class ProfileData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family: Family
    layout: LayoutSpec
    kinds: dict[Literal["lab", "essay", "course", "thesis"], KindRules]
    source: Optional[Source] = None
    # «Перелік умовних позначень, символів, одиниць, скорочень і термінів» instead of the standard's words
    titles: dict[Literal["uk", "en", "it", "sk"], dict[Literal["abbreviations", "references"], str]] = Field(
        default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _appendix_word(cls, value):
        """A profile saved before appendix_upper existed printed «ДОДАТОК А»: it keeps doing so
        when its methodology writes the word in capitals; otherwise «Додаток А», as ДСТУ 3008:2015."""
        if not isinstance(value, dict) or not isinstance(value.get("layout"), dict) \
                or "appendix_upper" in value["layout"]:
            return value
        source = value.get("source")
        items = (source.get("instructions") if isinstance(source, dict) else None) or []
        texts = " ".join(str(i.get("text", "")) + " " + str(i.get("how", "")) for i in items if isinstance(i, dict))
        if re.search(r"\bДОДАТОК\b", texts):
            value = {**value, "layout": {**value["layout"], "appendix_upper": True}}
        return value

    @field_validator("titles")
    @classmethod
    def _titles(cls, value):
        """Empty titles are the standard's own; a title is one line of at most 200 characters."""
        out = {}
        for language, titles in value.items():
            kept = {k: " ".join(t.split()) for k, t in titles.items() if t and t.strip()}
            if any(len(t) > 200 for t in kept.values()):
                raise ValueError("Назва елемента — до 200 символів")
            if kept:
                out[language] = kept
        return out

    @field_validator("kinds", mode="before")
    @classmethod
    def _thesis_like_course(cls, value):
        """A profile saved before the thesis kind existed: a thesis is laid out like its course work."""
        if isinstance(value, dict) and "thesis" not in value and "course" in value:
            value = {**value, "thesis": value["course"]}
        return value

    @field_validator("kinds")
    @classmethod
    def _all_kinds(cls, value):
        missing = [k for k in KINDS if k not in value]
        if missing:
            raise ValueError(f"Немає правил для: {', '.join(missing)}")
        return value


# ── built-in profiles: exactly the formatting MLGR had before profiles ──────

_LAB = dict(local_numbering=False, new_page_sections=False, h1_space_after=0, sub_space_before=0,
            spaced_blocks=False, numbers_from_body=False, always_references=False)
_ESSAY = dict(local_numbering=True, new_page_sections=True, h1_space_after=1, sub_space_before=0,
              sub_space_after=1, spaced_blocks=True, numbers_from_body=True, always_references=True)
# the course-project методичка (ХНУРЕ): 2 blank lines after a section heading, 1 before a
# subsection, right margin 15 mm, page numbers in 12 pt
_COURSE_DSTU = dict(_ESSAY, h1_space_after=2, sub_space_before=1, sub_space_after=0, right_margin_mm=15,
                    page_number_pt=12)
_COURSE = dict(_ESSAY, sub_space_after=0)

PRESETS: dict[str, ProfileData] = {
    "dstu": ProfileData(
        family="dstu",
        layout=LayoutSpec(font_pt=14, line_spacing=1.5, margins_mm=(20, 20, 20, 30), indent_cm=1.25,
                          justify=True, h1_upper=True, h1_align="center", sub_indent=True, h3_italic=False,
                          caption_sep=" – ", table_caption_align="left", page_number="top-right",
                          code_pt=12, table_pt=12, hint_pt=10, reference_format="{n}. {text}"),
        kinds={"lab": KindRules(**_LAB), "essay": KindRules(**_ESSAY), "course": KindRules(**_COURSE_DSTU),
               "thesis": KindRules(**_COURSE_DSTU)},
    ),
    "it": ProfileData(
        family="it",
        layout=LayoutSpec(font_pt=12, line_spacing=1.5, margins_mm=(25, 25, 25, 25), indent_cm=0.5,
                          justify=True, h1_upper=False, h1_align="left", sub_indent=False, h3_italic=False,
                          caption_sep=": ", table_caption_align="center", page_number="bottom-center",
                          code_pt=10, table_pt=11, hint_pt=9, reference_format="[{n}] {text}"),
        kinds={"lab": KindRules(**_LAB), "essay": KindRules(**_ESSAY), "course": KindRules(**_COURSE),
               "thesis": KindRules(**_COURSE)},
    ),
    "intl": ProfileData(
        family="intl",
        layout=LayoutSpec(font_pt=12, line_spacing=2.0, margins_mm=(25.4, 25.4, 25.4, 25.4), indent_cm=1.27,
                          justify=False, h1_upper=False, h1_align="center", sub_indent=False, h3_italic=True,
                          caption_sep=". ", table_caption_align="left", page_number="top-right",
                          code_pt=10, table_pt=11, hint_pt=9, reference_format="[{n}] {text}"),
        kinds={"lab": KindRules(**_LAB), "essay": KindRules(**_ESSAY), "course": KindRules(**_COURSE),
               "thesis": KindRules(**_COURSE)},
    ),
    # Slovak universities: every one has its own smernica; these are the values most of them share
    "sk": ProfileData(
        family="sk",
        layout=LayoutSpec(font_pt=12, line_spacing=1.5, margins_mm=(25, 20, 25, 35), indent_cm=1.0,
                          justify=True, h1_upper=False, h1_align="left", sub_indent=False, h3_italic=False,
                          caption_sep=": ", table_caption_align="left", page_number="bottom-center",
                          code_pt=10, table_pt=11, hint_pt=9, reference_format="[{n}] {text}",
                          toc_upper=False, formula_where_indent=False),
        kinds={"lab": KindRules(**_LAB), "essay": KindRules(**_ESSAY), "course": KindRules(**_COURSE),
               "thesis": KindRules(**_COURSE)},
    ),
}


def parse(data) -> Optional[ProfileData]:
    """A stored profile (a report's snapshot); None when it is missing or no longer valid."""
    if not isinstance(data, dict):
        return None
    try:
        return ProfileData.model_validate(data)
    except ValueError:
        return None


def snapshot(data: dict) -> dict:
    """What a report keeps of its profile: the rules, not the methodology's instruction list."""
    return {k: v for k, v in data.items() if k != "source"}


def public_presets() -> dict:
    return {name: profile.model_dump(mode="json") for name, profile in PRESETS.items()}
