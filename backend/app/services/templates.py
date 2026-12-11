"""Title page templates — the only place that knows how a title page looks.

A template is data, not code: the .docx, PDF and LaTeX builders (and the browser preview,
which gets the same JSON from GET /templates) draw it with one small set of elements:

    {"t": "line",  "text": "Кафедра {department}", "align": "center", "size": 14, "bold": False,
                   "optional": True}          # optional: dropped when its placeholders are empty
    {"t": "blank", "n": 2}
    {"t": "field", "label": "на тему:", "value": "{title}", "hint": "(тема реферату)",
                   "repeat": "students"}      # underlined to the right margin; repeat: one per student
                                              # ({student}) or per supervisor ({supervisor});
                                              # "repeat_label": the label on every row
    {"t": "columns", "left": [...lines], "right": [...lines]}   # "{students}" = one line per student
    {"t": "push"}                             # what follows goes to the bottom of the page

Placeholders are report fields ({title}, {institution}, {group}, ...) plus words that depend
on gender / number, defined per template in "words" ({did} -> Виконав / Виконала / Виконали).
A new institution type or language (e.g. English) is a new entry here.

The templates below TEMPLATES are for ДСТУ works in Ukrainian. Other combinations of the
report's formatting standard and language (services/locale.py) have sets of their own,
"<prefix><level>_<kind>": ДСТУ in English, the Italian frontespizio, an APA-style title page,
the Slovak titulný list."""
import re
from datetime import datetime

from app.services import locale as doc_locale
from app.services.course_pages import course_words, degree_line, report_meta_value, supervisors

MINISTRY_UA = "Міністерство освіти і науки України"
MINISTRY = {"uk": MINISTRY_UA, "en": "Ministry of Education and Science of Ukraine",
            "it": "Ministry of Education and Science of Ukraine", "sk": "Ministry of Education and Science of Ukraine"}

# Report fields a title page may show (the browser preview makes them editable in place)
FIELDS = ("ministry", "institution", "city", "faculty", "department", "discipline", "title",
          "group", "teacher", "teacher_position", "work_date")

_UNI_WORDS = {
    "did":     {"of": "student", "m": "Виконав:", "f": "Виконала:", "pl": "Виконали:"},
    "took":    {"of": "teacher", "m": "Прийняв:", "f": "Прийняла:"},
    "did_lc":  {"of": "student", "m": "виконав:", "f": "виконала:", "pl": "виконали:"},
    "checked": {"of": "teacher", "m": "перевірив", "f": "перевірила"},
}
_SCHOOL_WORDS = {
    "did":     {"of": "student", "m": "Виконав:", "f": "Виконала:", "pl": "Виконали:"},
    "pupil":   {"of": "student", "m": "учень", "f": "учениця", "pl": "учні"},
    "checked": {"of": "teacher", "m": "Перевірив:", "f": "Перевірила:"},
}

