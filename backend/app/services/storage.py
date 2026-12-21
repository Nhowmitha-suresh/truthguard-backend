"""Storage backend abstraction for uploaded documents and generated reports."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.config import Settings
from app.exceptions import DocumentIngestionError, NotFoundError


class StorageBackend(Protocol):
    """Protocol abstracting binary blob storage (local filesystem vs S3-compatible)."""

    def save_bytes(self, relative_hint: str, content: bytes) -> str:
        """Persist binary bytes and return an opaque storage key."""

    def read_bytes(self, storage_key: str) -> bytes:
        """Read bytes for a stored key after validating path boundaries."""

    def resolve_local_path(self, storage_key: str) -> Path:
        """Return safe contained local Path when backed by local disk."""

    def delete(self, storage_key: str) -> None:
        """Delete a stored object if it exists."""


class LocalStorageBackend:
    """Path-traversal-safe local filesystem storage backend."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _safe_resolve(self, storage_key: str) -> Path:
        if not storage_key or "\x00" in storage_key or "/" in storage_key or "\\" in storage_key:
            raise DocumentIngestionError("Invalid storage reference key.")
        candidate = (self.base_dir / storage_key).resolve()
        if not candidate.is_relative_to(self.base_dir):
            raise DocumentIngestionError("Storage path escapes permitted root directory.")
        return candidate

    def save_bytes(self, relative_hint: str, content: bytes) -> str:
        suffix = Path(relative_hint).suffix.lower()
        safe_suffix = suffix if suffix in {".pdf", ".docx", ".txt", ".json", ".csv"} else ""
        key = f"{uuid4().hex}{safe_suffix}"
        target = self._safe_resolve(key)
        target.write_bytes(content)
        return key

    def resolve_local_path(self, storage_key: str) -> Path:
        target = self._safe_resolve(storage_key)
        if not target.exists() or not target.is_file():
            raise NotFoundError("Stored document file is not available on disk.")
        return target

    def read_bytes(self, storage_key: str) -> bytes:
        return self.resolve_local_path(storage_key).read_bytes()

    def delete(self, storage_key: str) -> None:
        try:
            target = self._safe_resolve(storage_key)
            target.unlink(missing_ok=True)
        except DocumentIngestionError:
            return


def create_storage_backend(settings: Settings, *, kind: str = "uploads") -> LocalStorageBackend:
    """Construct the active storage backend for uploads or generated reports."""
    base = settings.REPORTS_DIR if kind == "reports" else settings.UPLOAD_DIR
    return LocalStorageBackend(base)
