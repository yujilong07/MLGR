"""What the methodologies of ХНУРЕ departments ask of the front matter and of some titles
(profile_library_nure): «Додаток А» in small letters, their own titles of the abbreviations list and
the reference list, the key words in alphabetical order, the РЕФЕРАТ in English too, and page numbers
from the РЕФЕРАТ or from ЗМІСТ."""
import pytest
from docx import Document
from docx.oxml.ns import qn
from pypdf import PdfReader

from app.services import course_pages
from app.services.docx_builder import build_report_docx
from app.services.latex_doc import build_tex_document, to_latex_body
from app.services.pdf_builder import build_report_html, build_report_pdf
from app.services.profile_library import LIBRARY
from app.services.profiles import ProfileData

from tests.test_thesis import _report


def _profile(key, **change):
    data = LIBRARY[key]["data"].model_dump(mode="json")
    for path, value in change.items():
        where, name = path.split("__")
        if where == "layout":
            data["layout"][name] = value
        else:
            for rules in data["kinds"].values():
                rules[name] = value
    return data


def _thesis(key="nure-mte-bachelor-2020", meta=None, **change):
    base = _report().meta
    return _report(format_profile=_profile(key, **change), meta={
        **base, "abbreviations": "ПЗ – пояснювальна записка", **(meta or {})})


def test_appendix_word_in_small_letters(tmp_path):
    report = _thesis()
    html = build_report_html(report)
    assert ">Додаток А<br>Код програми</h1>" in html and "ДОДАТОК А" not in html
    texts = [p.text for p in Document(build_report_docx(report, out_dir=str(tmp_path))).paragraphs]
    assert "Додаток А\nКод програми" in texts
    assert "{Додаток \\thesection}" in build_tex_document(report, to_latex_body(report))
    # the economics methodology keeps its capitals
    econ = _report(format_profile=LIBRARY["nure-econ-2022"]["data"].model_dump(mode="json"))
    assert ">ДОДАТОК А<br>Код програми</h1>" in build_report_html(econ)



def test_appendix_word_by_default_and_in_old_profiles():
    """ДСТУ 3008:2015 writes «Додаток А»: so do the built-in ДСТУ preset and a profile saved before
    the switch existed, unless its methodology writes «ДОДАТОК» in capitals."""
    from app.services.profiles import PRESETS
    assert PRESETS["dstu"].layout.appendix_upper is False
    plain = _report(standard="dstu")
    assert "ДОДАТОК А" not in build_report_html(plain) and "Додаток А" in build_report_html(plain)

    old = LIBRARY["nure-econ-2022"]["data"].model_dump(mode="json")
    del old["layout"]["appendix_upper"]
    assert ProfileData.model_validate(old).layout.appendix_upper is True      # its 14.2: «ДОДАТОК»
    old["source"]["instructions"] = [i for i in old["source"]["instructions"]
                                     if "ДОДАТОК" not in i["text"] + i["how"]]
    assert ProfileData.model_validate(old).layout.appendix_upper is False
    del old["source"]
    assert ProfileData.model_validate(old).layout.appendix_upper is False

def test_own_titles_of_structural_elements(tmp_path):
    report = _thesis("nure-sp-master-2021")
    texts = [p.text for p in Document(build_report_docx(report, out_dir=str(tmp_path))).paragraphs]
    assert "ПЕРЕЛІК УМОВНИХ ПОЗНАЧЕНЬ, СИМВОЛІВ, ОДИНИЦЬ, СКОРОЧЕНЬ І ТЕРМІНІВ" in texts
    assert "ПЕРЕЛІК ДЖЕРЕЛ ПОСИЛАНЬ" in texts and "СКОРОЧЕННЯ ТА УМОВНІ ПОЗНАКИ" not in texts
    tex = build_tex_document(report, to_latex_body(report))
    assert "Перелік джерел посилань" in tex and "Перелік умовних позначень" in to_latex_body(report)
    # the titles are Ukrainian: a work in English keeps its own words
    english = _report(language="en", standard="intl", format_profile=_profile("nure-sp-master-2021"),
                      meta={"abbreviations": "PC – personal computer"})
    assert ">Abbreviations<" in build_report_html(english) or ">ABBREVIATIONS<" in build_report_html(english)
    # empty titles are the standard's; a title is one line of at most 200 characters
    data = _profile("nure-sp-master-2021")
    data["titles"] = {"uk": {"abbreviations": "  ", "references": " Список \n джерел "}}
    assert ProfileData.model_validate(data).titles == {"uk": {"references": "Список джерел"}}
    data["titles"] = {"uk": {"references": "д" * 201}}
    with pytest.raises(ValueError):
        ProfileData.model_validate(data)


def test_key_words_in_alphabetical_order():
    meta = {"keywords": "оптимізація, доставка; їжа, ґрунт, Java, інтернет.", "keywords_en": "routing, delivery"}
    assert course_pages.abstract_keywords(_thesis(meta=meta)) == "ҐРУНТ, ДОСТАВКА, ІНТЕРНЕТ, ЇЖА, ОПТИМІЗАЦІЯ, JAVA"
    assert course_pages.abstract_keywords(_thesis(meta=meta), english=True) == "DELIVERY, ROUTING"
    # as written where the methodology does not ask for it
    master = _thesis("nure-sp-master-2021", meta=meta)
    assert course_pages.abstract_keywords(master) == "ОПТИМІЗАЦІЯ, ДОСТАВКА; ЇЖА, ҐРУНТ, JAVA, ІНТЕРНЕТ."