TEMPLATES = {
    "university_lab": {
        "name": "Університет / коледж — лабораторна, практична",
        "level": "university", "kind": "lab", "words": _UNI_WORDS,
        "title_page": [
            {"t": "line", "text": "{ministry}", "optional": True},
            {"t": "line", "text": "{institution}"},
            {"t": "blank", "n": 1},
            {"t": "line", "text": "Факультет {faculty}", "optional": True},
            {"t": "line", "text": "Кафедра {department}", "optional": True},
            {"t": "blank", "n": 4},
            {"t": "line", "text": "Дисципліна «{discipline}»"},
            {"t": "line", "text": "{title}"},
            {"t": "blank", "n": 5},
            {"t": "columns",
             "left": ["{did}", {"text": "ст. гр. {group}", "optional": True}, "{students}"],
             "right": ["{took}", "{teacher}"]},
            {"t": "push"},
            {"t": "line", "text": "{city_dash_year}"},
        ],
    },
    "university_essay": {
        "name": "Університет / коледж — реферат",
        "level": "university", "kind": "essay", "words": _UNI_WORDS,
        "title_page": [
            {"t": "line", "text": "{ministry}", "optional": True},
            {"t": "line", "text": "{institution}"},
            {"t": "blank", "n": 2},
            {"t": "field", "label": "Факультет", "value": "{faculty}", "optional": True},
            {"t": "field", "label": "Кафедра", "value": "{department}", "optional": True},
            {"t": "blank", "n": 3},
            {"t": "line", "text": "РЕФЕРАТ", "size": 16, "bold": True},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "на тему:", "value": "{title}", "hint": "(тема реферату)"},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "", "value": "{discipline}", "hint": "(дисципліна)"},
            {"t": "blank", "n": 2},
            {"t": "field", "label": "{did_lc}", "value": "{work_date}   студент гр. {group}   {student}",
             "hint": "(дата, група, прізвище, ініціали)", "repeat": "students"},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "{checked}", "value": "{teacher_position} {teacher}",
             "hint": "(посада, прізвище, ініціали)"},
            {"t": "push"},
            {"t": "line", "text": "{city_year_r}"},
        ],
    },
    "university_course": {
        "name": "Університет / коледж — курсова робота, курсовий проєкт",
        "level": "university", "kind": "course", "words": _UNI_WORDS,
        "title_page": [
            {"t": "line", "text": "{ministry}", "optional": True},
            {"t": "line", "text": "{institution}"},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "Факультет", "value": "{faculty}", "optional": True},
            {"t": "field", "label": "Кафедра", "value": "{department}", "optional": True},
            {"t": "blank", "n": 3},
            {"t": "line", "text": "{course_title}", "bold": True},
            {"t": "line", "text": "ПОЯСНЮВАЛЬНА ЗАПИСКА", "bold": True},
            {"t": "field", "label": "", "value": "{doc_code}", "hint": "(позначення документа в разі необхідності)",
             "optional": True},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "", "value": "{title}", "hint": "{topic_hint}"},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "", "value": "{discipline}", "hint": "(дисципліна)"},
            {"t": "blank", "n": 2},
            {"t": "field", "label": "Керівник", "value": "{supervisor}", "hint": "(підпис, дата, посада, прізвище, ініціали)",
             "repeat": "teachers", "repeat_label": True},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "Студент", "value": "{group}   {student}", "hint": "(група, підпис, дата, прізвище, ініціали)",
             "repeat": "students", "repeat_label": True},
            {"t": "push"},
            {"t": "line", "text": "{city_year}"},
        ],
    },
    "university_thesis": {
        "name": "Університет — кваліфікаційна (дипломна) робота",
        "level": "university", "kind": "thesis", "words": _UNI_WORDS,
        "title_page": [
            {"t": "line", "text": "{ministry}", "optional": True},
            {"t": "line", "text": "{institution}"},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "Факультет", "value": "{faculty}", "optional": True},
            {"t": "field", "label": "Кафедра", "value": "{department}", "optional": True},
            {"t": "blank", "n": 2},
            {"t": "line", "text": "{course_title}", "bold": True},
            {"t": "line", "text": "Пояснювальна записка"},
            {"t": "line", "text": "{degree_line}"},
            {"t": "field", "label": "", "value": "{doc_code}", "hint": "(позначення документа в разі необхідності)",
             "optional": True},
            {"t": "blank", "n": 1},
            {"t": "field", "label": "", "value": "{title}", "hint": "{topic_hint}"},
            {"t": "blank", "n": 2},
            {"t": "field", "label": "{did}", "value": "{group}   {student}",
             "hint": "(група, підпис, прізвище, ініціали)", "repeat": "students"},
            {"t": "field", "label": "Спеціальність", "value": "{specialty}", "optional": True},
            {"t": "field", "label": "Освітня програма", "value": "{program}", "optional": True},
            {"t": "field", "label": "Керівник", "value": "{supervisor}", "hint": "(підпис, посада, прізвище, ініціали)",
             "repeat": "teachers", "repeat_label": True},
            {"t": "field", "label": "Нормоконтроль", "value": "{norm_control}", "hint": "(підпис, посада, прізвище, ініціали)",
             "optional": True},
            {"t": "blank", "n": 1},
            {"t": "line", "text": "Допускається до захисту", "align": "left"},
            {"t": "field", "label": "Зав. кафедри", "value": "{head}", "hint": "(підпис, прізвище, ініціали)"},
            {"t": "push"},
            {"t": "line", "text": "{city_year}"},
        ],
    },
    "school_lab": {
        "name": "Школа, ліцей, гімназія — лабораторна, практична",
        "level": "school", "kind": "lab", "words": _SCHOOL_WORDS,
        "title_page": [
            {"t": "line", "text": "{ministry}", "optional": True},
            {"t": "line", "text": "{institution}"},
            {"t": "blank", "n": 6},
            {"t": "line", "text": "{title}", "bold": True},
            {"t": "line", "text": "з предмета «{discipline}»"},
            {"t": "blank", "n": 6},
            {"t": "columns", "left": [],
             "right": ["{did}", {"text": "{pupil} {group} класу", "optional": True}, "{students}",
                       "", "{checked}", {"text": "{teacher_position}", "optional": True}, "{teacher}"]},
            {"t": "push"},
            {"t": "line", "text": "{city_dash_year}"},
        ],
    },
    "school_essay": {
        "name": "Школа, ліцей, гімназія — реферат",
        "level": "school", "kind": "essay", "words": _SCHOOL_WORDS,
        "title_page": [
            {"t": "line", "text": "{ministry}", "optional": True},
            {"t": "line", "text": "{institution}"},
            {"t": "blank", "n": 6},
            {"t": "line", "text": "РЕФЕРАТ", "size": 16, "bold": True},
            {"t": "line", "text": "з предмета «{discipline}»"},
            {"t": "line", "text": "на тему: «{title}»"},
            {"t": "blank", "n": 6},
            {"t": "columns", "left": [],
             "right": ["{did}", {"text": "{pupil} {group} класу", "optional": True}, "{students}",
                       "", "{checked}", {"text": "{teacher_position}", "optional": True}, "{teacher}"]},
            {"t": "push"},
            {"t": "line", "text": "{city_dash_year}"},
        ],
    },
}

