from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from app.config import settings


class Base(DeclarativeBase):
    pass


_connect_args = {}
_engine_kwargs = {}

if settings.DATABASE_URL.startswith("sqlite"):
    _connect_args = {"check_same_thread": False, "timeout": 30.0}
    _engine_kwargs = {"connect_args": _connect_args}

engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    **_engine_kwargs,
)

# Enable WAL mode, busy timeout, and foreign keys for SQLite
if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    """FastAPI dependency that provides a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create all tables in the database and ensure columns are up-to-date."""
    from sqlalchemy import text

    Base.metadata.create_all(bind=engine)

    if settings.DATABASE_URL.startswith("sqlite"):
        try:
            with engine.connect() as conn:
                existing_cols = [
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(repositories)")).fetchall()
                ]
                desired_columns = [
                    ("owner", "VARCHAR(255)"),
                    ("files_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("functions_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("classes_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("dependencies_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("last_indexed_at", "DATETIME"),
                ]
                for col_name, col_def in desired_columns:
                    if col_name not in existing_cols:
                        conn.execute(text(f"ALTER TABLE repositories ADD COLUMN {col_name} {col_def}"))

                chunk_cols = [
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(code_chunks)")).fetchall()
                ]
                desired_chunk_columns = [
                    ("repository_id", "VARCHAR(36)"),
                    ("commit_hash", "VARCHAR(64)"),
                    ("file_path", "VARCHAR(512)"),
                    ("symbol_name", "VARCHAR(255)"),
                    ("symbol_type", "VARCHAR(64)"),
                    ("start_line", "INTEGER"),
                    ("end_line", "INTEGER"),
                    ("content_hash", "VARCHAR(64)"),
                    ("embedding_model", "VARCHAR(128)"),
                    ("embedding_dim", "INTEGER"),
                ]
                for col_name, col_def in desired_chunk_columns:
                    if col_name not in chunk_cols:
                        conn.execute(text(f"ALTER TABLE code_chunks ADD COLUMN {col_name} {col_def}"))

                conn.commit()
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("SQLite table column check warning: %s", exc)
