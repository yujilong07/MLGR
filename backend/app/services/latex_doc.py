"""LaTeX mode: the report content as LaTeX source and back.

    to_latex_body(report, images)  -> the editable part (no preamble / title page)
    parse_latex_body(source, kind) -> sections, goal / introduction, conclusion,
                                      bibliography, figure placement, warnings
    export_tex_zip(report, images) -> main.tex (preamble + title page + body) and images/

There is no TeX on the server: the source is parsed into the same structure the form
edits, and the .docx / PDF are built from that. Only a practical subset is understood
(sections, paragraphs, $...$, equation-like environments, lstlisting / verbatim / minted,
figure + \\includegraphics, itemize / enumerate, thebibliography); anything else is
simplified to its text and reported in `warnings`."""
import io
import os
import re
import zipfile

from app.services.content import (
    MAX_DEPTH, abbreviation_rows, bind_units, children, extra_indents, formula_numbered, formula_rows, item_blocks, main_and_appendices, split_inline, table_header_rows, table_rows,
)
from app.services import locale as doc_locale
from app.services.report_outline import doc_style, is_essay, is_where_line, section_conclusions, text_lines
from app.services.course_pages import (
    abstract_counts_line, abstract_keywords, abstract_paragraphs, english_abstract, is_thesis, numbers_start,
    wants_toc,
)
from app.services.templates import resolve_title_page

# ── text escaping ────────────────────────────────────────────────────────────

_ESCAPES = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "$": r"\$",
    "\u00a0": "~",                       # a no-break space (bind_units)
}


def escape_text(text: str) -> str:
    return "".join(_ESCAPES.get(ch, ch) for ch in text)


def inline_to_latex(line: str) -> str:
    """Plain line with $...$ formulas -> LaTeX (text escaped, formulas kept)."""
    return "".join(f"${v}$" if kind == "math" else escape_text(bind_units(v)) for kind, v in split_inline(line))


# lstlisting names; javascript / typescript / css are defined in the exported preamble
_LST_LANG = {"python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "java": "Java",
             "cpp": "C++", "c": "C", "sql": "SQL", "bash": "bash", "html": "HTML", "css": "CSS"}
_LANG_FROM_LST = {v.lower(): k for k, v in _LST_LANG.items()} | {"sh": "bash", "shell": "bash", "c++": "cpp", "js": "javascript"}


def _image_name(img) -> str:
    return f"img-{img.id}"


# ── structure -> LaTeX ───────────────────────────────────────────────────────

def _blocks_to_latex(item, figures, where_flush=False) -> list[str]:
    out = []
    previous = None
    for block in item_blocks(item):
        kind = block["type"]
        if kind == "text":
            lines = _paragraphs(block.get("text"))
            # «де …» under a formula without the paragraph indent
            if where_flush and previous == "formula" and lines and is_where_line(lines[0]):
                lines[0] = "\\noindent " + lines[0]
            out += lines
        elif kind == "code" and (block.get("code") or "").strip():
            lang = _LST_LANG.get(block.get("language") or "python", "Python")
            code = block["code"].replace("\r\n", "\n").rstrip("\n")
            out.append(f"\\begin{{lstlisting}}[language={lang}]\n{code}\n\\end{{lstlisting}}")
        elif kind == "formula" and (block.get("latex") or "").strip():
            out.append(_formula_to_latex(block))
        elif kind == "table":
            out.append(_table_to_latex(block))
        previous = kind
    for img in figures:
        if getattr(img, "full_page", False):        # a page of a document in an appendix
            out.append(f"\\mlgrpage{{{_image_name(img)}}}")
            continue
        legend = "".join(f"  \\mlgrlegend{{{inline_to_latex(line)}}}\n"
                         for line in text_lines(getattr(img, "legend", "") or ""))
        out.append(
            "\\begin{figure}[h]\n  \\centering\n"
            f"  \\includegraphics[width=0.8\\textwidth]{{{_image_name(img)}}}\n"
            + legend +
            f"  \\caption{{{inline_to_latex(img.caption or '')}}}\n\\end{{figure}}"
        )
    return out


def _table_to_latex(block) -> str:
    """A longtable: it may go on to the next page, where \\mlgrcont («Продовження таблиці N»)
    and the header rows are repeated (ДСТУ 3008). \\mlgrcaption is the caption from the left
    margin (longtable's \\caption is centred on the table); longtable itself counts the table."""
    rows = table_rows(block)
    if not rows:
        return ""
    header = max(1, table_header_rows(block, rows))
    line = lambda row: "  " + " & ".join(inline_to_latex(c) for c in row) + " \\\\ \\hline"
    head = "\n".join(line(row) for row in rows[:header])
    spec = "|" + "l|" * len(rows[0])
    caption = inline_to_latex((block.get("caption") or "").strip())
    label = lambda text: f"  \\multicolumn{{{len(rows[0])}}}{{@{{}}l@{{}}}}{{{text}}} \\\\\n  \\hline\n"
    return (f"\\begin{{longtable}}{{{spec}}}\n" + label(f"\\mlgrcaption{{{caption}}}") + head
            + "\n  \\endfirsthead\n" + label("\\mlgrcont") + head
            + "\n  \\endhead\n" + "\n".join(line(row) for row in rows[header:]) + "\n\\end{longtable}")


def _item_to_latex(item, path, depth, by_path, where_flush=False) -> list[str]:
    cmd = {1: "section", 2: "subsection", 3: "subsubsection", 4: "paragraph"}[depth]
    out = [f"\\{cmd}{{{inline_to_latex((item.get('title') or '').strip())}}}"]
    out += _blocks_to_latex(item, by_path.get(path, []), where_flush)
    if depth < MAX_DEPTH:
        for k, sub in enumerate(children(item)):
            out += _item_to_latex(sub, f"{path}.{k}", depth + 1, by_path, where_flush)
    return out