# ── other standards and languages ────────────────────────────────────────────

_EN_UNI_WORDS = {
    "did":     {"of": "student", "m": "Performed by:", "f": "Performed by:", "pl": "Performed by:"},
    "took":    {"of": "teacher", "m": "Checked by:", "f": "Checked by:"},
    "did_lc":  {"of": "student", "m": "performed by:", "f": "performed by:", "pl": "performed by:"},
    "checked": {"of": "teacher", "m": "checked by", "f": "checked by"},
    "student_word": {"of": "student", "m": "Student:", "f": "Student:", "pl": "Students:"},
    "teacher_word": {"of": "teacher", "m": "Instructor:", "f": "Instructor:"},
}
_EN_SCHOOL_WORDS = {
    "did":     {"of": "student", "m": "Done by:", "f": "Done by:", "pl": "Done by:"},
    "pupil":   {"of": "student", "m": "pupil of form", "f": "pupil of form", "pl": "pupils of form"},
    "checked": {"of": "teacher", "m": "Checked by:", "f": "Checked by:"},
    "student_word": {"of": "student", "m": "Student:", "f": "Student:", "pl": "Students:"},
    "teacher_word": {"of": "teacher", "m": "Teacher:", "f": "Teacher:"},
}
_IT_WORDS = {
    "student_word": {"of": "student", "m": "Studente:", "f": "Studentessa:", "pl": "Studenti:"},
    "teacher_word": {"of": "teacher", "m": "Docente:", "f": "Docente:"},
}
_IT_SCHOOL_WORDS = {
    "student_word": {"of": "student", "m": "Alunno:", "f": "Alunna:", "pl": "Alunni:"},
    "teacher_word": {"of": "teacher", "m": "Docente:", "f": "Docente:"},
}

_SK_WORDS = {
    "student_word": {"of": "student", "m": "Vypracoval:", "f": "Vypracovala:", "pl": "Vypracovali:"},
    "teacher_word": {"of": "teacher", "m": "Vyučujúci:", "f": "Vyučujúca:"},
    "supervisor_word": {"of": "teacher", "m": "Školiteľ:", "f": "Školiteľka:"},
}
_SK_SCHOOL_WORDS = {
    "student_word": {"of": "student", "m": "Vypracoval:", "f": "Vypracovala:", "pl": "Vypracovali:"},
    "teacher_word": {"of": "teacher", "m": "Učiteľ:", "f": "Učiteľka:"},
}

# Kind labels on the title page
_KIND_LABEL = {
    "en": {"lab": "LABORATORY REPORT", "essay": "ESSAY", "school_lab": "Laboratory work",
           "school_essay": "ESSAY"},
    "it": {"lab": "RELAZIONE DI LABORATORIO", "essay": "TESINA", "school_lab": "Relazione di laboratorio",
           "school_essay": "TESINA"},
}
_APA_KIND = {"en": {"lab": "Laboratory Report", "essay": "Essay"},
             "it": {"lab": "Relazione di laboratorio", "essay": "Tesina"}}


