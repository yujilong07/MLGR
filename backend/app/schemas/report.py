import json
from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Gender = Literal["m", "f"]
Kind = Literal["lab", "essay", "course", "thesis"]
Level = Literal["university", "school"]
EditorMode = Literal["form", "latex"]
Language = Literal["uk", "en", "it", "sk"]
Standard = Literal["dstu", "it", "intl", "sk"]

# Size limits: generous for any real work (a 100-page course work is far below them), but a
# single request can no longer fill the database or the memory of the server.
Short = Annotated[str, Field(max_length=500)]
Lines = Annotated[str, Field(max_length=2_000)]       # several names, one per line
Text = Annotated[str, Field(max_length=100_000)]
LatexText = Annotated[str, Field(max_length=500_000)]
Reference = Annotated[str, Field(max_length=2_000)]


def _json_at_most(limit: int, what: str):
    def check(value):
        if value is not None and len(json.dumps(value, ensure_ascii=False)) > limit:
            raise ValueError(f"{what} завеликий (більше {limit // 1_000_000 or limit // 1000} "
                             f"{'млн' if limit >= 1_000_000 else 'тис.'} символів)")
        return value
    return AfterValidator(check)


Sections = Annotated[Any, _json_at_most(3_000_000, "Текст роботи")]
Meta = Annotated[dict, _json_at_most(100_000, "Блок даних курсової")]
Bibliography = Annotated[list[Reference], Field(max_length=500)]


class ReportCreate(BaseModel):
    kind: Kind = "lab"
    level: Level = "university"
    language: Language = "uk"
    # None: the standard that goes with the language (uk -> dstu, it -> it, en -> intl)
    standard: Optional[Standard] = None
    profile_id: Optional[int] = None       # the user's own format profile, instead of a standard
    title: Short
    discipline: Short
    teacher: Lines
    teacher_gender: Gender = "f"
    student_name: Lines = ""
    student_gender: Gender = "m"
    group: Short
    ministry: Short = "Міністерство освіти і науки України"
    institution: Short = ""
    city: Short = ""
    faculty: Short = ""
    department: Short = ""
    teacher_position: Short = ""
    work_date: Short = ""
    goal: Text = ""
    introduction: Optional[Text] = None
    sections: Optional[Sections] = None
    conclusion: Optional[Text] = None
    bibliography: Optional[Bibliography] = None
    meta: Optional[Meta] = None
    editor_mode: EditorMode = "form"
    latex_source: Optional[LatexText] = None


class ReportUpdate(BaseModel):
    kind: Optional[Kind] = None
    level: Optional[Level] = None
    language: Optional[Language] = None
    standard: Optional[Standard] = None
    profile_id: Optional[int] = None       # set: lay out by this profile; null: by the standard
    title: Optional[Short] = None
    discipline: Optional[Short] = None
    teacher: Optional[Lines] = None
    teacher_gender: Optional[Gender] = None
    student_name: Optional[Lines] = None
    student_gender: Optional[Gender] = None
    group: Optional[Short] = None
    ministry: Optional[Short] = None
    institution: Optional[Short] = None
    city: Optional[Short] = None
    faculty: Optional[Short] = None
    department: Optional[Short] = None
    teacher_position: Optional[Short] = None
    work_date: Optional[Short] = None
    goal: Optional[Text] = None
    introduction: Optional[Text] = None
    sections: Optional[Sections] = None
    conclusion: Optional[Text] = None
    bibliography: Optional[Bibliography] = None
    meta: Optional[Meta] = None
    editor_mode: Optional[EditorMode] = None
    latex_source: Optional[LatexText] = None


class ReportResponse(BaseModel):
    id: int
    kind: str
    level: str
    language: str = "uk"
    standard: str = "dstu"
    profile_id: Optional[int] = None
    format_profile: Optional[dict] = None
    title: str
    discipline: str
    teacher: str
    teacher_gender: str
    student_name: str
    student_gender: str
    group: str
    ministry: str
    institution: str
    city: str
    faculty: str
    department: str
    teacher_position: str
    work_date: str
    goal: str
    introduction: Optional[str]
    sections: Optional[Any]
    conclusion: Optional[str]
    bibliography: Optional[list[str]]
    meta: Optional[dict] = None
    editor_mode: str
    latex_source: Optional[str]
    # problems found while parsing latex_source (only in the PATCH response)
    latex_warnings: list[str] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
