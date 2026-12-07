from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from app.config import settings


# Get the database URL without exposing it
database_url = make_url(
    settings.database_url.get_secret_value()
)

# Use Psycopg 3 as the PostgreSQL driver
if database_url.drivername in ("postgres", "postgresql"):
    database_url = database_url.set(
        drivername="postgresql+psycopg"
    )


# Create the database engine
engine = create_engine(
    database_url,
    pool_pre_ping=True
)


# Create database sessions
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False
)


# Base class for database models
class Base(DeclarativeBase):
    pass


# Database dependency for FastAPI
def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