def _dstu_en():
    """ДСТУ layout, English words: English-taught programmes at Ukrainian universities."""
    uni = dict(level="university", words=_EN_UNI_WORDS)
    school = dict(level="school", words=_EN_SCHOOL_WORDS)
    return {
        "university_lab": {**uni, "name": "University / college — laboratory work (DSTU, English)", "kind": "lab",
            "title_page": [
                {"t": "line", "text": "{ministry}", "optional": True},
                {"t": "line", "text": "{institution}"},
                {"t": "blank", "n": 1},
                {"t": "line", "text": "{faculty_of}", "optional": True},
                {"t": "line", "text": "{department_of}", "optional": True},
                {"t": "blank", "n": 4},
                {"t": "line", "text": "Discipline “{discipline}”"},
                {"t": "line", "text": "{title}"},
                {"t": "blank", "n": 5},
                {"t": "columns",
                 "left": ["{did}", {"text": "student of group {group}", "optional": True}, "{students}"],
                 "right": ["{took}", "{teacher}"]},
                {"t": "push"},
                {"t": "line", "text": "{city_dash_year}"},
            ]},
        "university_essay": {**uni, "name": "University / college — essay (DSTU, English)", "kind": "essay",
            "title_page": [
                {"t": "line", "text": "{ministry}", "optional": True},
                {"t": "line", "text": "{institution}"},
                {"t": "blank", "n": 2},
                {"t": "field", "label": "Faculty", "value": "{faculty}", "optional": True},
                {"t": "field", "label": "Department", "value": "{department}", "optional": True},
                {"t": "blank", "n": 3},
                {"t": "line", "text": "ESSAY", "size": 16, "bold": True},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "on the topic:", "value": "{title}", "hint": "(topic of the essay)"},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "", "value": "{discipline}", "hint": "(discipline)"},
                {"t": "blank", "n": 2},
                {"t": "field", "label": "{did_lc}", "value": "{work_date}   group {group}   {student}",
                 "hint": "(date, group, surname, initials)", "repeat": "students"},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "{checked}", "value": "{teacher_position} {teacher}",
                 "hint": "(position, surname, initials)"},
                {"t": "push"},
                {"t": "line", "text": "{city_comma_year}"},
            ]},
        "university_course": {**uni, "name": "University / college — course work (DSTU, English)", "kind": "course",
            "title_page": [
                {"t": "line", "text": "{ministry}", "optional": True},
                {"t": "line", "text": "{institution}"},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "Faculty", "value": "{faculty}", "optional": True},
                {"t": "field", "label": "Department", "value": "{department}", "optional": True},
                {"t": "blank", "n": 3},
                {"t": "line", "text": "{course_title}", "bold": True},
                {"t": "line", "text": "EXPLANATORY NOTE", "bold": True},
                {"t": "field", "label": "", "value": "{doc_code}", "hint": "(document code, if required)",
                 "optional": True},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "", "value": "{title}", "hint": "{topic_hint}"},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "", "value": "{discipline}", "hint": "(discipline)"},
                {"t": "blank", "n": 2},
                {"t": "field", "label": "Supervisor", "value": "{supervisor}",
                 "hint": "(signature, date, position, surname, initials)", "repeat": "teachers", "repeat_label": True},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "Student", "value": "{group}   {student}",
                 "hint": "(group, signature, date, surname, initials)", "repeat": "students", "repeat_label": True},
                {"t": "push"},
                {"t": "line", "text": "{city_comma_year}"},
            ]},
        "university_thesis": {**uni, "name": "University — bachelor’s / master’s thesis (DSTU, English)",
            "kind": "thesis",
            "title_page": [
                {"t": "line", "text": "{ministry}", "optional": True},
                {"t": "line", "text": "{institution}"},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "Faculty", "value": "{faculty}", "optional": True},
                {"t": "field", "label": "Department", "value": "{department}", "optional": True},
                {"t": "blank", "n": 2},
                {"t": "line", "text": "{course_title}", "bold": True},
                {"t": "line", "text": "Explanatory note"},
                {"t": "line", "text": "{degree_line}"},
                {"t": "field", "label": "", "value": "{doc_code}", "hint": "(document code, if required)",
                 "optional": True},
                {"t": "blank", "n": 1},
                {"t": "field", "label": "", "value": "{title}", "hint": "{topic_hint}"},
                {"t": "blank", "n": 2},
                {"t": "field", "label": "{did}", "value": "{group}   {student}",
                 "hint": "(group, signature, surname, initials)", "repeat": "students"},
                {"t": "field", "label": "Speciality", "value": "{specialty}", "optional": True},
                {"t": "field", "label": "Programme", "value": "{program}", "optional": True},
                {"t": "field", "label": "Supervisor", "value": "{supervisor}",
                 "hint": "(signature, position, surname, initials)", "repeat": "teachers", "repeat_label": True},
                {"t": "field", "label": "Standards check", "value": "{norm_control}",
                 "hint": "(signature, position, surname, initials)", "optional": True},
                {"t": "blank", "n": 1},
                {"t": "line", "text": "Admitted to the defence", "align": "left"},
                {"t": "field", "label": "Head of department", "value": "{head}", "hint": "(signature, surname, initials)"},
                {"t": "push"},
                {"t": "line", "text": "{city_comma_year}"},
            ]},
        "school_lab": {**school, "name": "School — laboratory work (DSTU, English)", "kind": "lab",
            "title_page": [
                {"t": "line", "text": "{ministry}", "optional": True},
                {"t": "line", "text": "{institution}"},
                {"t": "blank", "n": 6},
                {"t": "line", "text": "{title}", "bold": True},
                {"t": "line", "text": "in {discipline}"},
                {"t": "blank", "n": 6},
                {"t": "columns", "left": [],
                 "right": ["{did}", {"text": "{pupil} {group}", "optional": True}, "{students}",
                           "", "{checked}", {"text": "{teacher_position}", "optional": True}, "{teacher}"]},
                {"t": "push"},
                {"t": "line", "text": "{city_dash_year}"},
            ]},
        "school_essay": {**school, "name": "School — essay (DSTU, English)", "kind": "essay",
            "title_page": [
                {"t": "line", "text": "{ministry}", "optional": True},
                {"t": "line", "text": "{institution}"},
                {"t": "blank", "n": 6},
                {"t": "line", "text": "ESSAY", "size": 16, "bold": True},
                {"t": "line", "text": "in {discipline}"},
                {"t": "line", "text": "on the topic “{title}”"},
                {"t": "blank", "n": 6},
                {"t": "columns", "left": [],
                 "right": ["{did}", {"text": "{pupil} {group}", "optional": True}, "{students}",
                           "", "{checked}", {"text": "{teacher_position}", "optional": True}, "{teacher}"]},
                {"t": "push"},
                {"t": "line", "text": "{city_dash_year}"},
            ]},
    }


