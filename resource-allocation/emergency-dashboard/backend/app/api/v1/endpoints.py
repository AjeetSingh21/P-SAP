"""Call CRUD.

Storage stays an in-memory dict, as it was — this is a demo surface, not a system of record.

The imports were what kept it from ever starting. ``Call`` was pulled from ``..models.call``,
which defines ``EmergencyCall`` and no ``Call`` at all, and ``Dispatcher`` from
``..services.dispatcher``, which defines ``DispatcherService``. Either one raises ImportError
at startup, so none of these routes had ever been reachable. ``Call`` here is a response
schema, so it comes from ``..schemas.call``; the dispatcher import was unused and is gone.
"""
from datetime import datetime, timezone
from itertools import count
from typing import Dict, List

from fastapi import APIRouter, HTTPException

from ...schemas.call import Call, CallCreate, CallUpdate
from ...services.event_id_generator import generate_event_id

router = APIRouter()

# In-memory storage for demonstration purposes
calls_db: Dict[str, Call] = {}
_next_id = count(1)


@router.post("/calls/", response_model=Call)
def create_call(call: CallCreate):
    event_id = generate_event_id()
    new_call = Call(
        **call.model_dump(),
        id=next(_next_id),
        event_id=event_id,
        created_at=datetime.now(timezone.utc),
    )
    calls_db[event_id] = new_call
    return new_call


@router.get("/calls/", response_model=List[Call])
def get_calls():
    return list(calls_db.values())


@router.get("/calls/{event_id}", response_model=Call)
def get_call(event_id: str):
    if event_id not in calls_db:
        raise HTTPException(status_code=404, detail="Call not found")
    return calls_db[event_id]


@router.put("/calls/{event_id}", response_model=Call)
def update_call(event_id: str, call_update: CallUpdate):
    if event_id not in calls_db:
        raise HTTPException(status_code=404, detail="Call not found")
    # model_copy rather than setattr: these are pydantic models, and mutating one in place
    # skips validation, so a bad value would only surface later as a broken response.
    updated = calls_db[event_id].model_copy(
        update={**call_update.model_dump(exclude_unset=True),
                "updated_at": datetime.now(timezone.utc)})
    calls_db[event_id] = updated
    return updated


@router.delete("/calls/{event_id}", response_model=Call)
def delete_call(event_id: str):
    if event_id not in calls_db:
        raise HTTPException(status_code=404, detail="Call not found")
    return calls_db.pop(event_id)
