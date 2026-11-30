"""Deterministic extraction and page-aware chunking for uploaded documents."""

from __future__ import annotations

import re
import zipfile
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import pymupdf
from docx import Document as DocxDocument

from app.exceptions import DocumentIngestionError
from app.schemas.enums import DocumentFormat
from app.security.injection import detect_injection_patterns


@dataclass(frozen=True)
class ExtractedPage:
    """Extracted text and its location in the canonical document text."""

    page_number: int
    text: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class ExtractedDocument:
    """Normalized output from a supported document file."""

    filename: str
    file_format: DocumentFormat
    full_text: str
    pages: tuple[ExtractedPage, ...]
    metadata: dict[str, object]


@dataclass(frozen=True)
class ExtractedChunk:
    """A page-aware text chunk with offsets into the canonical full text."""

    page_number: int
    char_start: int
    char_end: int
    text: str
    clause_id: str | None
    injection_flagged: bool
    injection_patterns: tuple[str, ...]


CLAUSE_PATTERN = re.compile(
    r"^\s*((?:section|clause|article)\s+[\w.-]+|"
    r"\d+(?:\.\d+)*\.?)\s*[:.)-]?",
    re.IGNORECASE,
)


def _normalize_text(value: str) -> str:
    """Normalize line endings and remove invalid control characters."""

    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = "".join(character for character in value if character in "\n\t" or ord(character) >= 32)
    return "\n".join(line.rstrip() for line in value.splitlines()).strip()


def _extract_pdf(content: bytes) -> tuple[list[str], dict[str, object]]:
    """Extract text page by page from a PDF."""

    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.is_encrypted:
                raise DocumentIngestionError("Password-protected PDFs are not supported.")

            pages = [_normalize_text(page.get_text("text", sort=True)) for page in document]

            metadata = {
                "page_count": len(document),
                "pdf_metadata": document.metadata or {},
            }

    except DocumentIngestionError:
        raise
    except Exception as exc:
        raise DocumentIngestionError("The uploaded PDF could not be opened or parsed.") from exc

    return pages, metadata


def _extract_docx(content: bytes) -> tuple[list[str], dict[str, object]]:
    """Extract paragraphs and table text from a DOCX file."""

    try:
        document = DocxDocument(BytesIO(content))

        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]

        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))

        text = _normalize_text("\n".join(parts))

        metadata = {
            "paragraph_count": len(document.paragraphs),
            "table_count": len(document.tables),
            "page_count": None,
        }

    except Exception as exc:
        raise DocumentIngestionError(
            "The uploaded DOCX file could not be opened or parsed."
        ) from exc

    return [text], metadata


def _extract_txt(content: bytes) -> tuple[list[str], dict[str, object]]:
    """Decode a UTF-8 plain-text document."""

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentIngestionError("The uploaded TXT file must use UTF-8 encoding.") from exc

    return [_normalize_text(text)], {"page_count": 1}


def validate_file_signature(filename: str, content: bytes) -> None:
    """Validate extension and magic-byte file signature without trusting MIME types."""

    safe_filename = Path(filename.replace("\\", "/")).name

    if not safe_filename or safe_filename in {".", ".."}:
        raise DocumentIngestionError("A valid filename is required.")

    if not content:
        raise DocumentIngestionError("The uploaded file is empty.")

    extension = Path(safe_filename).suffix.lower()

    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise DocumentIngestionError("Invalid PDF file signature. Expected %PDF- header.")
        return

    if extension == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise DocumentIngestionError(
                "Invalid DOCX file signature. Expected ZIP archive header."
            )
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                names = set(archive.namelist())
                if "word/document.xml" not in names:
                    raise DocumentIngestionError(
                        "Invalid DOCX archive: missing required word/document.xml entry."
                    )
                if archive.testzip() is not None:
                    raise DocumentIngestionError(
                        "Invalid DOCX archive: corrupted ZIP entry detected."
                    )
        except DocumentIngestionError:
            raise
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError) as exc:
            raise DocumentIngestionError(
                "The uploaded DOCX archive is invalid or corrupted."
            ) from exc
        return

    if extension == ".txt":
        if b"\x00" in content:
            raise DocumentIngestionError("Invalid TXT content: binary null bytes are not allowed.")
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentIngestionError("The uploaded TXT file must use UTF-8 encoding.") from exc
        return

    raise DocumentIngestionError("Unsupported file format. Upload a PDF, DOCX, or TXT file.")


def extract_document(filename: str, content: bytes) -> ExtractedDocument:
    """Extract and normalize a PDF, DOCX, or TXT document."""

    validate_file_signature(filename, content)

    safe_filename = Path(filename.replace("\\", "/")).name
    extension = Path(safe_filename).suffix.lower()

    extractors = {
        ".pdf": (DocumentFormat.PDF, _extract_pdf),
        ".docx": (DocumentFormat.DOCX, _extract_docx),
        ".txt": (DocumentFormat.TXT, _extract_txt),
    }

    file_format, extractor = extractors[extension]
    page_texts, metadata = extractor(content)

    pages: list[ExtractedPage] = []
    full_text_parts: list[str] = []
    cursor = 0

    for page_number, page_text in enumerate(page_texts, start=1):
        if full_text_parts:
            full_text_parts.append("\n\f\n")
            cursor += 3

        start = cursor
        full_text_parts.append(page_text)
        cursor += len(page_text)

        pages.append(
            ExtractedPage(
                page_number=page_number,
                text=page_text,
                char_start=start,
                char_end=cursor,
            )
        )

    full_text = "".join(full_text_parts).strip()

    if not full_text:
        raise DocumentIngestionError(
            "No extractable text was found. The document may be scanned or image-only."
        )

    return ExtractedDocument(
        filename=safe_filename,
        file_format=file_format,
        full_text=full_text,
        pages=tuple(pages),
        metadata=metadata,
    )


def _find_clause_id(text: str, current_clause: str | None) -> str | None:
    """Find a section or clause identifier near the beginning of a chunk."""

    for line in text.splitlines():
        match = CLAUSE_PATTERN.match(line)
        if match:
            return match.group(1).strip().rstrip(".")
    return current_clause


def build_chunks(
    extracted: ExtractedDocument,
    *,
    chunk_size: int = 1200,
    overlap: int = 150,
) -> list[ExtractedChunk]:
    """Split extracted pages into overlapping chunks with global offsets."""

    if chunk_size < 1:
        raise ValueError("chunk_size must be greater than zero.")

    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be non-negative and smaller than chunk_size.")

    chunks: list[ExtractedChunk] = []
    current_clause: str | None = None
    step = chunk_size - overlap

    for page in extracted.pages:
        page_text = page.text
        if not page_text:
            continue

        start = 0

        while start < len(page_text):
            end = min(start + chunk_size, len(page_text))
            chunk_text = page_text[start:end].strip()

            if chunk_text:
                current_clause = _find_clause_id(chunk_text, current_clause)
                patterns = tuple(detect_injection_patterns(chunk_text))
                flagged = bool(patterns)

                leading_trim = len(page_text[start:end]) - len(page_text[start:end].lstrip())
                trailing_trim = len(page_text[start:end]) - len(page_text[start:end].rstrip())

                absolute_start = page.char_start + start + leading_trim
                absolute_end = page.char_start + end - trailing_trim

                chunks.append(
                    ExtractedChunk(
                        page_number=page.page_number,
                        char_start=absolute_start,
                        char_end=absolute_end,
                        text=chunk_text,
                        clause_id=current_clause,
                        injection_flagged=flagged,
                        injection_patterns=patterns,
                    )
                )

            if end == len(page_text):
                break

            start += step

    return chunks
