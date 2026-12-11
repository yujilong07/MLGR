"""Format profiles (services/profiles.py): the built-in ones and the user's own.

A report laid out by a profile keeps a copy of it (report.format_profile). Changing the profile
updates the copies in the owner's reports that use it; deleting it leaves them as they are."""
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlmodel import Session, func, select

from app.database import get_session
from app.limiter import limiter, get_user_email
from app.models.report import FormatProfile, MethodologyImport, Report
from app.models.user import User
from app.schemas.profile import ImportOut, ProfileIn, ProfileOut, ProfileUpdate
from app.services import methodology_import
from app.services.methodology_text import MAX_FILE_BYTES, TextError, extract_text
from app.services.auth_service import get_current_user
from app.services.profile_library import LIBRARY, public_library
from app.services.profiles import PRESETS, snapshot

profiles_router = APIRouter()
MAX_PROFILES_PER_USER = int(os.getenv("MAX_PROFILES_PER_USER", "50"))
PRESET_NAMES = {"dstu": "ДСТУ 3008:2015 (Україна)", "it": "Італія (університети)", "intl": "Міжнародне (APA)",
                "sk": "Словаччина (університети)"}


def own_profile(session: Session, profile_id: int, user: User) -> FormatProfile:
    profile = session.exec(select(FormatProfile).where(FormatProfile.id == profile_id,
                                                       FormatProfile.user_id == user.id)).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Профіль не знайдено")
    return profile


@profiles_router.get("")
def list_profiles(current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    own = session.exec(select(FormatProfile).where(FormatProfile.user_id == current_user.id)
                       .order_by(FormatProfile.name)).all()
    return {
        "presets": [{"id": key, "name": PRESET_NAMES[key], "family": key, "data": p.model_dump(mode="json")}
                    for key, p in PRESETS.items()],
        "own": [ProfileOut.model_validate(p).model_dump(mode="json") for p in own],
        # made from real methodologies, every instruction listed (services/profile_library.py)
        "library": public_library(),
    }


def _check_limit(session: Session, user: User):
    count = session.exec(select(func.count()).select_from(FormatProfile)
                         .where(FormatProfile.user_id == user.id)).one()
    if count >= MAX_PROFILES_PER_USER:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"У вас уже {count} профілів — це максимум")


