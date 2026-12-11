"""Document structure shared by the .docx and .pdf builders, so both number
sections, listings, figures, tables and formulas identically (ДСТУ 3008:2015):
"1 НАЗВА РОЗДІЛУ", "1.1 Назва підрозділу", "1.1.1 Назва пункту"; МЕТА РОБОТИ / ВСТУП,
ВИСНОВКИ and the reference list stay unnumbered; appendices are ДОДАТОК А, Б, ...

How a kind of work is laid out lives in one place — DocStyle below:
  lab     — listings / figures / tables numbered through the document (1, 2, 3);
  essay   — numbered within the section (2.1), every section on a new page;
  course  — like essay, plus the course-project rules of the методичка: 2 blank lines
            after a section heading, 1 before a subsection, right margin 15 mm,
            page numbers in 12 pt, numbering shown from the first page after ЗМІСТ;
  thesis  — like course, and a chapter may end with «Висновки до розділу N» (section["conclusions"]).

Words (headings, default titles, appendix letters) come from the report's language and the
layout (capitals, margins) from its formatting standard — services/locale.py. The course
methodology's extra spacing and margins apply to ДСТУ works only."""
import os
from dataclasses import dataclass, field

from app.services import locale as doc_locale
from app.services.content import (
    MAX_DEPTH, TOC_DEPTH, abbreviation_rows, children, formula_numbered, item_blocks, main_and_appendices, table_header_rows, table_rows,
)


@dataclass(frozen=True)
class DocStyle:
    kind: str
    front_title: str                 # unnumbered first section
    local_numbering: bool            # listings / figures / tables: 2.1 instead of 1, 2, 3
    new_page_sections: bool
    h1_space_after: int              # blank lines after a level-1 heading
    sub_space_before: int            # blank lines before a level-2/3 heading that follows text
    spaced_blocks: bool              # blank line around figures, formulas, tables
    right_margin_mm: int
    page_number_pt: int
    numbers_from_body: bool          # title page, task, ЗМІСТ: counted but not numbered
    references_title: str
    always_references: bool
    locale: doc_locale.DocLocale = doc_locale.DocLocale("uk", "dstu")
    sub_space_after: int = 0         # blank lines after a subsection heading
    tight_headings: bool = False     # no blank lines between two headings that follow each other


# Words of each kind of work: the front section and the reference list title
_KIND_WORDS = {"lab": ("goal", "references"), "essay": ("introduction", "references"),
               "course": ("introduction", "references_course"), "thesis": ("introduction", "references_course")}


def doc_style(report) -> DocStyle:
    """The rules of the report's kind of work, from its format profile (services/profiles.py)."""
    kind = getattr(report, "kind", "lab") or "lab"
    kind = kind if kind in _KIND_WORDS else "lab"
    loc = doc_locale.of_report(report)
    rules = loc.kind_rules(kind)
    front, refs = _KIND_WORDS[kind]
    refs = rules.references_title or refs
    right = rules.right_margin_mm if rules.right_margin_mm is not None else loc.layout.margins_mm[1]
    page_pt = rules.page_number_pt or loc.layout.font_pt
    return DocStyle(kind, loc.text[front], rules.local_numbering, rules.new_page_sections, rules.h1_space_after,
                    rules.sub_space_before, rules.spaced_blocks, doc_locale._mm(right), page_pt,
                    rules.numbers_from_body, loc.text[refs], rules.always_references, loc, rules.sub_space_after,
                    rules.tight_headings)


def is_essay(report) -> bool:
    """Essay-like structure (ВСТУП, sections from a new page): essays and course works."""
    return doc_style(report).kind in ("essay", "course", "thesis")


def report_meta(report) -> dict:
    meta = getattr(report, "meta", None)
    return meta if isinstance(meta, dict) else {}


@dataclass
class Heading:
    text: str
    level: int
    bookmark: str  # docx bookmark / html anchor the TOC points to
    new_page: bool = False
    space_after: int = 0         # blank lines
    space_before: int = 0
    subtitle: str = ""           # appendix name, on its own line under "ДОДАТОК А"
    upper: bool = True           # level-1 headings in capitals (ДСТУ)
    toc_upper: bool = True       # and in ЗМІСТ too
    in_toc: bool = True          # a підпункт (level 4) is not in ЗМІСТ
    at: str = ""                 # where it comes from (see References below), for the text checker

    @property
    def display_text(self):
        return self.text.upper() if self.level == 1 and self.upper else self.text

    @property
    def toc_text(self):
        text = self.display_text if self.toc_upper else self.text
        return f"{text} {self.subtitle}" if self.subtitle else text


