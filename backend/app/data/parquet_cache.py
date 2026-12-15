from __future__ import annotations

import gc
import io
import os
import tarfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Column, DateTime, Integer, LargeBinary, MetaData, String, Table, select

from app.journal.database import SessionLocal

DEFAULT_DATA_DIR = Path(
    os.getenv("DATA_DIR", str(Path(__file__).resolve().parents[2] / "data"))
)
MAX_SNAPSHOT_BYTES = 45 * 1024 * 1024  # 45 MB safety cap

_metadata = MetaData()
_snapshots = Table(
    "parquet_snapshots",
    _metadata,
    Column("id", String(32), primary_key=True),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("file_count", Integer, nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("payload", LargeBinary, nullable=False),
)


def _ensure_table() -> None:
    with SessionLocal() as db:
        _metadata.create_all(bind=db.get_bind())


def save_parquet_snapshot(data_dir: Path = DEFAULT_DATA_DIR) -> dict:
    """Bundle all *.parquet files under data_dir and upsert into Neon PostgreSQL."""
    if not data_dir.exists():
        return {"saved": False, "reason": "data_dir_missing"}

    files = sorted(data_dir.rglob("*.parquet"))
    if not files:
        return {"saved": False, "reason": "no_parquet_files"}

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tar:
        for path in files:
            arcname = path.relative_to(data_dir).as_posix()
            tar.add(path, arcname=arcname)

    payload = buf.getvalue()
    size_bytes = len(payload)
    buf.close()

    if size_bytes > MAX_SNAPSHOT_BYTES:
        del payload
        gc.collect()
        return {"saved": False, "reason": "snapshot_too_large", "size_bytes": size_bytes}

    _ensure_table()
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        exists = db.execute(
            select(_snapshots.c.id).where(_snapshots.c.id == "latest")
        ).first()
        if exists:
            db.execute(
                _snapshots.update()
                .where(_snapshots.c.id == "latest")
                .values(
                    updated_at=now,
                    file_count=len(files),
                    size_bytes=size_bytes,
                    payload=payload,
                )
            )
        else:
            db.execute(
                _snapshots.insert().values(
                    id="latest",
                    updated_at=now,
                    file_count=len(files),
                    size_bytes=size_bytes,
                    payload=payload,
                )
            )
        db.commit()

    del payload
    gc.collect()
    return {"saved": True, "files": len(files), "size_bytes": size_bytes}


def restore_parquet_snapshot(data_dir: Path = DEFAULT_DATA_DIR) -> dict:
    """Restore Parquet files from Neon only when local ephemeral disk is empty."""
    data_dir.mkdir(parents=True, exist_ok=True)
    if any(data_dir.rglob("*.parquet")):
        return {"restored": False, "reason": "local_files_present"}

    _ensure_table()
    with SessionLocal() as db:
        row = db.execute(
            select(
                _snapshots.c.payload,
                _snapshots.c.file_count,
                _snapshots.c.size_bytes,
            ).where(_snapshots.c.id == "latest")
        ).first()

    if not row or not row.payload:
        return {"restored": False, "reason": "no_snapshot_in_db"}

    base = data_dir.resolve()
    buf = io.BytesIO(row.payload)
    restored = 0
    with tarfile.open(fileobj=buf, mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            target = (base / member.name).resolve()
            if not str(target).startswith(str(base)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(member)
            if src is not None:
                target.write_bytes(src.read())
                restored += 1

    buf.close()
    gc.collect()
    return {"restored": True, "files": restored, "size_bytes": row.size_bytes}