def _frontespizio(lang):
    """Italian title page (frontespizio): institution on top, the work in the middle, docente and
    studente below, the academic year at the bottom. Italian or English words."""
    italian = lang == "it"
    labels = _KIND_LABEL[lang]
    course = "Corso di {discipline}" if italian else "Course: {discipline}"
    id_line = "Matricola {group}" if italian else "Student ID {group}"
    year = "Anno Accademico {academic_year}" if italian else "Academic Year {academic_year}"
    school_year = "Anno scolastico {academic_year}" if italian else "School year {academic_year}"
    words = _IT_WORDS if italian else _EN_UNI_WORDS

    def uni(kind, label, course=course):
        return {"name": f"Frontespizio — {kind}", "level": "university", "kind": kind, "words": words,
                "title_page": [
                    {"t": "line", "text": "{institution}", "size": 16, "bold": True},
                    {"t": "line", "text": "{faculty}", "optional": True},
                    {"t": "line", "text": "{department}", "optional": True},
                    {"t": "blank", "n": 4},
                    {"t": "line", "text": course, "optional": True},
                    {"t": "blank", "n": 2},
                    {"t": "line", "text": label, "bold": True},
                    {"t": "line", "text": "{title}", "size": 16, "bold": True},
                    {"t": "blank", "n": 5},
                    {"t": "columns",
                     "left": ["{teacher_word}", {"text": "{teacher_position}", "optional": True}, "{teacher}"],
                     "right": ["{student_word}", "{students}", {"text": id_line, "optional": True}]},
                    {"t": "push"},
                    {"t": "line", "text": year},
                ]}

    def school(kind, label):
        return {"name": f"Frontespizio — scuola, {kind}", "level": "school", "kind": kind,
                "words": _IT_SCHOOL_WORDS if italian else _EN_SCHOOL_WORDS,
                "title_page": [
                    {"t": "line", "text": "{institution}", "size": 16, "bold": True},
                    {"t": "blank", "n": 5},
                    {"t": "line", "text": label, "bold": True},
                    {"t": "line", "text": "{title}", "size": 16, "bold": True},
                    {"t": "line", "text": "Materia: {discipline}" if italian else "Subject: {discipline}"},
                    {"t": "blank", "n": 5},
                    {"t": "columns",
                     "left": ["{teacher_word}", "{teacher}"],
                     "right": ["{student_word}", "{students}",
                               {"text": "Classe {group}" if italian else "Form {group}", "optional": True}]},
                    {"t": "push"},
                    {"t": "line", "text": school_year},
                ]}

    return {
        "university_lab": uni("lab", labels["lab"]),
        "university_essay": uni("essay", labels["essay"]),
        "university_course": uni("course", "{course_title}"),
        "university_thesis": uni("thesis", "{course_title}", "{degree_line}"),
        "school_lab": school("lab", labels["school_lab"]),
        "school_essay": school("essay", labels["school_essay"]),
    }


def _apa(lang):
    """APA-style student title page: everything centred in the upper half — title, author(s),
    department and institution, course, instructor, date."""
    italian = lang == "it"
    kinds = _APA_KIND[lang]

    def page(level, kind, label):
        return {"name": f"APA — {level}, {kind}", "level": level, "kind": kind,
                "words": _IT_WORDS if italian else _EN_UNI_WORDS,
                "title_page": [
                    {"t": "blank", "n": 3},
                    {"t": "line", "text": "{title}", "bold": True},
                    {"t": "line", "text": label},
                    {"t": "blank", "n": 1},
                    {"t": "line", "text": "{students}"},
                    {"t": "line", "text": "{department}", "optional": True},
                    {"t": "line", "text": "{institution}"},
                    {"t": "line", "text": "{discipline}"},
                    {"t": "line", "text": "{teacher_position} {teacher}", "optional": True},
                    {"t": "line", "text": "{date_line}"},
                ]}

    return {
        "university_lab": page("university", "lab", kinds["lab"]),
        "university_essay": page("university", "essay", kinds["essay"]),
        "university_course": page("university", "course", "{course_label}"),
        "university_thesis": page("university", "thesis", "{course_label}"),
        "school_lab": page("school", "lab", kinds["lab"]),
        "school_essay": page("school", "essay", kinds["essay"]),
    }


