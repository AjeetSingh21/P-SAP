from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
# Relative, not `backend.app.core.config`: the Dockerfile copies this tree in as `app`,
# so a `backend.` prefix names a package that does not exist at runtime.
from ..core.config import settings

# Create a new SQLAlchemy engine instance
engine = create_engine(settings.DATABASE_URL)

# Create a configured "Session" class
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Create a scoped session
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()