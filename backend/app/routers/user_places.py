"""R-130: the user's places (home / work) - set once with the device location, see, delete. The point itself is never returned (privacy)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.database import get_db
from backend.app.routers.auth_otp import get_current_user
from backend.app.routers.jwt_guards import reject_legacy_user_id_query
from backend.app.schemas import APIResponse
from backend.app.services.i6 import user_places

router = APIRouter()


class PlaceIn(BaseModel):
    lat: float
    lon: float
    accuracy_m: Optional[float] = None


@router.get("/places", response_model=APIResponse)
def get_places(auth_user: models.User = Depends(get_current_user), _: None = Depends(reject_legacy_user_id_query), db: Session = Depends(get_db)):
    return APIResponse(ok=True, data={"places": user_places.list_places(db, auth_user.id), "max_accuracy_m": user_places.MAX_ACCURACY_M})


@router.put("/places/{label}", response_model=APIResponse)
def put_place(label: str, body: PlaceIn, auth_user: models.User = Depends(get_current_user), _: None = Depends(reject_legacy_user_id_query),
              db: Session = Depends(get_db)):
    try:
        view = user_places.set_place(db, auth_user.id, label, body.lat, body.lon, body.accuracy_m)
    except user_places.PlaceError as exc:
        code = str(exc.args[0]) if exc.args else "PLACE_INVALID"
        raise HTTPException(status_code=403 if code == "CONSENT_REQUIRED" else 422, detail=code) from exc
    return APIResponse(ok=True, data=view)


@router.delete("/places/{label}", response_model=APIResponse)
def remove_place(label: str, auth_user: models.User = Depends(get_current_user), _: None = Depends(reject_legacy_user_id_query),
                 db: Session = Depends(get_db)):
    try:
        removed = user_places.delete_place(db, auth_user.id, label)
    except user_places.PlaceError as exc:
        raise HTTPException(status_code=422, detail=str(exc.args[0])) from exc
    return APIResponse(ok=True, data={"removed": removed})
