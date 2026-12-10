from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from sqlmodel import Session, func, select
from app.database import get_session
from app.models.report import Report, ReportImage
from app.models.user import User
from app.services.auth_service import get_current_user
from app.services.image_store import MAX_IMAGES_PER_REPORT, check_quota, pdf_pages, save_image
from app.limiter import limiter, get_user_email

upload_router = APIRouter()


def _human_number(section_path: str) -> str:
    """'0.1' -> '1.2', matching the section numbering in the document."""
    return ".".join(str(int(p) + 1) if p.isdigit() else p for p in section_path.split("."))


@upload_router.post('/upload/image')
@limiter.limit("60/minute", key_func=get_user_email)
def upload_image(
    request: Request,
    file: UploadFile = File(...),
    report_id: int = Form(...),
    section_index: Optional[int] = Form(None),
    # "0" for a section, "0.1" for its subsection; section_index kept for older clients
    section_path: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if section_path is None:
        if section_index is None:
            raise HTTPException(status_code=422, detail="section_path is required")
        section_path = str(section_index)

    report = session.exec(select(Report).where(Report.id == report_id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=404, detail="Not found")

    check_quota(session, report_id, current_user.id)
    image = save_image(session, report_id, file.file.read(), section_path,
                       caption=f"Зображення {_human_number(section_path)}")
    return {"url": f"/uploads/{image.filename}", "id": image.id,
            "caption": image.caption, "legend": "", "full_page": False, "section_path": image.section_path,
            "position": image.position}


@upload_router.post('/upload/document')
@limiter.limit("10/minute", key_func=get_user_email)
def upload_document(
    request: Request,
    file: UploadFile = File(...),
    report_id: int = Form(...),
    section_path: str = Form(...),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """A document of its own (a PDF) as an appendix: a copy of it, page by page, after the appendix's
    sheet with «ДОДАТОК А» and its name; its pages go on with the page numbering (ДСТУ 3008:2015)."""
    report = session.exec(select(Report).where(Report.id == report_id, Report.user_id == current_user.id)).first()
    if not report:
        raise HTTPException(status_code=404, detail="Not found")
    sections = report.sections or []
    top = section_path.split(".")[0]
    if not top.isdigit() or int(top) >= len(sections) or not sections[int(top)].get("appendix"):
        raise HTTPException(status_code=422, detail="Документ можна вставити лише в додаток")
    pages = pdf_pages(file.file.read())
    check_quota(session, report_id, current_user.id)
    count = session.exec(select(func.count()).select_from(ReportImage).where(ReportImage.report_id == report_id)).one()
    if count + len(pages) > MAX_IMAGES_PER_REPORT:
        raise HTTPException(status_code=409, detail=f"У звіті вже {count} зображень, а в документі {len(pages)} "
                                                    f"сторінок — разом більше за {MAX_IMAGES_PER_REPORT}")
    created = [save_image(session, report_id, page, section_path, caption="", full_page=True) for page in pages]
    return [{"url": f"/uploads/{image.filename}", "id": image.id, "caption": "", "legend": "", "full_page": True,
             "section_path": image.section_path, "position": image.position} for image in created]
