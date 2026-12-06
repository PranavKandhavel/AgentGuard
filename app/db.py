"""Database connection: one engine for the app, one session per request."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Parent class of every table model. It keeps the list of all tables."""


# The engine holds a pool of open connections to Postgres, shared by the whole app.
# pool_pre_ping: test a connection before using it, in case the database restarted.
engine = create_engine(get_settings().database_url, pool_pre_ping=True)

# A factory that makes new sessions bound to our engine.
SessionLocal = sessionmaker(bind=engine)


def get_session() -> Iterator[Session]:
    """Give one request its own session, and always close it afterwards.

    FastAPI runs the code up to `yield`, hands the session to the endpoint,
    then runs the `finally` part when the request is finished, even on error.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