@dataclass
class Text:
    text: str  # one paragraph per line; inline formulas as $...$
    after_formula: bool = False   # right under a formula: a «де …» line there is the formula's legend
    at: str = ""


WHERE_WORDS = ("де", "where", "dove", "kde")


def is_where_line(line: str) -> bool:
    """«де П – питома вага…»: the legend of the formula above."""
    head = line.strip().split(maxsplit=1)
    return bool(head) and head[0].lower().rstrip(":") in WHERE_WORDS


@dataclass
class Listing:
    number: str
    title: str
    code: str
    at: str = ""


@dataclass
class Figure:
    number: str              # "" — a page of a document in an appendix
    path: str
    caption: str
    at: str = ""
    legend: str = ""         # explanatory data: under the figure, above its caption
    full_page: bool = False  # a page of a PDF document inserted as an appendix: a page of its own


@dataclass
class Formula:
    number: str              # "" — a formula without a number
    latex: str
    at: str = ""


@dataclass
class Table:
    number: str
    caption: str
    rows: list
    header: int = 1
    at: str = ""


def table_key(n: int) -> str:
    """The anchor / bookmark of the n-th table of the document (its rows: f"{key}R{row}"). "_Toc…":
    build_report_pdf collects their pages, and the .docx splits its tables where the PDF does."""
    return f"_TocT{n:04d}"


@dataclass
class Abbreviations:
    rows: list               # [(abbreviation, what it stands for)], in alphabetical order
    at: str = "abbreviations"


@dataclass
class References:
    items: list = field(default_factory=list)
    at: str = "bibliography"


# Where a block comes from (Block.at): a section path as the editor and images store it ("0", "0.1"),
# with "#k" for its k-th content block ("0.1#2"); a field of the report ("goal", "introduction",
# "conclusion", "abbreviations", "bibliography"); "conclusions:N" — «Висновки до розділу» of section N.


def text_lines(text):
    """Non-empty lines; each becomes its own paragraph."""
    return [line.strip() for line in (text or "").replace('\r\n', '\n').split('\n') if line.strip()]


def iter_report_blocks(report, images=None):
    blocks = _iter_blocks(report, images)
    if not doc_style(report).tight_headings:
        yield from blocks
        return
    # "the distance between two headings is that of the text": a heading followed by another
    # one keeps no blank lines after it
    previous = None
    for block in blocks:
        if previous is not None:
            if isinstance(previous, Heading) and isinstance(block, Heading) and not block.new_page:
                previous.space_after = 0
                block.space_before = 0
            yield previous
        previous = block
    if previous is not None:
        yield previous


