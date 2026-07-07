from fastapi import APIRouter, HTTPException
from typing import List
from ..models.call import Call
from ..schemas.call import CallCreate, CallUpdate
from ..services.dispatcher import Dispatcher
from ..services.event_id_generator import generate_event_id

router = APIRouter()

# In-memory storage for demonstration purposes
calls_db = {}

@router.post("/calls/", response_model=Call)
def create_call(call: CallCreate):
    event_id = generate_event_id()
    new_call = Call(**call.dict(), event_id=event_id)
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
    updated_call = calls_db[event_id]
    for key, value in call_update.dict(exclude_unset=True).items():
        setattr(updated_call, key, value)
    return updated_call

@router.delete("/calls/{event_id}", response_model=Call)
def delete_call(event_id: str):
    if event_id not in calls_db:
        raise HTTPException(status_code=404, detail="Call not found")
    return calls_db.pop(event_id)