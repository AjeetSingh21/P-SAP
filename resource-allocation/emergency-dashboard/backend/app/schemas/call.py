from pydantic import BaseModel
from typing import Optional
from datetime import datetime

class CallBase(BaseModel):
    location: str
    injured_count: Optional[int] = None
    death_count: Optional[int] = None
    fire_involved: Optional[bool] = None
    vehicle_count: Optional[int] = None

class CallCreate(CallBase):
    pass

class CallUpdate(CallBase):
    pass

class Call(CallBase):
    id: int
    event_id: str
    created_at: datetime
    updated_at: datetime

    class Config:
        orm_mode = True