def _titulny_list():
    """Slovak title page (titulný list), as the smernice of Slovak universities draw it: the
    university and faculty on top, the title and the kind of work in the middle, the study
    programme, department and supervisor below, the place and year with the author at the bottom."""
    def uni(kind, label, supervisor=False):
        who = "{supervisor_word}" if supervisor else "{teacher_word}"
        return {"name": f"Titulný list — {kind}", "level": "university", "kind": kind, "words": _SK_WORDS,
                "title_page": [
                    {"t": "line", "text": "{institution}", "size": 14, "bold": True},
                    {"t": "line", "text": "{faculty}", "bold": True, "optional": True},
                    {"t": "blank", "n": 6},
                    {"t": "line", "text": "{title}", "size": 16, "bold": True},
                    {"t": "line", "text": label, "size": 14},
                    {"t": "push"},
                    {"t": "line", "text": "Predmet: {discipline}", "align": "left", "optional": True},
                    {"t": "line", "text": "Študijný program: {program}", "align": "left", "optional": True},
                    *([{"t": "line", "text": "Študijný odbor: {specialty}", "align": "left", "optional": True}]
                      if kind == "thesis" else []),
                    {"t": "line", "text": "Školiace pracovisko: {department}", "align": "left", "optional": True},
                    {"t": "line", "text": f"{who} {{teacher_position}} {{teacher}}", "align": "left", "optional": True},
                    {"t": "blank", "n": 2},
                    {"t": "columns", "left": ["{city_year}"], "right": ["{student_word}", "{students}",
                                                                        {"text": "{group}", "optional": True}]},
                ]}

    def school(kind, label):
        return {"name": f"Titulný list — škola, {kind}", "level": "school", "kind": kind, "words": _SK_SCHOOL_WORDS,
                "title_page": [
                    {"t": "line", "text": "{institution}", "size": 14, "bold": True},
                    {"t": "blank", "n": 7},
                    {"t": "line", "text": "{title}", "size": 16, "bold": True},
                    {"t": "line", "text": label, "size": 14},
                    {"t": "line", "text": "Predmet: {discipline}", "optional": True},
                    {"t": "push"},
                    {"t": "columns",
                     "left": ["{teacher_word}", "{teacher}", "", "{city_year}"],
                     "right": ["{student_word}", "{students}", {"text": "Trieda: {group}", "optional": True}]},
                ]}

    return {
        "university_lab": uni("lab", "Protokol z laboratórneho cvičenia"),
        "university_essay": uni("essay", "Seminárna práca"),
        "university_course": uni("course", "{course_title}"),        # «SEMESTRÁLNA PRÁCA», as the smernice
        "university_thesis": uni("thesis", "{course_title}", supervisor=True),
        "school_lab": school("lab", "Laboratórna práca"),
        "school_essay": school("essay", "Seminárna práca"),
    }


# "<prefix><level>_<kind>": the Ukrainian ДСТУ set has no prefix
_SETS = {"dstu_en_": _dstu_en(), "it_it_": _frontespizio("it"), "it_en_": _frontespizio("en"),
         "intl_en_": _apa("en"), "intl_it_": _apa("it"), "sk_sk_": _titulny_list()}
for _prefix, _templates in _SETS.items():
    for _tid, _tpl in _templates.items():
        TEMPLATES[_prefix + _tid] = _tpl


def template_prefix(language: str, standard: str) -> str:
    if language == "sk" and standard != "dstu":
        return "sk_sk_"                  # Slovak words: the Slovak titulný list
    if standard == "sk":                 # Slovak layout in another language
        return "sk_sk_" if language == "uk" else "intl_it_" if language == "it" else "intl_en_"
    if standard == "dstu":
        return "" if language == "uk" else "dstu_en_"
    if standard == "it":
        return "it_it_" if language in ("it", "uk") else "it_en_"
    return "intl_it_" if language == "it" else "intl_en_"


# Suggestions for the "institution" field; it stays free text
INSTITUTIONS = [
    ("Харківський національний університет радіоелектроніки", "Харків"),
    ("Харківський національний університет імені В. Н. Каразіна", "Харків"),
    ("Національний технічний університет «Харківський політехнічний інститут»", "Харків"),
    ("Харківський національний економічний університет імені Семена Кузнеця", "Харків"),
    ("Національний технічний університет України «Київський політехнічний інститут імені Ігоря Сікорського»", "Київ"),
    ("Київський національний університет імені Тараса Шевченка", "Київ"),
    ("Національний університет «Києво-Могилянська академія»", "Київ"),
    ("Національний авіаційний університет", "Київ"),
    ("Київський національний економічний університет імені Вадима Гетьмана", "Київ"),
    ("Національний університет біоресурсів і природокористування України", "Київ"),
    ("Національний університет «Львівська політехніка»", "Львів"),
    ("Львівський національний університет імені Івана Франка", "Львів"),
    ("Одеський національний університет імені І. І. Мечникова", "Одеса"),
    ("Національний університет «Одеська політехніка»", "Одеса"),
    ("Дніпровський національний університет імені Олеся Гончара", "Дніпро"),
    ("Сумський державний університет", "Суми"),
    ("Чернівецький національний університет імені Юрія Федьковича", "Чернівці"),
    ("Вінницький національний технічний університет", "Вінниця"),
    ("Запорізький національний університет", "Запоріжжя"),
    ("Національний університет «Запорізька політехніка»", "Запоріжжя"),
    ("Ужгородський національний університет", "Ужгород"),
    ("Тернопільський національний технічний університет імені Івана Пулюя", "Тернопіль"),
    ("Прикарпатський національний університет імені Василя Стефаника", "Івано-Франківськ"),
    ("Черкаський національний університет імені Богдана Хмельницького", "Черкаси"),
    ("Хмельницький національний університет", "Хмельницький"),
    ("Державний університет «Житомирська політехніка»", "Житомир"),
    ("Національний університет «Полтавська політехніка імені Юрія Кондратюка»", "Полтава"),
]


