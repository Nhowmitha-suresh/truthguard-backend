"""Database engine, session factory, and FastAPI dependency."""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def create_engine_for_url(database_url_str: str) -> Engine:
    """Create a configured SQLAlchemy Engine with SQLite FK and WAL pragmas."""
    url = make_url(database_url_str)
    connect_args: dict[str, object] = {}
    is_sqlite = url.get_backend_name() == "sqlite"

    if is_sqlite:
        connect_args["check_same_thread"] = False
        database_name = url.database
        if database_name and database_name != ":memory:" and not database_name.startswith("file:"):
            Path(database_name).parent.mkdir(parents=True, exist_ok=True)

    db_engine = create_engine(
        database_url_str,
        connect_args=connect_args,
        pool_pre_ping=True,
    )

    if is_sqlite:
        is_file_db = bool(url.database and url.database != ":memory:")

        @event.listens_for(db_engine, "connect")
        def configure_sqlite_pragmas(dbapi_connection, connection_record):
            """Enable SQLite foreign keys, busy timeout, and WAL mode for file DBs."""
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if is_file_db:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return db_engine


def create_session_factory(db_engine: Engine) -> sessionmaker[Session]:
    """Create a configured SessionLocal factory for an Engine."""
    return sessionmaker(
        bind=db_engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


settings = get_settings()
engine = create_engine_for_url(settings.DATABASE_URL)
SessionLocal = create_session_factory(engine)


def get_db() -> Generator[Session, None, None]:
    """Yield a database session and always close it."""

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