@profiles_router.post("/library/{library_id}", response_model=ProfileOut)
@limiter.limit("30/minute", key_func=get_user_email)
def use_library_profile(request: Request, library_id: str, current_user: User = Depends(get_current_user),
                        session: Session = Depends(get_session)):
    """The user's own copy of a library profile: the one they already have, unchanged, or a new one."""
    item = LIBRARY.get(library_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Профіль не знайдено")
    data = item["data"].model_dump(mode="json")
    existing = session.exec(select(FormatProfile).where(FormatProfile.user_id == current_user.id,
                                                        FormatProfile.name == item["name"])).all()
    for profile in existing:
        if profile.data == data:
            return profile
    _check_limit(session, current_user)
    profile = FormatProfile(user_id=current_user.id, name=item["name"], family=item["data"].family, data=data)
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


@profiles_router.post("", response_model=ProfileOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute", key_func=get_user_email)
def create_profile(request: Request, body: ProfileIn, current_user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    _check_limit(session, current_user)
    job = own_import(session, body.import_id, current_user) if body.import_id else None
    profile = FormatProfile(user_id=current_user.id, name=body.name.strip(), family=body.data.family,
                            data=body.data.model_dump(mode="json"))
    session.add(profile)
    session.flush()
    if job:
        job.profile_id = profile.id
        session.add(job)
    session.commit()
    session.refresh(profile)
    return profile


# ── an uploaded methodology → a profile (services/methodology_import.py) ────

def own_import(session: Session, import_id: int, user: User) -> MethodologyImport:
    job = session.exec(select(MethodologyImport).where(MethodologyImport.id == import_id,
                                                       MethodologyImport.user_id == user.id)).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Методичку не знайдено")
    return job


@profiles_router.post("/imports", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/hour;10/day", key_func=get_user_email)
def upload_methodology(request: Request, file: UploadFile = File(...),
                       current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """The model reads the whole methodology part by part, in the background; the editor asks
    GET /profiles/imports/{id} how far it got."""
    data = file.file.read(MAX_FILE_BYTES + 1)
    try:
        text, pages = extract_text(data, file.filename or "")
    except TextError as ex:
        raise HTTPException(status_code=422, detail=str(ex))
    busy = session.exec(select(MethodologyImport).where(
        MethodologyImport.user_id == current_user.id,
        MethodologyImport.status.in_([methodology_import.QUEUED, methodology_import.RUNNING]))).first()
    digest = methodology_import.text_hash(text)
    if busy:
        if busy.text_hash == digest:
            return busy
        raise HTTPException(status_code=409, detail="Уже читаємо іншу методичку — дочекайтеся її")
    job = MethodologyImport(user_id=current_user.id, text_hash=digest, filename=(file.filename or "")[:255],
                            text=text, pages=pages)
    # the same document was read before (by anyone): its result, without the model
    known = session.exec(select(MethodologyImport).where(MethodologyImport.text_hash == digest,
                                                         MethodologyImport.status == methodology_import.DONE)
                         .order_by(MethodologyImport.updated_at.desc())).first()
    if known:
        job.status, job.profile, job.title = methodology_import.DONE, known.profile, known.title
        job.parts_total = job.parts_done = known.parts_total
    session.add(job)
    session.commit()
    session.refresh(job)
    if not known:
        methodology_import.dispatch(job.id)
        session.refresh(job)
    return job


@profiles_router.get("/imports/latest", response_model=Optional[ImportOut])
def latest_import(current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    """The user's last methodology not yet saved as a profile (to come back to it)."""
    job = session.exec(select(MethodologyImport).where(MethodologyImport.user_id == current_user.id,
                                                       MethodologyImport.profile_id.is_(None),
                                                       MethodologyImport.dismissed.is_(False))
                       .order_by(MethodologyImport.created_at.desc())).first()
    if job:
        methodology_import.resume_if_stale(job)
    return job


@profiles_router.get("/imports/{import_id}", response_model=ImportOut)
def get_import(import_id: int, current_user: User = Depends(get_current_user),
               session: Session = Depends(get_session)):
    job = own_import(session, import_id, current_user)
    methodology_import.resume_if_stale(job)
    return job


def _skipped(session: Session, job: MethodologyImport | None) -> list[dict]:
    from app.services.methodology_text import segments
    if not job or job.status != methodology_import.DONE:
        return []
    parts = methodology_import.saved_parts(job.partial)
    if not parts:   # a known document: its reading is with an earlier import of the same text
        for other in session.exec(select(MethodologyImport).where(MethodologyImport.text_hash == job.text_hash)
                                  .order_by(MethodologyImport.id)):
            parts = methodology_import.saved_parts(other.partial)
            if parts:
                break
    return methodology_import.skipped_sentences(segments(job.text), parts or [])


@profiles_router.get("/imports/{import_id}/skipped")
def skipped_sentences(import_id: int, current_user: User = Depends(get_current_user),
                      session: Session = Depends(get_session)):
    """Sentences the model did not take for instructions (headings, contents, examples): the
    student can look through them as well, so that nothing goes unseen."""
    return _skipped(session, own_import(session, import_id, current_user))


@profiles_router.get("/imports/{import_id}/quick")
def quick_import(import_id: int, current_user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    """The methodology read by rules, without the model, at once: the key settings, and every other
    sentence that reads like a rule listed to check by hand. The model's reading goes on meanwhile."""
    from app.services import methodology_quick
    job = own_import(session, import_id, current_user)
    profile, _ = methodology_quick.read(job.text, job.title or _stem(job.filename))
    return {"profile": profile, "title": profile["source"]["title"]}


@profiles_router.get("/imports/{import_id}/quick/skipped")
def quick_skipped(import_id: int, current_user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)):
    """The sentences the quick reading did not take for instructions."""
    from app.services import methodology_quick
    from app.services.methodology_text import segments
    job = own_import(session, import_id, current_user)
    _, parts = methodology_quick.read(job.text)
    return methodology_import.skipped_sentences(segments(job.text), parts)


def _stem(filename: str) -> str:
    return os.path.splitext(filename or "")[0].replace("_", " ").strip()


@profiles_router.get("/{profile_id}/skipped")
def profile_skipped_sentences(profile_id: int, current_user: User = Depends(get_current_user),
                              session: Session = Depends(get_session)):
    """The same for a saved profile made from an uploaded methodology."""
    profile = own_profile(session, profile_id, current_user)
    job = session.exec(select(MethodologyImport).where(MethodologyImport.profile_id == profile.id,
                                                       MethodologyImport.user_id == current_user.id)).first()
    return _skipped(session, job)


@profiles_router.post("/imports/{import_id}/retry", response_model=ImportOut)
@limiter.limit("10/hour", key_func=get_user_email)
def retry_import(request: Request, import_id: int, current_user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    """After an error: go on from the last part that was read."""
    job = own_import(session, import_id, current_user)
    if job.status == methodology_import.ERROR:
        job.status, job.error = methodology_import.QUEUED, ""
        session.add(job)
        session.commit()
        methodology_import.dispatch(job.id)
        session.refresh(job)
    return job


@profiles_router.delete("/imports/{import_id}", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_import(import_id: int, current_user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    """The user does not want this result: it is no longer offered (it stays as a known document)."""
    job = own_import(session, import_id, current_user)
    if job.status in (methodology_import.QUEUED, methodology_import.RUNNING):
        raise HTTPException(status_code=409, detail="Методичку ще читаємо")
    job.dismissed = True
    session.add(job)
    session.commit()
    return None


@profiles_router.put("/{profile_id}", response_model=ProfileOut)
@limiter.limit("60/minute", key_func=get_user_email)
def update_profile(request: Request, profile_id: int, body: ProfileUpdate,
                   current_user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    profile = own_profile(session, profile_id, current_user)
    if body.name is not None:
        profile.name = body.name.strip()
    if body.data is not None:
        profile.data = body.data.model_dump(mode="json")
        profile.family = body.data.family
        # the reports laid out by this profile follow it
        for report in session.exec(select(Report).where(Report.profile_id == profile.id,
                                                        Report.user_id == current_user.id)).all():
            report.format_profile = snapshot(profile.data)
            report.standard = profile.family
            session.add(report)
    profile.updated_at = datetime.now(timezone.utc)
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


@profiles_router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: int, current_user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    profile = own_profile(session, profile_id, current_user)
    # reports keep their copy of the profile, only the link goes
    for report in session.exec(select(Report).where(Report.profile_id == profile.id)).all():
        report.profile_id = None
        session.add(report)
    session.flush()
    session.delete(profile)
    session.commit()
    return None
