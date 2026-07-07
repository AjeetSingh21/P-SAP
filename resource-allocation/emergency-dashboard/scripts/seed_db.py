from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.app.db.base import Base
from backend.app.models.call import Call  # Adjust the import based on your actual model structure

DATABASE_URL = "sqlite:///./test.db"  # Change this to your actual database URL
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def seed_db():
    # Create the database tables
    Base.metadata.create_all(bind=engine)

    # Create a new session
    db = SessionLocal()

    # Seed data for emergency calls
    emergency_calls = [
        Call(location="Main St and 1st Ave", injured_count=2, death_count=0, fire_involved=False, vehicle_count=1),
        Call(location="2nd Ave and 3rd St", injured_count=1, death_count=0, fire_involved=True, vehicle_count=2),
        Call(location="4th St and 5th Ave", injured_count=0, death_count=1, fire_involved=False, vehicle_count=0),
    ]

    # Add emergency calls to the session
    db.add_all(emergency_calls)

    # Commit the session
    db.commit()
    db.close()

if __name__ == "__main__":
    seed_db()