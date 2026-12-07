from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

import crud
from authentication.auth import CurrentUser
from database import SessionDep

router = APIRouter(prefix="/saved", tags=["saved"])


class SavedPayload(BaseModel):
    project_id: int
    chunk_id: int
    chunk_index: int
    text: str
  


@router.post("/save_content", status_code=status.HTTP_201_CREATED)
def save_content(payload: SavedPayload, session: SessionDep, user_id: CurrentUser):
    obj_dict = {
        "project_id": payload.project_id,
        "chunk_id": payload.chunk_id,
        "chunk_index": payload.chunk_index,
        "text": payload.text,
        "user_id": user_id,
    }
    return crud.create_data("saved", obj_dict, session=session)

@router.get("/view/saved")
def read_saved_content(session: SessionDep, user_id: CurrentUser):
    return crud.read_user_object("saved", session, user_id)


@router.get("/view/saved/{save_id}")
def read_single_saved(save_id: int, session: SessionDep, user_id: CurrentUser):
    data = crud.get_user_single_data(save_id, "saved", session, user_id)
    if not data:
        raise HTTPException(status_code=404, detail="Saved item not found")
    return data


@router.delete("/save_content/{save_id}")
def delete_saved_content(save_id: int, session: SessionDep, user_id: CurrentUser):
    deleted = crud.delete_user_data("saved", save_id, session, user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved item not found")
    return {"message": "Saved item deleted"}


@router.get("/view/activities")
def read_activities(session: SessionDep, user_id: CurrentUser):
    return crud.read_user_object("activity", session, user_id)