"""Safe online SQLite + persistence backup and recovery utility for TruthGuard."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import get_settings


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_db_path(database_url: str) -> Path:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError(f"Backup utility expects a file-backed SQLite URL, got {database_url!r}")
    return Path(url.database).resolve()


def create_backup(
    *,
    backup_root: Path | None = None,
    include_uploads: bool = False,
) -> Path:
    """Create a consistent timestamped snapshot of SQLite, graph JSON, and Chroma."""
    settings = get_settings()
    db_path = _sqlite_db_path(settings.DATABASE_URL)
    if not db_path.exists():
        raise FileNotFoundError(f"Configured SQLite database not found: {db_path}")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    root = (backup_root or (db_path.parent / "backups")).resolve()
    target_dir = root / stamp
    suffix = 1
    while target_dir.exists():
        target_dir = root / f"{stamp}_{suffix}"
        suffix += 1
    target_dir.mkdir(parents=True, exist_ok=False)

    manifest: dict[str, object] = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "source_database": str(db_path),
        "artifacts": {},
    }

    # Consistent SQLite online backup (handles WAL/SHM cleanly without partial reads)
    dest_db = target_dir / "truthguard.db"
    src_conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(dest_db.as_posix())
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    check_conn = sqlite3.connect(f"file:{dest_db.as_posix()}?mode=ro", uri=True)
    try:
        doc_count = check_conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        alembic_row = check_conn.execute("SELECT version_num FROM alembic_version").fetchone()
        alembic_rev = alembic_row[0] if alembic_row else None
    except Exception:
        doc_count = None
        alembic_rev = None
    finally:
        check_conn.close()

    artifacts = manifest["artifacts"]
    assert isinstance(artifacts, dict)
    artifacts["truthguard.db"] = {
        "sha256": _sha256_file(dest_db),
        "size_bytes": dest_db.stat().st_size,
        "alembic_version": alembic_rev,
        "document_count": doc_count,
    }

    graph_path = Path(settings.GRAPH_PERSIST_PATH).resolve()
    if graph_path.exists() and graph_path.is_file():
        dest_graph = target_dir / "knowledge_graph.json"
        shutil.copy2(graph_path, dest_graph)
        artifacts["knowledge_graph.json"] = {
            "source": str(graph_path),
            "sha256": _sha256_file(dest_graph),
            "size_bytes": dest_graph.stat().st_size,
        }

    chroma_dir = Path(settings.CHROMA_PERSIST_DIR).resolve()
    if chroma_dir.exists() and any(p.name != ".gitkeep" for p in chroma_dir.iterdir()):
        dest_chroma = target_dir / "chroma"
        shutil.copytree(chroma_dir, dest_chroma)
        artifacts["chroma"] = {
            "source": str(chroma_dir),
            "file_count": sum(1 for p in dest_chroma.rglob("*") if p.is_file()),
        }

    uploads_dir = Path(settings.UPLOAD_DIR).resolve()
    if include_uploads and uploads_dir.exists():
        dest_uploads = target_dir / "uploads"
        shutil.copytree(uploads_dir, dest_uploads)
        artifacts["uploads"] = {
            "source": str(uploads_dir),
            "file_count": sum(1 for p in dest_uploads.rglob("*") if p.is_file()),
        }

    manifest["restore_note"] = (
        "Stop Uvicorn, then run: "
        f'python -m app.scripts.backup_data --restore "{target_dir}" --confirm'
    )
    (target_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return target_dir


def restore_backup(backup_dir: Path, *, confirm: bool = False) -> Path:
    """Restore SQLite database and graph JSON from a verified backup directory."""
    if not confirm:
        raise ValueError("Refusing to restore without --confirm.")
    resolved = backup_dir.resolve()
    manifest_path = resolved / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Backup manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    db_src = resolved / "truthguard.db"
    if not db_src.exists():
        raise FileNotFoundError(f"Backup database not found: {db_src}")
    expected_sha = ((manifest.get("artifacts") or {}).get("truthguard.db") or {}).get("sha256")
    if expected_sha and _sha256_file(db_src) != expected_sha:
        raise ValueError("Backup SQLite SHA-256 verification failed; aborting restore.")

    settings = get_settings()
    db_dest = _sqlite_db_path(settings.DATABASE_URL)
    db_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(db_src, db_dest)
    for sidecar in (Path(f"{db_dest}-wal"), Path(f"{db_dest}-shm")):
        sidecar.unlink(missing_ok=True)

    graph_src = resolved / "knowledge_graph.json"
    if graph_src.exists():
        graph_dest = Path(settings.GRAPH_PERSIST_PATH).resolve()
        graph_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(graph_src, graph_dest)

    chroma_src = resolved / "chroma"
    if chroma_src.exists() and chroma_src.is_dir():
        chroma_dest = Path(settings.CHROMA_PERSIST_DIR).resolve()
        if chroma_dest.exists():
            shutil.rmtree(chroma_dest)
        shutil.copytree(chroma_src, chroma_dest)

    return db_dest


def main() -> None:
    parser = argparse.ArgumentParser(description="TruthGuard persistence backup/restore utility")
    parser.add_argument("--include-uploads", action="store_true", help="Also copy uploaded files")
    parser.add_argument("--restore", type=Path, default=None, help="Backup folder to restore from")
    parser.add_argument("--confirm", action="store_true", help="Confirm destructive restore")
    args = parser.parse_args()

    if args.restore is not None:
        restored = restore_backup(args.restore, confirm=args.confirm)
        print(json.dumps({"restored_database": str(restored), "from": str(args.restore)}))
        return

    out_dir = create_backup(include_uploads=args.include_uploads)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    print(json.dumps({"backup_dir": str(out_dir), "manifest": manifest}, indent=2))


if __name__ == "__main__":
    main()
