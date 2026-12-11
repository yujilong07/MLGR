"""The text of an uploaded methodology (PDF or DOCX), as numbered sentences in parts for the model.

Nothing is filtered out: the sentences together are the whole text, in order."""
import io
import re

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 400_000          # about 200 pages
PART_CHARS = 6000          # ~2500 tokens: with the instructions and the answer, under 8000 a minute


class TextError(ValueError):
    pass


def _pdf_text(data: bytes) -> tuple[str, int]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, ValueError, KeyError, TypeError) as ex:
        raise TextError("Не вдалося прочитати PDF — збережіть його ще раз або завантажте DOCX") from ex
    return "\n\n".join(pages), len(pages)


def _docx_text(data: bytes) -> tuple[str, int]:
    from docx import Document

    try:
        document = Document(io.BytesIO(data))
    except Exception as ex:   # python-docx raises many kinds for a broken file
        raise TextError("Не вдалося прочитати DOCX — збережіть його ще раз у Word") from ex
    lines = []
    body = document.element.body
    # paragraphs and tables in the order they stand in the document
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            lines.append("".join(t.text or "" for t in child.iter() if t.tag.endswith("}t")))
        elif tag == "tbl":
            for row in child.iter():
                if row.tag.endswith("}tr"):
                    cells = []
                    for cell in row:
                        if cell.tag.endswith("}tc"):
                            cells.append(" ".join("".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                                                  for p in cell if p.tag.endswith("}p")).strip())
                    lines.append(" | ".join(cells))
    text = "\n".join(lines)
    return text, max(1, round(len(text) / 1800))   # a page of a methodology is about 1800 characters


