"""Document upload API for TruthGuard."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.database.session import get_db
from app.exceptions import DocumentIngestionError
from app.repositories.documents import (
    get_document_by_sha256,
    save_document_ingestion,
)
from app.schemas.documents import (
    DocumentUploadItemResult,
    DocumentUploadResponse,
)
from app.schemas.enums import DocumentType, ProcessingStatus
from app.services.document_classification import (
    classify_document,
    get_authority_rank,
)
from app.services.document_extraction import (
    build_chunks,
    extract_document,
)

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload", response_model=DocumentUploadResponse)
async def upload_documents(
    request: Request,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    """Upload, extract, classify, and persist one or more documents."""

    settings = request.app.state.settings
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)

    results: list[DocumentUploadItemResult] = []

    for uploaded_file in files:
        filename = uploaded_file.filename or "unnamed"
        stored_path: Path | None = None

        try:
            content = await uploaded_file.read(max_bytes + 1)

            if len(content) > max_bytes:
                raise ValueError(f"File exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB upload limit.")

            if not content:
                raise ValueError("The uploaded file is empty.")

            sha256 = hashlib.sha256(content).hexdigest()

            existing = get_document_by_sha256(db, sha256)

            if existing is not None:
                results.append(
                    DocumentUploadItemResult(
                        filename=filename,
                        document_id=existing.document_id,
                        status=ProcessingStatus(existing.status),
                        document_type=DocumentType(existing.document_type),
                        is_duplicate=True,
                    )
                )
                continue

            extracted = extract_document(filename, content)
            classification = classify_document(extracted.full_text)
            extracted_chunks = build_chunks(extracted)

            document_id = str(uuid4())
            version_id = str(uuid4())

            stored_filename = f"{uuid4().hex}{Path(extracted.filename).suffix.lower()}"
            stored_path = upload_dir / stored_filename
            stored_path.write_bytes(content)

            document = Document(
                document_id=document_id,
                filename=extracted.filename[:255],
                file_format=extracted.file_format.value,
                file_size_bytes=len(content),
                sha256=sha256,
                document_type=classification.predicted_type.value,
                classification_confidence=classification.confidence,
                classification_method=classification.method.value,
                classification_evidence_span=classification.evidence_span,
                authority_rank=get_authority_rank(classification.predicted_type),
                status=ProcessingStatus.COMPLETED.value,
                chunk_count=len(extracted_chunks),
                injection_flagged=any(chunk.injection_flagged for chunk in extracted_chunks),
                document_metadata={
                    **extracted.metadata,
                    "stored_filename": stored_filename,
                },
            )

            version = DocumentVersion(
                version_id=version_id,
                document_id=document_id,
                version_label="v1",
            )

            chunks = [
                DocumentChunk(
                    chunk_id=str(uuid4()),
                    document_id=document_id,
                    version_id=version_id,
                    filename=extracted.filename[:255],
                    page_number=chunk.page_number,
                    clause_id=chunk.clause_id,
                    char_start=chunk.char_start,
                    char_end=chunk.char_end,
                    text=chunk.text,
                    injection_flagged=chunk.injection_flagged,
                    injection_patterns=list(chunk.injection_patterns),
                )
                for chunk in extracted_chunks
            ]

            saved_document = save_document_ingestion(
                db,
                document,
                version,
                chunks,
            )

            results.append(
                DocumentUploadItemResult(
                    filename=filename,
                    document_id=saved_document.document_id,
                    status=ProcessingStatus.COMPLETED,
                    document_type=classification.predicted_type,
                    is_duplicate=False,
                )
            )

        except DocumentIngestionError as exc:
            db.rollback()
            if stored_path is not None:
                stored_path.unlink(missing_ok=True)

            results.append(
                DocumentUploadItemResult(
                    filename=filename,
                    status=ProcessingStatus.FAILED,
                    error_message=exc.message,
                )
            )

        except ValueError as exc:
            db.rollback()
            if stored_path is not None:
                stored_path.unlink(missing_ok=True)

            results.append(
                DocumentUploadItemResult(
                    filename=filename,
                    status=ProcessingStatus.FAILED,
                    error_message=str(exc),
                )
            )

        except Exception:
            db.rollback()
            if stored_path is not None:
                stored_path.unlink(missing_ok=True)

            results.append(
                DocumentUploadItemResult(
                    filename=filename,
                    status=ProcessingStatus.FAILED,
                    error_message=(
                        "Document processing failed. Check the file format and server logs."
                    ),
                )
            )

        finally:
            await uploaded_file.close()

    failed_count = sum(item.status == ProcessingStatus.FAILED for item in results)

    return DocumentUploadResponse(
        uploaded_count=len(results) - failed_count,
        failed_count=failed_count,
        items=results,
    )
