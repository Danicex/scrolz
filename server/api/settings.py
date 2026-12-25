"""User settings API.   GET /settings  ->  current settings   |   PUT /settings  ->  update the ones you send.

Register it in main.py:   from api import settings   +   app.include_router(settings.router)
(then delete the old /user/settings and /user/update/settings routes and the Settings* schemas from api/user.py)
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

import crud
from authentication.auth import get_current_user
from database import SessionDep
from model import (
    BgSoundOption, CaptionColorOption, CaptionFontOption, VideoTemplateOption, VoiceOption,
)

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    voice: VoiceOption
    bg_sound: BgSoundOption
    bg_color: str
    caption_font: CaptionFontOption
    caption_color: CaptionColorOption
    caption_size: int
    video_template: VideoTemplateOption


class SettingsUpdate(BaseModel):
    """Every field is optional: send only what changed."""
    voice: Optional[VoiceOption] = None
    bg_sound: Optional[BgSoundOption] = None
    bg_color: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    caption_font: Optional[CaptionFontOption] = None
    caption_color: Optional[CaptionColorOption] = None
    caption_size: Optional[int] = Field(default=None, ge=8, le=72)
    video_template: Optional[VideoTemplateOption] = None


@router.get("", response_model=SettingsOut)
def get_settings(session: SessionDep, user_id: int = Depends(get_current_user)):
    return crud.get_or_create_user_settings(session, user_id)


@router.put("", response_model=SettingsOut)
def update_settings(
    payload: SettingsUpdate,
    session: SessionDep,
    user_id: int = Depends(get_current_user),
):
    settings = crud.get_or_create_user_settings(session, user_id)
    changes = payload.model_dump(exclude_none=True)
    if not changes:  # nothing to change: just return what is saved
        return settings
    ok, updated = crud.update_data("settings", settings.id, changes, session)
    if not ok:
        raise HTTPException(status_code=404, detail="Settings not found")
    return updated


# ---------------------------------------------------------------- for the video pipeline
# the app stores "video_tmplt_1"; the docker pipeline names its templates after the files in
# create_video/video_templates/ (vt_a.py, vt_b.py, vt_c.py)
PIPELINE_TEMPLATES = {
    "video_tmplt_1": "vt_a",
    "video_tmplt_2": "vt_b",
    "video_tmplt_3": "vt_c",
}


def pipeline_options(settings) -> dict:
    """The user's settings as the `options` object of the pipeline's POST /jobs.
    Call it where the backend builds the job:   options = pipeline_options(crud.get_or_create_user_settings(session, user_id))
    """
    def raw(v):  # enum or plain string -> plain string
        return getattr(v, "value", v)

    return {
        "voice": raw(settings.voice),  # "voice_1".."voice_5" (the pipeline already maps these to Kokoro voices)
        "video_tmpl": PIPELINE_TEMPLATES.get(raw(settings.video_template)),
        # not read by the pipeline yet, sent so it can start using them:
        "bg_sound": raw(settings.bg_sound),
        "bg_color": settings.bg_color,
        "caption_font": raw(settings.caption_font),
        "caption_color": raw(settings.caption_color),
        "caption_size": settings.caption_size,
    }