# Italian universities for the "institution" field of an Italian-standard report
INSTITUTIONS_IT = [
    ("Politecnico di Milano", "Milano"),
    ("Università degli Studi di Milano", "Milano"),
    ("Università Commerciale Luigi Bocconi", "Milano"),
    ("Università degli Studi di Milano-Bicocca", "Milano"),
    ("Politecnico di Torino", "Torino"),
    ("Università degli Studi di Torino", "Torino"),
    ("Alma Mater Studiorum – Università di Bologna", "Bologna"),
    ("Sapienza Università di Roma", "Roma"),
    ("Università degli Studi di Roma Tor Vergata", "Roma"),
    ("Università degli Studi Roma Tre", "Roma"),
    ("Università degli Studi di Padova", "Padova"),
    ("Università degli Studi di Firenze", "Firenze"),
    ("Università di Pisa", "Pisa"),
    ("Università degli Studi di Napoli Federico II", "Napoli"),
    ("Università degli Studi di Genova", "Genova"),
    ("Università degli Studi di Trento", "Trento"),
    ("Università Ca' Foscari Venezia", "Venezia"),
    ("Università degli Studi di Verona", "Verona"),
    ("Università degli Studi di Pavia", "Pavia"),
    ("Università degli Studi di Bari Aldo Moro", "Bari"),
    ("Università degli Studi di Palermo", "Palermo"),
    ("Università degli Studi di Catania", "Catania"),
]


# Slovak universities for the "institution" field of a Slovak-standard report
INSTITUTIONS_SK = [
    ("Univerzita Komenského v Bratislave", "Bratislava"),
    ("Slovenská technická univerzita v Bratislave", "Bratislava"),
    ("Ekonomická univerzita v Bratislave", "Bratislava"),
    ("Technická univerzita v Košiciach", "Košice"),
    ("Univerzita Pavla Jozefa Šafárika v Košiciach", "Košice"),
    ("Žilinská univerzita v Žiline", "Žilina"),
    ("Slovenská poľnohospodárska univerzita v Nitre", "Nitra"),
    ("Univerzita Konštantína Filozofa v Nitre", "Nitra"),
    ("Univerzita Mateja Bela v Banskej Bystrici", "Banská Bystrica"),
    ("Technická univerzita vo Zvolene", "Zvolen"),
    ("Prešovská univerzita v Prešove", "Prešov"),
    ("Trnavská univerzita v Trnave", "Trnava"),
    ("Univerzita sv. Cyrila a Metoda v Trnave", "Trnava"),
    ("Trenčianska univerzita Alexandra Dubčeka v Trenčíne", "Trenčín"),
    ("Katolícka univerzita v Ružomberku", "Ružomberok"),
    ("Univerzita J. Selyeho", "Komárno"),
    ("Paneurópska vysoká škola", "Bratislava"),
]


def template_id(report) -> str:
    loc = doc_locale.of_report(report)
    prefix = template_prefix(loc.language, loc.standard)
    level = getattr(report, "level", "university") or "university"
    kind = getattr(report, "kind", "lab") or "lab"
    tid = f"{prefix}{level}_{kind}"
    return tid if tid in TEMPLATES else f"{prefix}university_{kind}"


def public_templates() -> dict:
    """What GET /templates returns to the browser."""
    return {
        "templates": {tid: {k: v for k, v in tpl.items()} for tid, tpl in TEMPLATES.items()},
        "template_prefix": {std: {lang: template_prefix(lang, std) for lang in doc_locale.LANGUAGES}
                            for std in doc_locale.STANDARDS},
        "fields": list(FIELDS),
        "institutions": [{"name": n, "city": c} for n, c in INSTITUTIONS],
        "institutions_by_standard": {
            "dstu": [{"name": n, "city": c} for n, c in INSTITUTIONS],
            "it": [{"name": n, "city": c} for n, c in INSTITUTIONS_IT],
            "intl": [],
            "sk": [{"name": n, "city": c} for n, c in INSTITUTIONS_SK],
        },
        "ministry_default": MINISTRY_UA,
        "ministry_by_language": MINISTRY,
        "locales": doc_locale.public_locales(),
    }


# ── resolving a template for a report ────────────────────────────────────────

def student_names(report) -> list[str]:
    text = getattr(report, "student_name", "") or ""
    return [line.strip() for line in text.replace("\r\n", "\n").split("\n") if line.strip()]


def _year(report) -> str:
    digits = (getattr(report, "work_date", "") or "").strip()[-4:]
    return digits if digits.isdigit() else str(datetime.now().year)


