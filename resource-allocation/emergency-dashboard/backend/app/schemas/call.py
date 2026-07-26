from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class CallBase(BaseModel):
    location: str
    injured_count: Optional[int] = None
    death_count: Optional[int] = None
    fire_involved: Optional[bool] = None
    vehicle_count: Optional[int] = None


class CallCreate(CallBase):
    pass


class CallUpdate(CallBase):
    # An update sends only the fields it changes, so location is optional here too —
    # inheriting it as required made every partial update a 422.
    location: Optional[str] = None


class Call(CallBase):
    # `orm_mode` was renamed `from_attributes` in pydantic v2.
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    created_at: datetime
    # The table has no updated_at column, so this stays optional rather than failing
    # validation on every response for a field that nothing sets.
    updated_at: Optional[datetime] = None