def _paragraphs(text) -> list[str]:
    """A paragraph per line; an item of a nested list starts \\parindent further per level."""
    lines = [line.strip() for line in (text or "").split("\n") if line.strip()]
    return [("\\hspace*{%s\\parindent}" % (extra if extra > 1 else "") if extra else "") + inline_to_latex(line)
            for line, extra in zip(lines, extra_indents(lines))]


def to_latex_body(report, images=None) -> str:
    by_path = {}
    for img in sorted(images or [], key=lambda i: (i.position or 0, i.id or 0)):
        by_path.setdefault(img.section_path, []).append(img)

    parts = []
    loc = doc_locale.of_report(report)
    words = loc.text
    where_flush = not loc.layout.formula_where_indent
    meta = getattr(report, "meta", None) or {}
    abbreviations = (meta.get("abbreviations") or "").strip() if isinstance(meta, dict) else ""
    rows = abbreviation_rows(abbreviations)
    if rows and is_essay(report):
        # a column in alphabetical order: the abbreviation on the left, what it stands for on the right
        lines = "\n".join(f"  {inline_to_latex(a)} & {inline_to_latex(b)} \\\\" for a, b in rows)
        parts += [f"\\section*{{{words['abbreviations']}}}",
                  "\\noindent\\begin{tabular}{@{}p{0.3\\textwidth}p{0.66\\textwidth}@{}}\n" + lines + "\n\\end{tabular}"]
    if is_essay(report):
        parts += [f"\\section*{{{words['introduction']}}}", *_paragraphs(getattr(report, "introduction", ""))]
    else:
        parts += [f"\\section*{{{words['goal']}}}", *_paragraphs(report.goal)]

    main, appendices = main_and_appendices(report.sections)
    for n, (idx, section) in enumerate(main, start=1):
        parts += _item_to_latex(section, str(idx), 1, by_path, where_flush)
        conclusions = section_conclusions(report, section)
        if conclusions:
            title = f"{words['section_conclusions']} {n}"
            parts += [f"\\subsection*{{{title}}}\n\\addcontentsline{{toc}}{{subsection}}{{{title}}}",
                      *_paragraphs(conclusions)]

    parts += [f"\\section*{{{words['conclusions']}}}", *_paragraphs(report.conclusion)]

    refs = [r for r in (getattr(report, "bibliography", None) or []) if (r or "").strip()]
    if refs or is_essay(report):
        items = "\n".join(f"  \\bibitem{{{n}}} {escape_text(r.strip())}" for n, r in enumerate(refs, start=1))
        parts.append(f"\\begin{{thebibliography}}{{99}}\n{items}\n\\end{{thebibliography}}")

    if appendices:
        parts.append("\\appendix")
        for idx, section in appendices:
            parts += _item_to_latex(section, str(idx), 1, by_path)
    return "\n\n".join(parts) + "\n"


def _formula_to_latex(block: dict) -> str:
    """equation; a formula of several lines is align (at &) or gather with its number on the
    last line only (methodology: «у багаторядкових — на рівні останнього рядка»)."""
    numbered = formula_numbered(block)
    rows = formula_rows(block["latex"])
    if not rows:
        env = "equation" if numbered else "equation*"
        return f"\\begin{{{env}}}\n  {block['latex'].strip()}\n\\end{{{env}}}"
    env = ("align" if len(rows[0]) == 2 else "gather") + ("" if numbered else "*")
    lines = [" & ".join(row) for row in rows]
    body = " \\\\\n  ".join(line + (" \\nonumber" if numbered and k < len(lines) - 1 else "")
                              for k, line in enumerate(lines))
    return f"\\begin{{{env}}}\n  {body}\n\\end{{{env}}}"


# ── LaTeX -> structure ───────────────────────────────────────────────────────

_MATH_ENVS = {"equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*",
              "displaymath", "eqnarray", "eqnarray*"}
_CODE_ENVS = ("lstlisting", "verbatim", "minted", "Verbatim")
_DROP_ENVS = {"titlepage", "abstract"}
_SPECIAL_TITLES = {
    "мета роботи": "goal", "мета": "goal",
    "вступ": "introduction",
    "висновки": "conclusion", "висновок": "conclusion",
    "перелік посилань": "references", "список літератури": "references", "література": "references",
    "список використаних джерел": "references", "список використаної літератури": "references",
    "перелік джерел посилання": "references",
    "скорочення та умовні позначення": "abbreviations", "скорочення та умовні познаки": "abbreviations", "перелік скорочень": "abbreviations",
    "скорочення": "abbreviations",
    # English and Italian works
    "aim": "goal", "aim of the work": "goal", "objective": "goal", "objectives": "goal", "goal": "goal",
    "obiettivo": "goal", "obiettivi": "goal", "scopo": "goal", "scopo dell'esperienza": "goal",
    "introduction": "introduction", "introduzione": "introduction",
    "conclusions": "conclusion", "conclusion": "conclusion", "conclusioni": "conclusion", "conclusione": "conclusion",
    "references": "references", "bibliography": "references", "bibliografia": "references",
    "riferimenti": "references", "riferimenti bibliografici": "references",
    "abbreviations": "abbreviations", "abbreviazioni": "abbreviations", "list of abbreviations": "abbreviations",
    # Slovak works
    "cieľ práce": "goal", "cieľ": "goal", "ciele práce": "goal", "úvod": "introduction",
    "záver": "conclusion", "závery": "conclusion",
    "zoznam použitej literatúry": "references", "zoznam literatúry": "references", "literatúra": "references",
    "zoznam bibliografických odkazov": "references",
    "zoznam skratiek a značiek": "abbreviations", "zoznam skratiek": "abbreviations",
}
_NOISE = re.compile(
    r"\\(maketitle|tableofcontents|newpage|clearpage|pagebreak|noindent|centering|"
    r"bigskip|medskip|smallskip|hfill|vfill|indent|par(?![a-z]))\b\s*"
    r"|\\(label|vspace\*?|hspace\*?|addcontentsline|setcounter|thispagestyle|pagestyle)\s*(\{[^{}]*\}\s*)+"
)
_CHAPTER_CONCLUSIONS = re.compile(r"(висновки до розділу|conclusions to chapter|conclusioni del capitolo|zhrnutie kapitoly)\s*\d*\.?$",
                                  re.I)
