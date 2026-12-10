import os

from fastapi import APIRouter, Depends, HTTPException, Request, status, UploadFile, File, Form
from typing import Optional
from pydantic import BaseModel, Field
from sqlmodel import Session, func, select
from app.database import get_session
from app.models.report import Report, ReportImage
from app.models.user import User
from app.schemas.report import ReportCreate, ReportUpdate, ReportResponse
from app.services.auth_service import get_current_user
from app.services.image_store import (
    check_quota, delete_image as remove_image, ensure_all_local, is_available, ordered, save_image,
)
from app.limiter import limiter, get_user_email
from app.services.locale import DEFAULT_STANDARD
from app.routes.profiles import own_profile
from app.services import profiles as format_profiles
from app.services.generation import delete_files as delete_generated_files
from app.services.latex_doc import parse_latex_body
from app.services import text_check

UNPLACED = "u"
MAX_REPORTS_PER_USER = int(os.getenv("MAX_REPORTS_PER_USER", "300"))

reports_router = APIRouter()

# Plain `def` routes: FastAPI runs them in its thread pool, so the synchronous database calls
# never block the event loop (with `async def` every query to a remote Postgres did).

@reports_router.post('', response_model=ReportResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute", key_func=get_user_email)
def create_report(request: Request, report_data: ReportCreate, current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    count = session.exec(select(func.count()).select_from(Report).where(Report.user_id == current_user.id)).one()
    if count >= MAX_REPORTS_PER_USER:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"У вас уже {count} робіт — це максимум. Видаліть непотрібні, щоб створити нову")
    data = report_data.model_dump()
    if data["standard"] is None:
        data["standard"] = DEFAULT_STANDARD[data["language"]]
    profile_id = data.pop("profile_id")
    new_report = Report(user_id=current_user.id, **data)
    if profile_id is not None:
        apply_profile(session, new_report, profile_id, current_user)
    session.add(new_report)
    session.commit()
    session.refresh(new_report)
    return new_report

@reports_router.get('', response_model=list[ReportResponse], status_code=status.HTTP_200_OK)
def get_reports(current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    reports = session.exec(select(Report).where(Report.user_id == current_user.id)).all()
    return reports

@reports_router.get('/{id}', response_model=ReportResponse, status_code=status.HTTP_200_OK)
def get_report_by_id(id: int, current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    report = session.exec(select(Report).where(Report.id == id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return report

# Autosave sends at most about one request a second while typing
@reports_router.patch('/{id}', response_model=ReportResponse, status_code=status.HTTP_200_OK)
@limiter.limit("240/minute", key_func=get_user_email)
def update_report_by_id(request: Request, id: int, report_data: ReportUpdate, current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    report = session.exec(select(Report).where(Report.id == id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    update_fields = report_data.model_dump(exclude_unset=True)
    profile_id = update_fields.pop("profile_id", ...)
    for field, value in update_fields.items():
        setattr(report, field, value)
    if profile_id is None:
        # laid out by a built-in standard again (only on an explicit null: a report whose
        # profile was deleted keeps its copy while it is edited)
        report.profile_id, report.format_profile = None, None
    elif profile_id is not ...:
        apply_profile(session, report, profile_id, current_user)

    warnings = []
    if report.editor_mode == "latex" and "latex_source" in update_fields:
        # LaTeX mode: the source is the truth — the structure the documents are built from follows it
        warnings = _apply_latex(session, report)
    if update_fields.get("editor_mode") == "form":
        report.latex_source = None

    from datetime import datetime, timezone
    report.updated_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(report)
    return ReportResponse.model_validate(report).model_copy(update={"latex_warnings": warnings})


def apply_profile(session: Session, report: Report, profile_id: int, user: User):
    """Lay the report out by the user's profile: link it and keep a copy of its rules."""
    profile = own_profile(session, profile_id, user)
    report.profile_id = profile.id
    report.format_profile = format_profiles.snapshot(profile.data)
    report.standard = profile.family


def _apply_latex(session: Session, report: Report) -> list[str]:
    images = session.exec(select(ReportImage).where(ReportImage.report_id == report.id)).all()
    parsed = parse_latex_body(report.latex_source or "", report.kind, {img.id for img in images})
    report.sections = parsed["sections"]
    report.conclusion = parsed["conclusion"]
    report.bibliography = parsed["bibliography"]
    if report.kind in ("essay", "course", "thesis"):
        report.introduction = parsed["introduction"]
    else:
        report.goal = parsed["goal"]
    if parsed.get("abbreviations") or isinstance(report.meta, dict) and report.meta.get("abbreviations"):
        report.meta = {**(report.meta or {}), "abbreviations": parsed.get("abbreviations", "")}
    placed = {f["image_id"]: f for f in parsed["figures"]}
    for img in images:
        fig = placed.get(img.id)
        if fig:
            img.section_path, img.position = fig["section_path"], fig["position"]
            if fig["caption"] is not None:
                img.caption = fig["caption"]
            if fig.get("legend") is not None:
                img.legend = fig["legend"]
        else:
            # Not referenced in the source: kept, but stays out of the document
            img.section_path = UNPLACED
        session.add(img)
    return parsed["warnings"]

@reports_router.get('/{id}/check')
@limiter.limit("30/minute", key_func=get_user_email)
def check_report_text(request: Request, id: int, current_user: User = Depends(get_current_user),
                      session: Session = Depends(get_session)):
    """The text checker (services/text_check.py) on the saved report: what the methodology's rules about
    numbers, units, signs, lists, headings and references find in it."""
    report = session.exec(select(Report).where(Report.id == id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    # figures are numbered as in the document: those whose file is there (restored from the database)
    images = ensure_all_local(session, session.exec(
        select(ReportImage).where(ReportImage.report_id == id, ReportImage.section_path != UNPLACED)).all())
    return text_check.check(report, images)


@reports_router.delete('/{id}', status_code=status.HTTP_204_NO_CONTENT)
def delete_report_by_id(id: int, current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    report = session.exec(select(Report).where(Report.id == id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    for image in session.exec(select(ReportImage).where(ReportImage.report_id == id)).all():
        remove_image(session, image, commit=False)
    delete_generated_files(session, id)
    session.delete(report)
    session.commit()
    return None

@reports_router.post('/{id}/images', status_code=status.HTTP_201_CREATED)
@limiter.limit("60/minute", key_func=get_user_email)
def upload_image(
    request: Request,
    id: int,
    file: UploadFile = File(...),
    caption: str = Form(...),
    section_path: str = Form(...),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    report = session.exec(select(Report).where(Report.id == id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    check_quota(session, id, current_user.id)
    image = save_image(session, id, file.file.read(), section_path, caption)
    return {"id": image.id, "filename": image.filename, "caption": image.caption}

class ImageUpdate(BaseModel):
    caption: Optional[str] = Field(default=None, max_length=500)
    legend: Optional[str] = Field(default=None, max_length=2000)     # explanatory data under the figure
    # moves the image when sections are deleted or reordered: "0" / "0.1"
    # "u" — uploaded but not placed in any section (LaTeX mode); not in the document
    section_path: Optional[str] = Field(default=None, pattern=r"^(\d+(\.\d+){0,3}|u)$")
    position: Optional[int] = Field(default=None, ge=0)


def _image_out(image: ReportImage, available: bool = True):
    return {
        "id": image.id,
        "url": f"/uploads/{image.filename}",
        "caption": image.caption,
        "legend": image.legend or "",
        "full_page": bool(image.full_page),
        "section_path": image.section_path,
        "position": image.position,
        # False for old uploads whose file was wiped from the server before bytes went to the DB
        "available": available,
    }


def _own_image(report_id: int, image_id: int, user: User, session: Session) -> ReportImage:
    image = session.exec(
        select(ReportImage)
        .join(Report, Report.id == ReportImage.report_id)
        .where(ReportImage.id == image_id, ReportImage.report_id == report_id, Report.user_id == user.id)
    ).first()
    if not image:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return image


@reports_router.get('/{id}/images')
def list_images(id: int, current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    report = session.exec(select(Report).where(Report.id == id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    images = ordered(session.exec(select(ReportImage).where(ReportImage.report_id == id)).all())
    return [_image_out(img, is_available(session, img)) for img in images]


@reports_router.patch('/{id}/images/{image_id}')
def update_image(id: int, image_id: int, body: ImageUpdate,
                               current_user: User = Depends(get_current_user),
                               session: Session = Depends(get_session)):
    image = _own_image(id, image_id, current_user, session)
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(image, field, value)
    session.add(image)
    session.commit()
    session.refresh(image)
    return _image_out(image)


@reports_router.delete('/{id}/images/{image_id}', status_code=status.HTTP_204_NO_CONTENT)
def delete_image(id: int, image_id: int, current_user: User = Depends(get_current_user),
                       session: Session = Depends(get_session)):
    image = _own_image(id, image_id, current_user, session)
    remove_image(session, image)
    return None
