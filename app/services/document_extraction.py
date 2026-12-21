"""Deterministic extraction and page-aware chunking for uploaded documents."""

from __future__ import annotations

import importlib.util
import re
import shutil
import unicodedata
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


_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_PDF_DEHYPHENATE_RE = re.compile(r"([a-z]{2,})-\n([a-z]{2,})")


def _normalize_text(value: str) -> str:
    """Preprocess extracted text: NFKC, smart quotes, zero-width/NBSP, and control chars."""
    value = unicodedata.normalize("NFKC", value)
    value = _ZERO_WIDTH_RE.sub("", value)
    value = (
        value.replace("\u00a0", " ")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    value = "".join(character for character in value if character in "\n\t" or ord(character) >= 32)
    return "\n".join(line.rstrip() for line in value.splitlines()).strip()


_PDF_CONTINUATION_ABBREV_RE = re.compile(
    r"\b(?:Ltd|Inc|Corp|PLC|LLC|Co|No|Dr|Mr|Mrs|Ms|St|Ref|vs|Sec|Art|Fig|Par|Approx)\.$",
    re.IGNORECASE,
)
_PDF_LABEL_START_RE = re.compile(
    r"^(?:Document\s+Reference|Document\s+ID|Doc(?:ument)?\s+ID|Reference\s+ID|Policy\s+ID|"
    r"Organization|Jurisdiction|Publication\s+Date|Execution\s+Date|Issued(?:\s+Date)?|"
    r"Effective(?:\s+Date)?\s*:|Expiration\s+Date|Expiry\s+Date|Authority\s*:|Version\s*:|"
    r"Authorized\b|Replaced\s+Provision\b|SYNTHETIC\b|"
    r"Clause\s+\d|Section\s+\d|Article\s+\d|Table\s+\d|\d+(?:\.\d+)*\.\s+[A-Z]|"
    r"Parameter\b|Reference\b|[-=*|•])",
    re.IGNORECASE,
)
_PDF_NUMBERED_HEADING_RE = re.compile(r"^\d+(?:\.\d+)*\.\s+[A-Za-z][A-Za-z0-9\s,&/\-]{1,65}$")
_PDF_CLAUSE_VERB_RE = re.compile(
    r"\b(?:is|are|was|were|be|shall|must|may|can|will|should|requires?|applies|"
    r"governs|allows?|permits?|prohibits?)\b",
    re.IGNORECASE,
)
_OCR_NOISE_RE = re.compile(
    r"(?:\b(?:19|20)[OolI]\d[-/][0-9OolI]{2}|"
    r"\b\d+[OolI]+\s*(?:days?|weeks?|months?|years?|USD|EUR|GBP)\b|"
    r"[a-z]{2,}-\n[a-z]{2,}|\ufffd)",
)


def _reflow_pdf_wrapped_lines(page_text: str) -> str:
    """Rejoin soft-wrapped prose lines in PDF text while keeping headings, fields, and tables."""
    page_text = _PDF_DEHYPHENATE_RE.sub(r"\1\2", page_text)
    raw_lines = page_text.splitlines()
    if len(raw_lines) <= 1:
        return page_text

    out: list[str] = []
    for raw in raw_lines:
        curr = raw.strip()
        if not curr:
            if out and out[-1] != "":
                out.append("")
            continue
        if not out or out[-1] == "":
            out.append(curr)
            continue

        prev = out[-1]
        if (
            "|" in prev
            and not _PDF_LABEL_START_RE.match(curr)
            and "|" not in curr
            and len(curr.split()) <= 6
            and re.search(
                r"\|\s*(?:Authority|Policy\s+Owner|Owner|Issued\s+by|Approved\s+by)\s*:\s*[A-Za-z][^|]*$",
                prev,
                re.IGNORECASE,
            )
        ):
            out[-1] = f"{prev} {curr}"
            continue

        if (
            "|" in prev
            or "|" in curr
            or prev.startswith(("===", "---"))
            or curr.startswith(("===", "---"))
            or _PDF_LABEL_START_RE.match(curr)
            or prev.endswith((":", ";"))
        ):
            out.append(curr)
            continue

        # Never merge a numbered section heading (e.g. "1. Data handling") into the following text.
        if (
            _PDF_NUMBERED_HEADING_RE.match(prev)
            and not _PDF_CLAUSE_VERB_RE.search(prev)
            and not prev.lower().endswith(
                (",", "-", "of", "the", "a", "an", "to", "in", "by", "and", "or")
            )
        ):
            out.append(curr)
            continue

        # Join if previous line ended with an abbreviation or lacked terminal sentence punctuation
        # (unless it looks like a short title heading).
        ends_abbrev = bool(_PDF_CONTINUATION_ABBREV_RE.search(prev))
        ends_terminal = prev.endswith((".", "!", "?")) and not ends_abbrev
        looks_like_short_heading = (
            len(prev) <= 58
            and ":" not in prev
            and not prev.endswith((",", "-", "of", "the", "a", "an", "to", "in", "by", "and", "or"))
            and " " in prev
            and prev.split()[-1][0:1].isupper()
            and curr[0:1].isupper()
            and not ends_abbrev
            and not re.match(r"^(?:USD|EUR|GBP|Ltd|Inc|Corp|PLC)\b", curr)
        )
        if not ends_terminal and not looks_like_short_heading:
            out[-1] = f"{prev} {curr}"
        else:
            out.append(curr)

    return "\n".join(out)


def _extract_pdf_page_tables(page: pymupdf.Page) -> list[str]:
    """Extract structured pipe-delimited table rows from a PDF page via PyMuPDF."""
    table_blocks: list[str] = []
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", None) or []
    except Exception:
        return table_blocks

    for tbl in tables:
        try:
            rows = tbl.extract() or []
        except Exception:
            continue
        formatted_rows: list[str] = []
        for row in rows:
            cells = [
                re.sub(r"\s+", " ", (cell or "").strip())
                for cell in row
            ]
            if any(cells):
                formatted_rows.append(" | ".join(cells))
        if formatted_rows:
            table_blocks.append("\n".join(formatted_rows))
    return table_blocks


def _try_ocr_pdf_page(page: pymupdf.Page) -> tuple[str | None, str]:
    """Attempt local OCR on an image-only PDF page when pytesseract and tesseract exist."""
    if importlib.util.find_spec("pytesseract") is None or shutil.which("tesseract") is None:
        return None, "OCR_UNAVAILABLE"
    try:
        import pytesseract
        from PIL import Image

        pix = page.get_pixmap(dpi=200)
        img = Image.open(BytesIO(pix.tobytes("png")))
        text = pytesseract.image_to_string(img) or ""
        normalized = _normalize_text(text)
        if normalized:
            return normalized, "OCR_COMPLETED"
        return None, "OCR_EMPTY"
    except Exception:
        return None, "OCR_FAILED"


def _extract_pdf(content: bytes) -> tuple[list[str], dict[str, object]]:
    """Extract text, tables, and per-page OCR diagnostics from a PDF."""

    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.is_encrypted:
                raise DocumentIngestionError("Password-protected PDFs are not supported.")

            pages: list[str] = []
            page_diagnostics: list[dict[str, object]] = []
            tables_extracted = 0
            ocr_required = False
            ocr_applied_pages: list[int] = []
            ocr_unavailable_pages: list[int] = []

            for page_idx, page in enumerate(document, start=1):
                native_raw = _normalize_text(page.get_text("text", sort=True))
                table_blocks = _extract_pdf_page_tables(page)
                if table_blocks:
                    tables_extracted += len(table_blocks)
                    # Append structured table rows if not already represented with pipe delimiters
                    missing_tables = [
                        tb for tb in table_blocks if tb.splitlines()[0] not in native_raw
                    ]
                    if missing_tables:
                        native_raw = (
                            f"{native_raw}\n\n" + "\n\n".join(missing_tables)
                            if native_raw
                            else "\n\n".join(missing_tables)
                        )

                has_images = bool(page.get_images(full=True))
                ocr_status = "NOT_NEEDED"
                page_text = native_raw

                if len(native_raw.strip()) < 20 and has_images:
                    ocr_required = True
                    ocr_text, ocr_status = _try_ocr_pdf_page(page)
                    if ocr_text:
                        page_text = f"{native_raw}\n{ocr_text}".strip() if native_raw else ocr_text
                        ocr_applied_pages.append(page_idx)
                    elif ocr_status in {"OCR_UNAVAILABLE", "OCR_FAILED"}:
                        ocr_unavailable_pages.append(page_idx)

                reflowed = _reflow_pdf_wrapped_lines(page_text)
                pages.append(reflowed)
                page_diagnostics.append(
                    {
                        "page_number": page_idx,
                        "char_count": len(reflowed),
                        "has_images": has_images,
                        "tables_on_page": len(table_blocks),
                        "ocr_status": ocr_status,
                    }
                )

            ocr_noise_detected = any(bool(_OCR_NOISE_RE.search(p)) for p in pages)
            metadata: dict[str, object] = {
                "page_count": len(document),
                "pdf_metadata": document.metadata or {},
                "tables_extracted": tables_extracted,
                "ocr_required": ocr_required,
                "ocr_applied_pages": ocr_applied_pages,
                "ocr_unavailable_pages": ocr_unavailable_pages,
                "page_diagnostics": page_diagnostics,
            }
            if ocr_noise_detected:
                metadata["ocr_noise_detected"] = True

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
            "docx_metadata": {
                "title": getattr(document.core_properties, "title", None) or None,
                "author": getattr(document.core_properties, "author", None) or None,
            },
        }

    except Exception as exc:
        raise DocumentIngestionError(
            "The uploaded DOCX file could not be opened or parsed."
        ) from exc

    return [text], metadata


