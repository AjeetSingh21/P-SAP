from typing import List, Dict
from fastapi import HTTPException
from ..models.call import Call
from ..db.session import get_db
from sqlalchemy.orm import Session

class DispatcherService:
    def __init__(self, db: Session):
        self.db = db

    def dispatch_resources(self, call: Call) -> Dict[str, str]:
        # Logic to determine resources based on the call data
        resources = self._determine_resources(call)
        if not resources:
            raise HTTPException(status_code=400, detail="No resources could be determined for dispatch.")
        
        # Here you would implement the actual dispatch logic
        # For now, we will just return the resources
        return {"resources": resources}

    def _determine_resources(self, call: Call) -> List[str]:
        # Placeholder logic for determining resources
        resources = []
        if call.injured > 0:
            resources.append(f"{call.injured} medical units")
        if call.fire_involved:
            resources.append("fire truck")
        if call.vehicles_involved > 0:
            resources.append(f"{call.vehicles_involved} tow trucks")
        
        return resources

def get_dispatcher_service() -> DispatcherService:
    db = get_db()
    return DispatcherService(db)