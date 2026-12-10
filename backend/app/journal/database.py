import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config.universe import DATA_DIR


def _resolve_database_url() -> str:
    raw = os.getenv("DATABASE_URL", "").strip()
    if raw:
        # Render / Heroku sometimes provide postgres:// which SQLAlchemy 2 rejects
        if raw.startswith("postgres://"):
            return raw.replace("postgres://", "postgresql://", 1)
        return raw
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db_path = (DATA_DIR / "journal.db").resolve().as_posix()
    return f"sqlite:///{db_path}"


DATABASE_URL = _resolve_database_url()
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=_connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from app.journal import models  # noqa: F401
    Base.metadata.create_all(bind=engine)