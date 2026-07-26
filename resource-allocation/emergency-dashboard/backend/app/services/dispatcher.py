"""Turns a logged call into a list of resources to send.

Three things here referred to names that do not exist. ``from ..models.call import Call``
named a class the models module never defined (it defines ``EmergencyCall``), and
``_determine_resources`` read ``call.injured`` and ``call.vehicles_involved`` where the
columns are ``injured_count`` and ``vehicle_count`` — so every call into it raised
AttributeError. ``get_dispatcher_service`` also passed the generator returned by
``get_db()`` rather than a session.

Note this is the MTP-1 era placeholder, not the dispatch logic the project actually uses.
The rule that decides what rolls now lives in ``call-agent/frontend/dispatch_policy.py``
and its counts were learned from 77,342 real Delhi dispatches.
"""
from typing import Dict, List

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..db.session import SessionLocal
from ..models.call import EmergencyCall


class DispatcherService:
    def __init__(self, db: Session):
        self.db = db

    def dispatch_resources(self, call: EmergencyCall) -> Dict[str, List[str]]:
        resources = self._determine_resources(call)
        if not resources:
            raise HTTPException(
                status_code=400,
                detail="No resources could be determined for dispatch.")
        return {"resources": resources}

    def _determine_resources(self, call: EmergencyCall) -> List[str]:
        # Placeholder logic. `or 0` because these columns are nullable, and comparing
        # None > 0 raises rather than reading as "nobody reported hurt".
        resources = []
        if (call.injured_count or 0) > 0:
            resources.append(f"{call.injured_count} medical units")
        if call.fire_involved:
            resources.append("fire truck")
        if (call.vehicle_count or 0) > 0:
            resources.append(f"{call.vehicle_count} tow trucks")
        return resources


def get_dispatcher_service() -> DispatcherService:
    # get_db() is a FastAPI dependency generator, not a session — calling it here handed
    # DispatcherService the generator object itself.
    return DispatcherService(SessionLocal())