def _pdf_texts(report, tmp_path):
    path, _ = build_report_pdf(report, out_dir=str(tmp_path))
    return [" ".join(p.extract_text().split()) for p in PdfReader(path).pages]


def test_english_abstract_and_numbers_from_the_abstract(tmp_path):
    report = _thesis(meta={"abstract_en": "The object is delivery.", "keywords_en": "routing, delivery"})
    texts = _pdf_texts(report, tmp_path)
    # title 1, task 2 (the calendar plan on its back), РЕФЕРАТ 3, ABSTRACT 4, ЗМІСТ 5 — numbered from the РЕФЕРАТ
    assert texts[3].startswith("РЕФЕРАТ") and texts[4].startswith("ABSTRACT") and texts[5].startswith("ЗМІСТ")
    assert "Thesis:" in texts[4] and "DELIVERY, ROUTING" in texts[4] and "The object is delivery." in texts[4]
    assert [t.split()[-1] for t in texts[3:6]] == ["3", "4", "5"]
    assert not texts[1].split()[-1].isdigit() and not texts[2].split()[-1].isdigit()

    document = Document(build_report_docx(report, out_dir=str(tmp_path)))
    texts = [p.text for p in document.paragraphs]
    assert texts.index("РЕФЕРАТ") < texts.index("ABSTRACT") < texts.index("ЗМІСТ")
    assert texts[texts.index("ABSTRACT") + 2].startswith("Thesis: ")
    # the title page and the task: a section without numbers; then numbers from 3 (the РЕФЕРАТ)
    starts = [s._sectPr.find(qn("w:pgNumType")) for s in document.sections]
    assert [s.get(qn("w:start")) if s is not None else None for s in starts] == [None, "3"]
    fields = ["".join(i.text for i in s.header._element.iter(qn("w:instrText"))) for s in document.sections]
    assert "PAGE" not in fields[0] and "PAGE" in fields[1]

    tex = build_tex_document(report, to_latex_body(report))
    assert "\\thispagestyle{empty}\n\\begin{center}\\textbf{РЕФЕРАТ}" not in tex
    assert "\\textbf{ABSTRACT}" in tex and "\\thispagestyle{empty}\n\\tableofcontents" not in tex


def test_numbers_from_the_contents(tmp_path):
    report = _thesis("nure-sp-master-2021", meta={"abstract_en": "The object is delivery."})
    texts = _pdf_texts(report, tmp_path)
    assert texts[3].startswith("РЕФЕРАТ") and texts[4].startswith("ABSTRACT") and texts[5].startswith("ЗМІСТ")
    assert not texts[3].split()[-1].isdigit() and not texts[4].split()[-1].isdigit()
    assert texts[5].split()[-1] == "5"

    document = Document(build_report_docx(report, out_dir=str(tmp_path)))
    starts = [s._sectPr.find(qn("w:pgNumType")) for s in document.sections]
    assert [s.get(qn("w:start")) if s is not None else None for s in starts] == [None, "3", None]
    fields = ["".join(i.text for i in s.header._element.iter(qn("w:instrText"))) for s in document.sections]
    assert "PAGE" not in fields[0] and "PAGE" in fields[2]
    assert document.sections[1].header.is_linked_to_previous
    # no blank page: the ABSTRACT is followed by the section break, not by a page break as well
    body = list(document.element.body)
    toc = next(k for k, el in enumerate(body) if "".join(t.text or "" for t in el.iter(qn("w:t"))) == "ЗМІСТ")
    assert body[toc - 1].find(".//" + qn("w:sectPr")) is not None
    assert body[toc - 2].find(".//" + qn("w:br")) is None

    tex = build_tex_document(report, to_latex_body(report))
    assert "\\thispagestyle{empty}\n\\begin{center}\\textbf{РЕФЕРАТ}" in tex
    assert "\\thispagestyle{empty}\n\\tableofcontents" not in tex


def test_english_abstract_only_where_it_belongs():
    assert not course_pages.english_abstract(_report())                    # not asked, not written
    assert course_pages.english_abstract(_report(meta={"abstract_en": "Text."}))     # written: there
    assert not course_pages.english_abstract(_report(language="en", standard="intl",
                                                     format_profile=_profile("nure-sp-master-2021")))
    assert not course_pages.english_abstract(_report(kind="course", format_profile=_profile("nure-sp-master-2021")))
    # a course work: numbers from ЗМІСТ instead of the РЕФЕРАТ it has not got
    course = _report(kind="course", format_profile=_profile("nure-mte-bachelor-2020"))
    assert course_pages.numbers_start(course) == "contents"
    assert course_pages.numbers_start(_report(kind="course", meta={"task_sheet": True, "no_toc": True},
                                              format_profile=_profile("nure-mte-bachelor-2020"))) == "body"