def _iter_blocks(report, images=None):
    style = doc_style(report)
    words = style.locale.text
    letters = words["appendix_letters"]
    uploads_dir = os.getenv("UPLOADS_DIR", "/app/uploads")
    images_by_section = {}
    for img in sorted(images or [], key=lambda i: (getattr(i, "position", 0) or 0, i.id or 0)):
        images_by_section.setdefault(img.section_path, []).append(img)

    headings = 0
    counters = {"listing": 0, "figure": 0, "formula": 0, "table": 0}
    last_was_heading = False

    def heading(text, level=1, new_page=False, subtitle="", at=""):
        nonlocal headings, last_was_heading
        headings += 1
        before = style.sub_space_before if level > 1 and not last_was_heading else 0
        after = style.h1_space_after if level == 1 else style.sub_space_after
        last_was_heading = True
        return Heading(text, level, f'_Toc{headings:08d}', new_page=new_page and style.new_page_sections,
                       space_after=after, space_before=before, subtitle=subtitle, in_toc=level <= TOC_DEPTH,
                       upper=style.locale.layout.h1_upper, toc_upper=style.locale.layout.toc_upper, at=at)

    last_was_formula = False

    def body(block, at=None):
        nonlocal last_was_heading, last_was_formula
        last_was_heading = False
        if at is not None:
            block.at = at
        if isinstance(block, Text):
            block.after_formula = last_was_formula
        last_was_formula = isinstance(block, Formula)
        return block

    def number(kind, section_label, local):
        counters[kind] += 1
        # formulas always "(розділ.номер)"; the rest too in an essay, a course work and appendices
        if local or kind == "formula":
            return f"{section_label}.{counters[kind]}"
        return str(counters[kind])

    def content(item, title, path, section_label, local):
        for k, block in enumerate(item_blocks(item)):
            kind, at = block["type"], f"{path}#{k}"
            if kind == "text" and (block.get("text") or "").strip():
                yield body(Text(block["text"]), at)
            elif kind == "code" and (block.get("code") or "").strip():
                yield body(Listing(number("listing", section_label, local), title, block["code"]), at)
            elif kind == "formula" and (block.get("latex") or "").strip():
                no = number("formula", section_label, local) if formula_numbered(block) else ""
                yield body(Formula(no, block["latex"].strip()), at)
            elif kind == "table":
                rows = table_rows(block)
                if rows:
                    yield body(Table(number("table", section_label, local), (block.get("caption") or "").strip(),
                                     rows, table_header_rows(block, rows)), at)
        for img in images_by_section.get(path, []):
            img_path = os.path.join(uploads_dir, img.filename)
            if os.path.exists(img_path):
                if getattr(img, "full_page", False):        # not a figure: no number, no caption
                    yield body(Figure("", img_path, "", full_page=True), path)
                else:
                    yield body(Figure(number("figure", section_label, local), img_path, img.caption,
                                      legend=(getattr(img, "legend", "") or "").strip()), path)

    def walk(item, path, label, depth, local, section_label):
        """Content of item, then its sub-items (1.1, 1.1.1)."""
        title = (item.get('title') or '').strip() or f'{words["subsection"]} {label}'
        yield from content(item, title, path, section_label, local)
        for k, sub in enumerate(children(item) if depth < MAX_DEPTH else []):
            sub_label = f"{label}.{k + 1}"
            default = {1: "subsection", 2: "item"}.get(depth, "subitem")
            sub_title = (sub.get('title') or '').strip() or f'{words[default]} {sub_label}'
            yield heading(f"{sub_label} {sub_title}", level=depth + 1, at=f"{path}.{k}")
            yield from walk(sub, f"{path}.{k}", sub_label, depth + 1, local, section_label)

    abbreviations = abbreviation_rows(report_meta(report).get("abbreviations"))
    if abbreviations and style.kind != "lab":
        yield heading(words["abbreviations"])
        yield body(Abbreviations(abbreviations))

    if style.kind == "lab":
        yield heading(style.front_title)
        yield body(Text(report.goal or ""), "goal")
    else:
        yield heading(style.front_title, new_page=bool(abbreviations))
        yield body(Text(getattr(report, "introduction", "") or ""), "introduction")

    main, appendices = main_and_appendices(report.sections)
    for n, (idx, section) in enumerate(main, start=1):
        if style.local_numbering:  # numbering restarts in every section
            counters.update(listing=0, figure=0, table=0)
        counters["formula"] = 0
        title = (section.get('title') or '').strip() or f'{words["section"]} {n}'
        yield heading(f"{n} {title}", new_page=True, at=str(idx))
        yield from walk(section, str(idx), str(n), 1, style.local_numbering, str(n))
        conclusions = section_conclusions(report, section)
        if conclusions:          # unnumbered, at the level of a subsection, in ЗМІСТ too
            yield heading(f"{words['section_conclusions']} {n}", level=2, at=f"conclusions:{idx}")
            yield body(Text(conclusions), f"conclusions:{idx}")

    yield heading(words["conclusions"], new_page=True)
    yield body(Text(report.conclusion or ""), "conclusion")

    references = [r.strip() for r in (getattr(report, "bibliography", None) or []) if (r or "").strip()]
    if style.always_references or references:
        yield heading(style.references_title, new_page=True)
        yield body(References(references))

    for k, (idx, section) in enumerate(appendices):
        letter = letters[k % len(letters)]
        counters.update(listing=0, figure=0, table=0, formula=0)
        title = (section.get('title') or '').strip()
        # an appendix always starts on a new page, whatever the kind of work
        h = heading(f"{words['appendix']} {letter}", subtitle=title, at=str(idx))
        h.new_page = True
        h.upper = h.upper and style.locale.layout.appendix_upper     # «Додаток А» (ДСТУ 3008:2015)
        yield h
        yield from walk(section, str(idx), letter, 1, True, letter)


def section_conclusions(report, section) -> str:
    """«Висновки до розділу N» of a thesis chapter; nothing for other kinds of work."""
    if (getattr(report, "kind", "") or "") != "thesis" or not isinstance(section, dict):
        return ""
    return str(section.get("conclusions") or "").strip()


def work_counts(report, images=None) -> dict:
    """What the РЕФЕРАТ of a thesis counts, but the pages (the builders know them): figures, tables,
    sources and appendices."""
    counts = {"figures": 0, "tables": 0, "sources": 0}
    for block in iter_report_blocks(report, images):
        if isinstance(block, Figure) and not block.full_page:
            counts["figures"] += 1
        elif isinstance(block, Table):
            counts["tables"] += 1
        elif isinstance(block, References):
            counts["sources"] = len(block.items)
    counts["appendices"] = len(main_and_appendices(report.sections)[1])
    return counts
