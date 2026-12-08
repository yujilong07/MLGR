"""Format profiles (services/profiles.py): the built-in ones and the user's own.

A report laid out by a profile keeps a copy of it (report.format_profile). Changing the profile
updates the copies in the owner's reports that use it; deleting it leaves them as they are."""
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session, func, select

from app.database import get_session
from app.limiter import limiter, get_user_email
from app.models.report import FormatProfile, Report
from app.models.user import User
from app.schemas.profile import ProfileIn, ProfileOut, ProfileUpdate
from app.services.auth_service import get_current_user
from app.services.profiles import PRESETS

profiles_router = APIRouter()
MAX_PROFILES_PER_USER = int(os.getenv("MAX_PROFILES_PER_USER", "50"))
PRESET_NAMES = {"dstu": "ДСТУ 3008:2015 (Україна)", "it": "Італія (університети)", "intl": "Міжнародне (APA)"}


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
    }


@profiles_router.post("", response_model=ProfileOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute", key_func=get_user_email)
def create_profile(request: Request, body: ProfileIn, current_user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    count = session.exec(select(func.count()).select_from(FormatProfile)
                         .where(FormatProfile.user_id == current_user.id)).one()
    if count >= MAX_PROFILES_PER_USER:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"У вас уже {count} профілів — це максимум")
    profile = FormatProfile(user_id=current_user.id, name=body.name.strip(), family=body.data.family,
                            data=body.data.model_dump(mode="json"))
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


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
            report.format_profile = profile.data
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