def faculty_of(faculty: str) -> str:
    faculty = (faculty or "").strip()
    if not faculty or faculty.lower().startswith("faculty"):
        return faculty
    return f"Faculty of {faculty}"


def department_of(department: str) -> str:
    department = (department or "").strip()
    if not department or department.lower().startswith(("department", "dept")):
        return department
    return f"Department of {department}"


def academic_year(work_date: str) -> str:
    """"2025/2026": from September a new academic year starts. A bare year counts as its spring."""
    text = (work_date or "").strip()
    found = re.search(r"(\d{4})", text)
    year = int(found.group(1)) if found else datetime.now().year
    month = None
    m = re.match(r"^\s*\d{1,2}[./-](\d{1,2})[./-]\d{4}", text) or re.match(r"^\s*\d{4}-(\d{1,2})", text)
    if m:
        month = int(m.group(1))
    elif not found:
        month = datetime.now().month
    return f"{year}/{year + 1}" if month and month >= 9 else f"{year - 1}/{year}"


def _variables(report, template) -> dict:
    names = student_names(report)
    values = {f: (getattr(report, f, "") or "").strip() for f in FIELDS}
    year = _year(report)
    city = values["city"]
    words = course_words(report)
    values.update(
        year=year,
        city_dash_year=f"{city} – {year}" if city else year,
        city_year_r=f"{city} {year} р." if city else f"{year} р.",
        city_year=f"{city} {year}" if city else year,
        city_comma_year=f"{city}, {year}" if city else year,
        academic_year=academic_year(values["work_date"]),
        date_line=values["work_date"] or year,
        # "Department of Software Engineering", or the field as typed if it already says so
        department_of=department_of(values["department"]),
        faculty_of=faculty_of(values["faculty"]),
        course_title=words["title"],
        course_label=words["title"].capitalize(),      # APA: "Course project", not capitals
        topic_hint=words["topic_hint"],
        doc_code=report_meta_value(report, "doc_code"),
        # a thesis
        degree_line=degree_line(report),
        specialty=report_meta_value(report, "specialty"),
        program=report_meta_value(report, "program"),
        norm_control=report_meta_value(report, "norm_control"),
        head=report_meta_value(report, "head"),
    )
    for word, forms in template["words"].items():
        if forms["of"] == "student":
            key = "pl" if len(names) > 1 else ("f" if getattr(report, "student_gender", "m") == "f" else "m")
        else:
            key = "f" if getattr(report, "teacher_gender", "f") == "f" else "m"
        values[word] = forms.get(key, forms["m"])
    return values


_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _fill(text: str, values: dict) -> tuple[str, bool]:
    """(filled text, whether any placeholder had a value)."""
    found = False

    def sub(m):
        nonlocal found
        value = values.get(m.group(1), "")
        found = found or bool(value)
        return value

    filled = _PLACEHOLDER.sub(sub, text)
    return " ".join(filled.split()), found


def _line_spec(item) -> dict:
    return item if isinstance(item, dict) else {"text": item}


def resolve_title_page(report) -> list[dict]:
    """The template with the report's values filled in, ready to draw."""
    template = TEMPLATES[template_id(report)]
    values = _variables(report, template)
    names = student_names(report) or [""]
    repeats = {"students": ("student", names), "teachers": ("supervisor", supervisors(report) or [""])}

    font_pt = doc_locale.of_report(report).layout.font_pt

    def lines(items):
        out = []
        for item in items:
            spec = _line_spec(item)
            if spec["text"] == "{students}":
                out += names
                continue
            text, found = _fill(spec["text"], values)
            has_placeholders = bool(_PLACEHOLDER.search(spec["text"]))
            if spec.get("optional") and has_placeholders and not found:
                continue
            out.append(text)
        return out

    resolved = []
    for el in template["title_page"]:
        kind = el["t"]
        if kind == "line":
            size = el.get("size", font_pt)
            if el["text"] == "{students}":  # one line per author (APA)
                resolved += [{"t": "line", "text": name, "align": el.get("align", "center"), "size": size,
                              "bold": el.get("bold", False)} for name in names]
                continue
            text, found = _fill(el["text"], values)
            if el.get("optional") and not found:
                continue
            resolved.append({"t": "line", "text": text, "align": el.get("align", "center"),
                             "size": size, "bold": el.get("bold", False)})
        elif kind == "field":
            if el.get("optional") and not _fill(el["value"], values)[1]:
                continue
            var, items = repeats.get(el.get("repeat"), (None, [None]))
            for n, item in enumerate(items):
                label = _fill(el["label"], values)[0] if n == 0 or el.get("repeat_label") else ""
                value = _fill(el["value"], {**values, var: item or ""} if var else values)[0]
                resolved.append({"t": "field", "label": label, "value": value,
                                 "hint": _fill(el.get("hint", ""), values)[0],
                                 "indent": n > 0 and not el.get("repeat_label")})
        elif kind == "columns":
            resolved.append({"t": "columns", "left": lines(el["left"]), "right": lines(el["right"])})
        else:
            resolved.append(dict(el))
    return resolved
