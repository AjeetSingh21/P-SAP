from sqlalchemy import Column, String, Integer, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from backend.app.db.base import Base
from datetime import datetime

class EmergencyCall(Base):
    __tablename__ = "emergency_calls"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String, unique=True, index=True)
    location = Column(String, index=True)
    injured_count = Column(Integer, nullable=True)
    death_count = Column(Integer, nullable=True)
    fire_involved = Column(String, nullable=True)  # Could be 'Yes' or 'No'
    vehicle_count = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<EmergencyCall(id={self.id}, event_id={self.event_id}, location={self.location})>"