def extract_text(data: bytes, filename: str) -> tuple[str, int]:
    """(text, pages) of a PDF or DOCX file."""
    if len(data) > MAX_FILE_BYTES:
        raise TextError("Файл більший за 15 МБ")
    name = (filename or "").lower()
    if data[:5] == b"%PDF-" or name.endswith(".pdf"):
        text, pages = _pdf_text(data)
    elif data[:2] == b"PK" or name.endswith(".docx"):
        text, pages = _docx_text(data)
    else:
        raise TextError("Потрібен файл PDF або DOCX")
    text = normalize(text)
    if len(re.sub(r"\W", "", text)) < 200:
        raise TextError("У файлі майже немає тексту. Якщо це скан, потрібен PDF з текстом або DOCX")
    if len(text) > MAX_TEXT_CHARS:
        raise TextError("Документ задовгий: методичка має бути до 200 сторінок")
    return text, pages


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("­", "").replace("\x00", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pieces(paragraph: str, limit: int) -> list[str]:
    """A paragraph longer than a part: cut between sentences, then between words."""
    if len(paragraph) <= limit:
        return [paragraph]
    out, current = [], ""
    for sentence in re.split(r"(?<=[.!?;:])\s+", paragraph):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            if current:
                out.append(current)
                current = ""
            out.append(sentence[:cut])
            sentence = sentence[cut:].lstrip()
        if current and len(current) + 1 + len(sentence) > limit:
            out.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        out.append(current)
    return out


_HEADING = re.compile(r"^(\d+(\.\d+)*\.?\s+\S|(ДОДАТОК|ADDENDUM|APPENDIX|APPENDICE|PRÍLOHA)\b)", re.I)
_ITEM = re.compile(r"^([‒–—•\-]|[a-zа-яіїєґ]\)|\d+\))\s")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[«\"(]?[A-ZА-ЯІЇЄҐ0-9])")
# words of an obligation, permission or prohibition: such a sentence is never
# set aside without the model, and an "info" or "none" answer for it is asked about again
RULE_WORDS = re.compile(
    r"\b(слід|треба|потрібно|необхідно|повин\w*|мають|має|допуска\w*|дозволя\w*|забороня\w*|не можна|"
    r"рекоменд\w*|нумеру\w*|розміщу\w*|ставлять|пишуть|друку\w*|виконують|подають|оформлю\w*|"
    r"must|should|shall|required|allowed|deve|devono|si consiglia|"
    r"\w{3,}(ють|ять))\b", re.I)            # "відділяють", "наводять": how Ukrainian rules are put

MAX_SEGMENT = 900
_SHORT_END = re.compile(r"(?:^|[\s(.])\w{1,2}\.$")


def _is_heading(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    upper = bool(letters) and sum(c.isupper() for c in letters) / len(letters) > 0.8 and len(line) < 150
    return upper or (bool(_HEADING.match(line)) and len(line) < 150 and not line.endswith((".", ";", ",")))


def segments(text: str) -> list[str]:
    """The text as sentences (and headings, list items, table rows) in order. Lines of a PDF
    paragraph are joined first; nothing is left out."""
    out, buf = [], ""

    def flush():
        nonlocal buf
        if buf.strip():
            joined = []
            for sentence in _SENTENCE_END.split(buf.strip()):
                # not after an initial or a short abbreviation («Іванов І. І.», «ім.», «с. 5»)
                if joined and _SHORT_END.search(joined[-1]) and len(joined[-1]) + len(sentence) < MAX_SEGMENT:
                    joined[-1] += " " + sentence
                else:
                    joined.append(sentence)
            for sentence in joined:
                out.extend(_pieces(sentence, MAX_SEGMENT))
        buf = ""

    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            flush()
            continue
        # a line in capitals inside a quote that is still open («СКОРОЧЕННЯ ТА / УМОВНІ ПОЗНАКИ») goes on
        heading = _is_heading(line) and buf.count("«") <= buf.count("»")
        if heading or _ITEM.match(line) or " | " in line:
            flush()
        buf = f"{buf} {line}" if buf else line
        if heading or " | " in line or line.endswith((".", ";", ":", "!", "?")):
            flush()
    flush()
    return [s for s in out if s.strip()]


# what no rule looks like: contents lines, bibliographic samples, the imprint of the edition
_CONTENTS = re.compile(r"[.…·]{6,}")
_BIBLIO = re.compile(
    r"\b\d+\s*с\.|(?:^|\s)[СC]\.\s*\d|\b[ТВ]\.\s*\d|\bВип\.|\bвип\.|№\s*\d|ISBN|ISSN|URL|https?://|"
    r"Режим доступу|\bdoi\b|навч\.\s*посіб|монографія|\b[А-ЯІЇЄҐA-Z]\.\s?[А-ЯІЇЄҐA-Z]\.|"
    r"[А-ЯІЇЄҐA-Z][\w'’-]+\s?:\s?[^,:]{1,40},\s*(?:19|20)\d\d")
_IMPRINT = re.compile(r"УДК|ББК|Підп\.?\s*до\.?\s*друку|Формат\s*\d+\s*[xх×]|Ум\.\s*друк|Обл\.-вид|"
                      r"Тираж|Наклад|Зам\.\s*№|Упорядник|Рецензент|Затверджено|Протокол\s*№", re.I)


_CONTENTS_TITLES = {"ЗМІСТ", "CONTENTS", "TABLE OF CONTENTS", "INDICE", "SOMMARIO", "OBSAH", "СОДЕРЖАНИЕ"}


def _no_rule_by_look(sentence: str) -> bool:
    if RULE_WORDS.search(sentence):
        return False
    letters = sum(c.isalpha() for c in sentence)
    return letters <= 3 or bool(_CONTENTS.search(sentence) or _BIBLIO.search(sentence) or _IMPRINT.search(sentence))


def set_aside(sentences: list[str]) -> list[int]:
    """Numbers (1-based) of the sentences that are plainly no instruction: a contents line, a sample
    bibliographic entry, the imprint, a page number. They are not sent to the model but are listed for
    the student with the others that are no instructions. A sentence with a word of a rule never is."""
    marked = [_no_rule_by_look(s) for s in sentences]
    # the title page and what else comes before the contents: the ministry, the university, the title
    contents = next((k for k, s in enumerate(sentences[:80]) if s.strip().strip(".").upper() in _CONTENTS_TITLES), None)
    for k in range(contents or 0):
        if not RULE_WORDS.search(sentences[k]):
            marked[k] = True
    # a short piece of a sample between two others (a journal's name inside an entry)
    for k in range(1, len(sentences) - 1):
        if not marked[k] and marked[k - 1] and marked[k + 1] and len(sentences[k]) < 80 \
                and not RULE_WORDS.search(sentences[k]):
            marked[k] = True
    return [k + 1 for k, on in enumerate(marked) if on]


def group(sentences: list[str], limit: int = PART_CHARS, numbers: list[int] | None = None) -> list[list[int]]:
    """The sentences to read (all, or the given numbers) in parts of at most `limit` characters."""
    numbers = list(range(1, len(sentences) + 1)) if numbers is None else numbers
    parts, current, size = [], [], 0
    for k in numbers:
        length = len(sentences[k - 1]) + 8
        if current and size + length > limit:
            parts.append(current)
            current, size = [], 0
        current.append(k)
        size += length
    if current:
        parts.append(current)
    return parts