def _decode_text_bytes(content: bytes) -> tuple[str, str]:
    """Decode plain-text bytes safely across UTF-8, UTF-16 BOM, CP1252, and Latin-1."""
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16"), "utf-16"
    if b"\x00" in content:
        raise DocumentIngestionError("Invalid TXT content: binary null bytes are not allowed.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1"), "latin-1"


def _extract_txt(content: bytes) -> tuple[list[str], dict[str, object]]:
    """Decode a plain-text document safely and preserve paragraph structure."""
    text, encoding = _decode_text_bytes(content)
    return [_normalize_text(text)], {"page_count": 1, "text_encoding": encoding}


_BINARY_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "PNG image"),
    (b"\xff\xd8\xff", "JPEG image"),
    (b"GIF87a", "GIF image"),
    (b"GIF89a", "GIF image"),
    (b"MZ", "Windows executable"),
    (b"\x7fELF", "ELF binary"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "Legacy binary DOC/OLE2 container"),
)


def detect_file_format(filename: str, content: bytes) -> DocumentFormat:
    """Detect supported document format using content magic bytes and structure first."""
    safe_filename = Path(filename.replace("\\", "/")).name
    if not safe_filename or safe_filename in {".", ".."}:
        raise DocumentIngestionError("A valid filename is required.")
    if not content:
        raise DocumentIngestionError("The uploaded file is empty.")

    extension = Path(safe_filename).suffix.lower()

    if content.startswith(b"%PDF-"):
        if extension in {".docx", ".txt"}:
            raise DocumentIngestionError(
                f"Invalid {extension.upper().lstrip('.')} signature: "
                f"extension '{extension}' does not match PDF header."
            )
        return DocumentFormat.PDF

    if content.startswith(b"PK\x03\x04"):
        if extension in {".pdf", ".txt"}:
            raise DocumentIngestionError(
                f"Invalid {extension.upper().lstrip('.')} file signature: "
                f"extension '{extension}' does not match ZIP/DOCX container."
            )
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                names = set(archive.namelist())
                if "word/document.xml" not in names:
                    raise DocumentIngestionError(
                        "Unsupported ZIP archive: missing required word/document.xml for DOCX."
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
        return DocumentFormat.DOCX

    for sig, label in _BINARY_SIGNATURES:
        if content.startswith(sig):
            raise DocumentIngestionError(
                f"Unsupported file format: detected {label}. Upload a PDF, DOCX, or TXT file."
            )

    if extension == ".pdf":
        raise DocumentIngestionError("Invalid PDF file signature. Expected %PDF- header.")
    if extension == ".docx":
        raise DocumentIngestionError("Invalid DOCX file signature. Expected ZIP archive header.")

    # .txt enforces UTF-8 (preserving Stage 1 contract); extensionless files allow CP1252/Latin-1
    if extension == ".txt":
        if b"\x00" in content:
            raise DocumentIngestionError("Invalid TXT content: binary null bytes are not allowed.")
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentIngestionError("The uploaded TXT file must use UTF-8 encoding.") from exc
        return DocumentFormat.TXT

    if extension in {"", ".md", ".csv", ".log"} or not extension.startswith(
        (".png", ".jpg", ".jpeg", ".gif", ".exe", ".zip", ".rar", ".7z", ".xlsx", ".pptx")
    ):
        _decode_text_bytes(content)
        return DocumentFormat.TXT

    raise DocumentIngestionError("Unsupported file format. Upload a PDF, DOCX, or TXT file.")


def validate_file_signature(filename: str, content: bytes) -> None:
    """Validate filename, non-empty content, and content-based file signature."""
    detect_file_format(filename, content)


def extract_document(filename: str, content: bytes) -> ExtractedDocument:
    """Extract and normalize a PDF, DOCX, or TXT document."""

    file_format = detect_file_format(filename, content)
    safe_filename = Path(filename.replace("\\", "/")).name

    extractors = {
        DocumentFormat.PDF: _extract_pdf,
        DocumentFormat.DOCX: _extract_docx,
        DocumentFormat.TXT: _extract_txt,
    }

    extractor = extractors[file_format]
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
        ocr_unavail = metadata.get("ocr_unavailable_pages") or []
        if ocr_unavail:
            raise DocumentIngestionError(
                f"No extractable text was found (scanned/image-only PDF detected on page(s) "
                f"{ocr_unavail}, and local OCR engine is unavailable)."
            )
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

    for page in extracted.pages:
        page_text = page.text
        if not page_text:
            continue

        start = 0

        while start < len(page_text):
            raw_end = min(start + chunk_size, len(page_text))
            end = raw_end
            if end < len(page_text):
                # Prefer paragraph/section boundaries so headings, tables, and clauses stay intact.
                min_boundary = start + max(1, chunk_size // 2)
                para_pos = page_text.rfind("\n\n", min_boundary, raw_end)
                if para_pos > min_boundary:
                    end = para_pos + 2
                else:
                    newline_pos = page_text.rfind("\n", min_boundary, raw_end)
                    if newline_pos > min_boundary:
                        end = newline_pos + 1
                    else:
                        sent_pos = max(
                            page_text.rfind(". ", min_boundary, raw_end),
                            page_text.rfind("? ", min_boundary, raw_end),
                            page_text.rfind("! ", min_boundary, raw_end),
                        )
                        if sent_pos > min_boundary:
                            end = sent_pos + 2
                        else:
                            space_pos = page_text.rfind(" ", min_boundary, raw_end)
                            if space_pos > min_boundary:
                                end = space_pos + 1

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

            if end >= len(page_text):
                break

            next_start = max(start + 1, end - overlap)
            if (
                next_start < len(page_text)
                and next_start > 0
                and page_text[next_start - 1] not in " \n\t"
            ):
                ws = page_text.find(" ", next_start, end)
                if ws != -1:
                    next_start = ws + 1
            start = next_start

    return chunks