_HEADING_CMD = {2: "\\subsection", 3: "\\subsubsection", 4: "\\paragraph"}
_FORMAT_CMDS = ("textbf", "textit", "emph", "underline", "texttt", "textrm", "textsc", "textsf", "mbox", "text")


def _match_brace(s: str, start: int) -> int:
    """Index just after the "}" closing the "{" at s[start]; -1 when unbalanced."""
    depth, i = 0, start
    while i < len(s):
        ch = s[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _braced_arg(s: str, pos: int) -> tuple[str, int]:
    """(content, end) of the {...} argument starting at or after pos (skipping spaces / [opts])."""
    while pos < len(s) and s[pos] in " \t\n":
        pos += 1
    if pos < len(s) and s[pos] == "[":
        close = s.find("]", pos)
        pos = close + 1 if close != -1 else pos
        while pos < len(s) and s[pos] in " \t\n":
            pos += 1
    if pos >= len(s) or s[pos] != "{":
        return "", pos
    end = _match_brace(s, pos)
    if end == -1:
        return s[pos + 1:], len(s)
    return s[pos + 1:end - 1], end


def _flatten_env(body: str) -> str:
    """Text of an unsupported environment (tables: one line per row, cells joined by " | ")."""
    body = re.sub(r"^\s*\[[^\]]*\]", "", body)                               # [h] placement
    body = re.sub(r"\\(begin|end)\{[^{}]*\}(\[[^\]]*\])?(\{[^{}]*\})?", " ", body)
    body = re.sub(r"\\(hline|toprule|midrule|bottomrule|centering)|\\cline\{[^{}]*\}", " ", body)
    body = re.sub(r"\\caption\s*\{([^{}]*)\}", r"\n\n\1\n\n", body)
    rows = [" | ".join(c.strip() for c in row.split("&")) for row in body.split("\\\\")]
    return "\n\n".join(r for r in rows if r.strip())


def _strip_comments(s: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", s)


class _Parser:
    def __init__(self, kind: str, image_ids: set[int]):
        self.kind = kind
        self.image_ids = image_ids
        self.warnings: list[str] = []
        self.front: list[str] = []          # goal (lab) / introduction (essay)
        self.conclusion: list[str] = []
        self.references: list[str] = []
        self.sections: list[dict] = []
        self.figures: list[dict] = []        # {image_id, section_path, position, caption}
        self.target = "front"                # front | abbreviations | conclusion | references | section
        self.abbreviations: list[str] = []
        self.in_appendix = False             # after \\appendix every \\section is an appendix
        self.code_blocks: list[tuple[str, str]] = []

    # warnings are shown to the user; keep each one once
    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)

    # ── inline text ──
    def text_to_plain(self, s: str) -> str:
        """LaTeX paragraph -> our plain line (inline math kept as $...$)."""
        s = re.sub(r"\\\((.+?)\\\)", lambda m: f"${m.group(1)}$", s, flags=re.S)
        out = []
        for kind, value in split_inline(s.replace("\\$", "\x01")):
            if kind == "math":
                out.append(f"${' '.join(value.split())}$")
            else:
                out.append(self._unlatex(value.replace("\x01", "\\$")))
        return " ".join("".join(out).split())

    def _unlatex(self, s: str) -> str:
        if re.search(r"\\(textbf|textit|emph|underline|textsc)\b", s):
            self.warn("Жирний, курсив і підкреслення (\\textbf, \\emph, ...) у документі не зберігаються — лишається звичайний текст")
        for _ in range(5):  # nested \textbf{\emph{..}}
            new = re.sub(r"\\(" + "|".join(_FORMAT_CMDS) + r")\s*\{([^{}]*)\}", r"\2", s)
            if new == s:
                break
            s = new
        s = re.sub(r"\\cite\s*(\[[^\]]*\])?\{([^{}]*)\}", lambda m: f"[{m.group(2)}]", s)
        s = re.sub(r"\\(ref|eqref|pageref)\{([^{}]*)\}", r"\2", s)
        s = re.sub(r"\\url\{([^{}]*)\}", r"\1", s)
        s = re.sub(r"\\href\{([^{}]*)\}\{([^{}]*)\}", r"\2 (\1)", s)
        for latex, plain in ((r"\textbackslash{}", "\\"), (r"\textasciitilde{}", "~"), (r"\textasciicircum{}", "^"),
                             ("---", "—"), ("--", "–"), (r"\ldots", "…"), (r"\dots", "…"),
                             ("``", "«"), ("''", "»"), (r"\,", " "), (r"\;", " "), (r"\ ", " ")):
            s = s.replace(latex, plain)
        s = re.sub(r"(?<!\\)~", " ", s)
        s = re.sub(r"\\([&%#_{}$])", r"\1", s)
        unknown = re.findall(r"\\([a-zA-Z]+)", s)
        if unknown:
            self.warn("Команди " + ", ".join(sorted({f"\\{u}" for u in unknown})) + " не підтримуються — залишено лише їхній текст")
            s = re.sub(r"\\[a-zA-Z]+\*?\s*(\[[^\]]*\])?", "", s)
            s = s.replace("{", "").replace("}", "")
        return s

    def paragraphs(self, chunk: str) -> list[str]:
        chunk = chunk.replace("\\\\", "\n\n")
        return [p for p in (self.text_to_plain(para) for para in re.split(r"\n\s*\n", chunk)) if p]

    # ── targets ──
    def _deepest(self):
        """(item, path) of the innermost heading written so far."""
        i = len(self.sections) - 1
        item, path = self.sections[i], str(i)
        while item["subsections"]:
            k = len(item["subsections"]) - 1
            item, path = item["subsections"][k], f"{path}.{k}"
        return item, path

    def current_item(self):
        if self.target != "section" or not self.sections:
            return None
        return self._deepest()[0]

    def current_path(self):
        if self.target != "section" or not self.sections:
            return None
        return self._deepest()[1]

    def add_block(self, block):
        if self.target == "chapter_conclusions":
            section = self.sections[-1]
            if block["type"] == "text":
                section["conclusions"] = "\n".join(filter(None, [section.get("conclusions", ""), block["text"]]))
            else:
                self.warn("У висновках до розділу — лише текст; решту пропущено")
            return
        item = self.current_item()
        if item is not None:
            if block["type"] == "text" and item["blocks"] and item["blocks"][-1]["type"] == "text":
                item["blocks"][-1]["text"] += "\n" + block["text"]
            else:
                item["blocks"].append(block)
            return
        # goal / introduction / conclusion are plain text fields
        dest = {"front": self.front, "conclusion": self.conclusion, "references": self.references,
                "abbreviations": self.abbreviations}[self.target]
        if block["type"] == "table" and self.target == "abbreviations":
            dest += [" – ".join(c for c in row if c.strip()) for row in block["rows"] if any(c.strip() for c in row)]
        elif block["type"] == "text":
            if self.target == "references":
                dest += [re.sub(r"^\s*\d+[.)]\s*", "", l) for l in block["text"].split("\n") if l.strip()]
            else:
                dest += block["text"].split("\n")
        elif block["type"] == "formula":
            dest.append(f"${block['latex']}$")
        else:
            self.warn("Код поза розділами (у меті, вступі чи висновках) не підтримується — його пропущено")

    def add_text(self, chunk):
        paras = self.paragraphs(chunk)
        if paras:
            self.add_block({"type": "text", "text": "\n".join(paras)})

    def heading(self, level, starred, title_src):
        title = self.text_to_plain(title_src)
        special = _SPECIAL_TITLES.get(title.strip().lower().rstrip("."))
        if self.target == "chapter_conclusions":
            self.target = "section"
        if level == 2 and self.kind == "thesis" and self.sections and self.target == "section" \
                and not self.in_appendix and _CHAPTER_CONCLUSIONS.match(title.strip()):
            self.target = "chapter_conclusions"      # «Висновки до розділу N»: the chapter's own field
            return
        if level == 1 and special:
            if special in ("goal", "introduction"):
                self.target = "front"
            else:
                self.target = special
            return
        if level == 1:
            if starred and not self.in_appendix:
                self.warn(f"\\section*{{{title}}} у документі буде пронумеровано як звичайний розділ")
            section = {"title": title, "blocks": [], "subsections": []}
            if self.in_appendix:
                section["appendix"] = True
            self.sections.append(section)
            self.target = "section"
        else:            # \subsection 2, \subsubsection 3, \paragraph 4 (a підпункт, 1.1.1.1)
            if not self.sections or self.target != "section":
                self.warn("Підрозділ до першого \\section — створено розділ без назви")
                self.sections.append({"title": "", "blocks": [], "subsections": []})
                self.target = "section"
            parent = self.sections[-1]
            for depth in range(2, level):
                if not parent["subsections"]:
                    self.warn(f"{_HEADING_CMD[level]} без {_HEADING_CMD[depth]} — створено рівень без назви")
                    parent["subsections"].append({"title": "", "blocks": [], "subsections": []})
                parent = parent["subsections"][-1]
            parent["subsections"].append({"title": title, "blocks": [], "subsections": []})

    @staticmethod
    def formula(latex, numbered):
        block = {"type": "formula", "latex": " ".join(latex.split())}
        if not numbered:
            block["numbered"] = False
        return block

    def figure(self, body):
        names = re.findall(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}", body)
        cap_pos = body.find("\\caption")
        caption = None
        if cap_pos != -1:
            caption_src, _ = _braced_arg(body, cap_pos + len("\\caption"))
            caption = self.text_to_plain(caption_src)
        legend, pos = [], 0
        while (at := body.find("\\mlgrlegend", pos)) != -1:
            line, pos = _braced_arg(body, at + len("\\mlgrlegend"))
            legend.append(self.text_to_plain(line))
        for name in names:
            self.place_image(name, caption, "\n".join(l for l in legend if l))

    def place_image(self, name, caption, legend=None):
        m = re.search(r"img-(\d+)", name)
        if not m or int(m.group(1)) not in self.image_ids:
            self.warn(f"Зображення «{name}» не знайдено серед завантажених — додайте його кнопкою «Рисунок»")
            return
        path = self.current_path()
        if path is None:
            self.warn("Рисунок поза розділом не підтримується — перенесіть його в розділ")
            return
        position = sum(1 for f in self.figures if f["section_path"] == path)
        self.figures.append({"image_id": int(m.group(1)), "section_path": path, "position": position,
                             "caption": caption, "legend": legend})

    def table(self, env, body):
        """table (with \\caption) around a tabular, or a bare tabular / longtable."""
        caption = ""
        if env.startswith("table"):
            cap = body.find("\\caption")
            if cap != -1:
                caption = self.text_to_plain(_braced_arg(body, cap + len("\\caption"))[0])
            inner = re.search(r"\\begin\{(tabularx?|longtable|tabular\*)\}(.*?)\\end\{\1\}", body, flags=re.S)
            if not inner:
                self.add_text(_flatten_env(body))
                return
            env, body = inner.group(1), inner.group(2)
        # column spec ({|l|c|}; tabularx has the width first)
        pos = 0
        for _ in range(2 if env in ("tabularx", "tabular*") else 1):
            _, pos = _braced_arg(body, pos)
        body = body[pos:]
        if env == "longtable":
            # the header repeated on the next pages (\\endfirsthead … \\endhead) is not a row of the table
            first = body.find("\\endfirsthead")
            head_end = body.find("\\endhead", first) if first != -1 else -1
            if head_end != -1:
                body = body[:first] + body[head_end + len("\\endhead"):]
            cmd = "\\mlgrcaption" if "\\mlgrcaption" in body else "\\caption"
            cap = body.find(cmd)
            if cap != -1:            # the caption's row is not a row of the table either
                text, end = _braced_arg(body, cap + len(cmd))
                caption = caption or self.text_to_plain(text)
                start = body.rfind("\\\\", 0, cap)
                row_end = re.compile(r"\\\\(?:\[[^\]]*\])?").search(body, end)
                body = body[:start + 2 if start != -1 else 0] + body[row_end.end() if row_end else end:]
        body = re.sub(r"\\(hline|toprule|midrule|bottomrule|endhead|endfirsthead|endfoot|endlastfoot)\b|\\cline\{[^{}]*\}", " ", body)
        rows = []
        for raw in re.split(r"\\\\(?:\[[^\]]*\])?", body):
            if not raw.strip():
                continue
            cells = [self.text_to_plain(c) for c in re.split(r"(?<!\\)&", raw)]
            rows.append(cells)
        if rows:
            self.add_block({"type": "table", "caption": caption, "rows": rows, "header": 1})

    def list_env(self, env, body):
        items = [i.strip() for i in re.split(r"\\item\b", body)[1:]]
        lines = []
        for n, item in enumerate(items, start=1):
            text = " ".join(self.paragraphs(item))
            if text:
                lines.append(f"{n}. {text}" if env == "enumerate" else f"– {text}")
        if self.target == "references":
            self.references += [" ".join(self.paragraphs(i)) for i in items if i.strip()]
        elif lines:
            self.add_block({"type": "text", "text": "\n".join(lines)})

    def bibliography(self, body):
        body = re.sub(r"^\s*\{[^{}]*\}", "", body)  # {99}
        for item in re.split(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}", body)[1:]:
            text = " ".join(self.paragraphs(item))
            if text:
                self.references.append(text)

    # ── main loop ──
    _TOKEN = re.compile(
        r"\\(section|subsection|subsubsection|paragraph)(\*?)\s*(?=[\[{])"
        r"|\\begin\{([a-zA-Z]+\*?)\}"
        r"|\\\[|\$\$"
        r"|\x00CODE(\d+)\x00"
        r"|\\includegraphics|\\mlgrpage"
        r"|\\appendix\b"
    )

    def run(self, source: str):
        source = source.replace("\r\n", "\n")
        if "\\begin{document}" in source:
            source = source.split("\\begin{document}", 1)[1]
            source = source.split("\\end{document}", 1)[0]

        # code first: % and \ inside code are literal
        def keep_code(m):
            env, opts, body = m.group(1), m.group(2) or "", m.group(4)
            lang = "python"
            lm = re.search(r"language\s*=\s*\{?([\w+#]+)", opts)
            if env == "minted" and m.group(3):
                lang = m.group(3)
            elif lm:
                lang = lm.group(1)
            self.code_blocks.append((_LANG_FROM_LST.get(lang.lower(), "python"), body.strip("\n")))
            return f"\x00CODE{len(self.code_blocks) - 1}\x00"

        source = re.sub(
            r"\\begin\{(lstlisting|verbatim|minted|Verbatim)\}(\[[^\]]*\])?(?:\{([^{}]*)\})?(.*?)\\end\{\1\}",
            keep_code, source, flags=re.S)
        source = _strip_comments(source)
        source = _NOISE.sub("", source)

        pos = 0
        while True:
            m = self._TOKEN.search(source, pos)
            end_text = m.start() if m else len(source)
            if end_text > pos:
                self.add_text(source[pos:end_text])
            if not m:
                break
            pos = m.end()

            if m.group(1):  # heading
                level = {"section": 1, "subsection": 2, "subsubsection": 3}.get(m.group(1), 4)
                title, pos = _braced_arg(source, pos)
                self.heading(level, bool(m.group(2)), title)
            elif m.group(3):  # environment
                env = m.group(3)
                close = source.find(f"\\end{{{env}}}", pos)
                body = source[pos:close] if close != -1 else source[pos:]
                pos = close + len(f"\\end{{{env}}}") if close != -1 else len(source)
                if env in _MATH_ENVS:
                    # equation* (and \notag) is a formula without a number; in align / gather /
                    # eqnarray \nonumber drops the number of one line, so a line left without it numbers the formula
                    tags = len(re.findall(r"\\(?:nonumber|notag)\b", body))
                    lines = len([row for row in formula_rows(f"\\begin{{aligned}}{body}\\end{{aligned}}") or [body]])
                    per_line = env.startswith(("align", "gather", "eqnarray"))
                    numbered = (not env.endswith("*") and env != "displaymath"
                                and (tags == 0 or per_line and tags < lines))
                    latex = re.sub(r"\\(label|nonumber|notag)(\{[^{}]*\})?", "", body).strip()
                    if env.startswith(("align", "eqnarray")) or "\\\\" in latex and env.startswith(("gather", "multline")):
                        latex = f"\\begin{{aligned}}{latex}\\end{{aligned}}"
                    if latex:
                        self.add_block(self.formula(latex, numbered))
                elif env == "figure" or env == "figure*":
                    self.figure(body)
                elif env in ("itemize", "enumerate"):
                    self.list_env(env, body)
                elif env == "thebibliography":
                    self.bibliography(body)
                elif env in _DROP_ENVS:
                    continue
                elif env in ("center", "flushleft", "flushright", "quote", "quotation"):
                    self.add_text(body)
                elif env in ("table", "table*", "tabular", "tabularx", "tabular*", "longtable"):
                    self.table(env, body)
                else:
                    self.warn(f"Оточення {env} не підтримується — збережено лише його текст")
                    self.add_text(_flatten_env(body))
            elif m.group(0) in ("\\[", "$$"):
                closer = "\\]" if m.group(0) == "\\[" else "$$"
                close = source.find(closer, pos)
                latex = source[pos:close] if close != -1 else source[pos:]
                pos = close + len(closer) if close != -1 else len(source)
                if latex.strip():               # \[ … \] and $$ … $$: no number, as in LaTeX
                    self.add_block(self.formula(latex, False))
            elif m.group(4) is not None:  # code
                lang, code = self.code_blocks[int(m.group(4))]
                self.add_block({"type": "code", "code": code, "language": lang})
            elif m.group(0).startswith("\\appendix"):
                self.in_appendix = True
            else:  # bare \includegraphics in the text
                name, pos = _braced_arg(source, pos)
                self.place_image(name, None)

    def result(self):
        def clean(item):
            item["blocks"] = [b for b in item["blocks"] if not (b["type"] == "text" and not b["text"].strip())]
            item["subsections"] = [clean(sub) for sub in item.get("subsections") or []]
            return item
        sections = [clean(s) for s in self.sections]
        front = "\n".join(l for l in self.front if l.strip())
        return {
            "sections": sections,
            "abbreviations": "\n".join(l for l in self.abbreviations if l.strip()),
            "goal" if self.kind not in ("essay", "course", "thesis") else "introduction": front,
            "conclusion": "\n".join(l for l in self.conclusion if l.strip()),
            "bibliography": self.references,
            "figures": self.figures,
            "warnings": self.warnings,
        }


def parse_latex_body(source: str, kind: str = "lab", image_ids=()) -> dict:
    parser = _Parser(kind, set(image_ids))
    parser.run(source or "")
    return parser.result()


# ── full document for Overleaf ───────────────────────────────────────────────

_PREAMBLE = r"""% Згенеровано MLGR. Компілювати XeLaTeX або LuaLaTeX
% (Overleaf: Menu -> Compiler -> XeLaTeX).
\documentclass[@@font@@pt,a4paper]{extarticle}
\usepackage{fontspec}
\IfFontExistsTF{Times New Roman}{\setmainfont{Times New Roman}}{%
  \IfFontExistsTF{Liberation Serif}{\setmainfont{Liberation Serif}}{\setmainfont{CMU Serif}}}
\IfFontExistsTF{Courier New}{\setmonofont{Courier New}}{%
  \IfFontExistsTF{Liberation Mono}{\setmonofont{Liberation Mono}}{\setmonofont{CMU Typewriter Text}}}
\usepackage{polyglossia}
\setdefaultlanguage{@@language@@}
\usepackage[@@geometry@@,headsep=5mm]{geometry}
\usepackage{setspace}
@@spacing@@
\usepackage{indentfirst}
\setlength{\parindent}{@@indent@@cm}@@ragged@@@@hyphenation@@
\setlength{\parskip}{0pt}
\usepackage{amsmath,amssymb}
\usepackage{graphicx}
\graphicspath{{images/}}
% the explanatory data of a figure: under it, above its caption
\newcommand{\mlgrlegend}[1]{\par{\centering #1\par}}
% a page of a document inserted as an appendix: a page of its own, as large as the text area allows
\newcommand{\mlgrpage}[1]{\clearpage\noindent\includegraphics[width=\textwidth,height=0.97\textheight,keepaspectratio]{#1}\clearpage}
% a table goes on to the next page under «Продовження таблиці N» with its header repeated
\usepackage{longtable}
\setlength{\LTleft}{0pt}
\setlength{\LTright}{\fill}
\newcommand{\mlgrcont}{\hbox to 0pt{@@tablecont@@\hss}}
\newcommand{\mlgrcaption}[1]{\hbox to 0pt{\parbox[t]{\textwidth}{@@tablecapalign@@@@table@@~\thetable{}%
  \if\relax\detokenize{#1}\relax\else@@tablesep@@#1\fi}\hss}}
\usepackage{listings}
\lstset{basicstyle=\fontsize{@@codept@@}{@@codeline@@}\selectfont\ttfamily, breaklines=true, columns=fullflexible,
  keepspaces=true, showstringspaces=false, frame=none, xleftmargin=0pt}
\lstdefinelanguage{JavaScript}{morekeywords={function,return,var,let,const,if,else,for,while,class,new,import,export},
  sensitive=true, morecomment=[l]{//}, morecomment=[s]{/*}{*/}, morestring=[b]", morestring=[b]'}
\lstdefinelanguage{TypeScript}[]{JavaScript}{morekeywords={interface,type,implements}}
\lstdefinelanguage{CSS}{sensitive=false, morecomment=[s]{/*}{*/}}
\renewcommand{\lstlistingname}{@@listing@@}
\usepackage[labelsep=@@labelsep@@]{caption}
\captionsetup[figure]{name=@@figure@@}
\captionsetup[lstlisting]{singlelinecheck=false, justification=raggedright}
\usepackage{titlesec}
\titleformat{\section}{\normalfont\bfseries@@h1align@@}{\thesection}{0.5em}{@@upper@@}
\titleformat{\subsection}{\normalfont\bfseries}{@@subindent@@\thesubsection}{0.5em}{}
\titlespacing*{\section}{0pt}{0pt}{@@heading_after@@}
\titlespacing*{\subsection}{0pt}{0pt}{@@heading_after@@}
\titleformat{\subsubsection}{\normalfont\bfseries@@h3shape@@}{@@subindent@@\thesubsubsection}{0.5em}{}
\titlespacing*{\subsubsection}{0pt}{0pt}{0pt}
% a підпункт (1.1.1.1): numbered, not in the contents
\setcounter{secnumdepth}{4}
\setcounter{tocdepth}{3}
\titleformat{\paragraph}[hang]{\normalfont\bfseries@@h3shape@@}{@@subindent@@\theparagraph}{0.5em}{}
\titlespacing*{\paragraph}{0pt}{0pt}{0pt}
\captionsetup[table]{name=@@table@@, justification=@@tablejust@@, singlelinecheck=false, position=top@@tableindent@@}
% Appendices: "ДОДАТОК А" with the name on the next line, always from a new page
% (letters of ДСТУ 3008:2015: no Ґ, Є, З, І, Ї, Й, О, Ч, Ь)
\newcommand{\ukrappendix}[1]{@@letters@@}
\providecommand{\sectionbreak}{}
\makeatletter
\g@addto@macro\appendix{%
  \titleformat{\section}[display]{\normalfont\bfseries\filcenter}{@@appendix@@ \thesection}{0pt}{}%
  \renewcommand{\thesection}{\ukrappendix{\value{section}}}%
  \renewcommand{\sectionbreak}{\clearpage}}
\makeatother
@@section_break@@
\usepackage{fancyhdr}
\pagestyle{fancy}
\fancyhf{}
@@pagenumber@@
\renewcommand{\headrulewidth}{0pt}
\usepackage{tocloft}
\renewcommand{\cfttoctitlefont}{\hfill\bfseries}
\renewcommand{\cftaftertoctitle}{\hfill}
\renewcommand{\cftsecfont}{\normalfont}
\renewcommand{\cftsecpagefont}{\normalfont}
\renewcommand{\cftsecleader}{\cftdotfill{\cftdotsep}}
\renewcommand{\contentsname}{@@contents@@}
\renewcommand{\refname}{@@references_upper@@}
@@numbering@@
% Unnumbered sections (\section*) still go to the table of contents
\makeatletter
\let\mlgr@section\section
\renewcommand{\section}{\@ifstar{\mlgr@starsection}{\mlgr@section}}
\newcommand{\mlgr@starsection}[1]{\mlgr@section*{@@upper@@{#1}}\addcontentsline{toc}{section}{@@tocupper@@{#1}}}
\renewenvironment{thebibliography}[1]{\section*{@@references@@}\begin{enumerate}\setlength{\itemsep}{0pt}}{\end{enumerate}}
\renewcommand{\bibitem}[1]{\item}
\makeatother
"""


def _tex_line(text):
    return escape_text(text or "")


def _title_page_tex(report) -> str:
    """The report's title page template (services/templates.py) as a titlepage."""
    out, last_label = [], ""
    layout = doc_locale.of_report(report).layout
    small = lambda text: f"{{\\fontsize{{{layout.hint_pt}}}{{{layout.hint_pt + 1}}}\\selectfont {text}}}"
    for el in resolve_title_page(report):
        kind = el["t"]
        if kind == "line":
            text = _tex_line(el["text"]) or "~"
            if el["bold"] or el["size"] != layout.font_pt:
                text = f"{{\\fontsize{{{el['size']}}}{{{round(el['size'] * 1.25)}}}\\selectfont" + \
                       ("\\bfseries " if el["bold"] else " ") + text + "}"
            out.append(f"\\centerline{{{text}}}" if el["align"] == "center" else f"\\noindent {text}\\par")
        elif kind == "blank":
            out.append(f"\\vspace*{{{el['n']}\\baselineskip}}")
        elif kind == "field":
            label = el["label"] or (last_label if el.get("indent") else "")
            last_label = el["label"] or last_label
            shown = f"\\phantom{{{_tex_line(label)}}}" if el.get("indent") else _tex_line(label)
            out.append(f"\\noindent {shown} \\underline{{\\makebox[0.72\\textwidth]{{{_tex_line(el['value'])}}}}}\\par")
            if el.get("hint"):
                out.append(f"\\centerline{{{small(_tex_line(el['hint']))}}}")
        elif kind == "columns":
            col = lambda lines: "\\\\ ".join(_tex_line(t) for t in lines) or "~"
            out.append("\\noindent\\begin{tabular}{@{}p{0.48\\textwidth}p{0.48\\textwidth}@{}}\n"
                       f"{col(el['left'])} & {col(el['right'])}\n\\end{{tabular}}\\par")
        elif kind == "push":
            out.append("\\vfill")
    return "\\begin{titlepage}\n" + "\n".join(out) + "\n\\end{titlepage}\n"


_POLYGLOSSIA = {"uk": "ukrainian", "en": "english", "it": "italian", "sk": "slovak"}
_LABELSEP = {" – ": "endash", ": ": "colon", ". ": "period"}


def _locale_values(report) -> dict:
    """Preamble values for the report's language and formatting standard."""
    loc = doc_locale.of_report(report)
    words, layout = loc.text, loc.layout
    style = doc_style(report)
    top, _, bottom, left = layout.margins_mm
    upper = "\\MakeUppercase" if layout.h1_upper else ""
    letters = words["appendix_letters"]
    references = style.references_title
    return {
        "font": str(layout.font_pt),
        "language": _POLYGLOSSIA[loc.language],
        "geometry": f"left={left}mm,right={style.right_margin_mm}mm,top={top}mm,bottom={bottom}mm",
        "spacing": "\\doublespacing" if layout.line_spacing >= 2 else "\\onehalfspacing",
        "indent": str(layout.indent_cm),
        "ragged": "" if layout.justify else "\\raggedright\\setlength{\\parindent}{%scm}" % layout.indent_cm,
        "codept": str(layout.code_pt), "codeline": f"{layout.code_pt * 1.125:.1f}",
        "listing": words["listing"], "figure": words["figure"], "table": words["table"],
        "labelsep": _LABELSEP.get(layout.caption_sep, "endash"),
        "tablejust": "centering" if layout.table_caption_align == "center" else "raggedright",
        "tableindent": f", margin={{{layout.indent_cm}cm,0pt}}" if layout.table_caption_align == "indent" else "",
        "tablecapalign": {"center": "\\centering ", "indent": "\\hspace*{%scm}" % layout.indent_cm}.get(
            layout.table_caption_align, ""),
        "tablesep": escape_text(layout.caption_sep),
        "tablecont": ("\\hspace*{%scm}" % layout.indent_cm if layout.table_caption_align == "indent" else "")
                     + escape_text(words["table_continued"]).replace("\\{0\\}", "{0}").format("\\thetable{}"),
        # no word is hyphenated: the line is stretched instead
        "hyphenation": "" if layout.hyphenation else "\n\\hyphenpenalty=10000\n\\exhyphenpenalty=10000\n\\emergencystretch=3em",
        "tocupper": upper if layout.toc_upper else "",
        "h1align": "\\filcenter" if layout.h1_align == "center" else "",
        "upper": upper,
        "subindent": "\\hspace{%scm}" % layout.indent_cm if layout.sub_indent else "",
        "h3shape": "\\itshape" if layout.h3_italic else "",
        "letters": "\\ifcase#1" + "".join(f"\\or {ch}" for ch in letters) + "\\fi",
        "appendix": words["appendix"].upper() if layout.h1_upper and layout.appendix_upper else words["appendix"],
        "pagenumber": "\\fancyfoot[C]{\\thepage}" if layout.page_number == "bottom-center" else "\\fancyhead[R]{\\thepage}",
        "contents": words["contents"].upper() if layout.h1_upper else words["contents"],
        "references": references,
        "references_upper": references.upper() if layout.h1_upper else references,
    }


def _abstract_tex(report, body: str, english: bool = False, numbered: bool = False) -> str:
    """РЕФЕРАТ of a thesis, counted from the LaTeX itself; the pages are \\pageref to the end.
    english: its ABSTRACT in English; numbered: the page carries its number (course_pages.numbers_start)."""
    appendix = body.split("\\appendix", 1)
    counts = {
        "pages": 987654,
        "figures": len(re.findall(r"\\begin\{figure\*?\}", body)),
        "tables": len(re.findall(r"\\begin\{(?:table\*?|longtable)\}", body)),
        "sources": len(re.findall(r"\\bibitem\b", body)),
        "appendices": len(re.findall(r"\\section\*?\s*\{", appendix[1])) if len(appendix) > 1 else 0,
    }
    line = escape_text(abstract_counts_line(report, counts, "en" if english else "")).replace(
        "987654", "\\pageref{mlgr-end}")
    title = doc_locale.TEXT["en"]["abstract"] if english else doc_locale.of_report(report).text["abstract"]
    keywords = abstract_keywords(report, english)
    return (("" if numbered else "\\thispagestyle{empty}\n")
            + "\\begin{center}\\textbf{" + escape_text(title.upper()) + "}\\end{center}\n\n"
            + line + "\n\n" + (escape_text(keywords) + "\n\n" if keywords else "")
            + "\n\n".join(inline_to_latex(p) for p in abstract_paragraphs(report, english)) + "\n\\clearpage\n")


def build_tex_document(report, body: str) -> str:
    style = doc_style(report)          # the kind's rules from the report's format profile
    after = style.h1_space_after
    preamble = _PREAMBLE
    for key, value in _locale_values(report).items():
        preamble = preamble.replace(f"@@{key}@@", value)
    for key, value in {
        "heading_after": ("0pt" if not after else "\\baselineskip" if after == 1 else f"{after}\\baselineskip"),
        # \sectionbreak is already \providecommand-ed for appendices above
        "section_break": "\\renewcommand{\\sectionbreak}{\\clearpage}" if style.new_page_sections else "",
        "numbering": ("\\counterwithin{figure}{section}\n\\counterwithin{table}{section}\n"
                      # the lstlisting counter only exists from \begin{document}
                      "\\AtBeginDocument{\\counterwithin{lstlisting}{section}}\n" if style.local_numbering else "")
                     + "\\numberwithin{equation}{section}",
    }.items():
        preamble = preamble.replace(f"@@{key}@@", value)
    title = _title_page_tex(report)
    start = numbers_start(report)
    return (
        preamble + "\n\\begin{document}\n" + title
        # the title page counts as page 1 (titlepage resets the counter)
        + "\\setcounter{page}{2}\n"
        + (_abstract_tex(report, body, numbered=start == "abstract") if is_thesis(report) else "")
        + (_abstract_tex(report, body, english=True, numbered=start == "abstract") if english_abstract(report) else "")
        + (("" if start in ("abstract", "contents") else "\\thispagestyle{empty}\n")
           + "\\tableofcontents\n\\clearpage\n\n" if wants_toc(report) else "\n")
        + body + ("\n\\label{mlgr-end}" if is_thesis(report) else "") + "\n\\end{document}\n"
    )


def export_tex_zip(report, images, uploads_dir=None) -> bytes:
    """main.tex + images/img-<id>.<ext>; ready to upload to Overleaf."""
    uploads_dir = uploads_dir or os.getenv("UPLOADS_DIR", "/app/uploads")
    if getattr(report, "editor_mode", "form") == "latex" and (getattr(report, "latex_source", None) or "").strip():
        body = report.latex_source
    else:
        body = to_latex_body(report, images)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("main.tex", build_tex_document(report, body))
        for img in images or []:
            path = os.path.join(uploads_dir, img.filename)
            if os.path.exists(path):
                ext = os.path.splitext(img.filename)[1] or ".png"
                zf.write(path, f"images/{_image_name(img)}{ext}")
    return buf.getvalue()
