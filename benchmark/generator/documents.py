"""Multi-format synthetic document builder (PDF, DOCX, TXT, plus scanned OCR-layer PDFs)."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document as DocxDocument
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class DocumentSectionBlock:
    heading: str
    clause_id: str | None
    paragraphs: tuple[str, ...]
    table_rows: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class SyntheticDocumentSpec:
    doc_id: str
    case_id: str
    case_family_id: str
    split: str
    filename: str
    relative_path: str
    file_format: str  # pdf, docx, txt
    category: str  # Contract, Policy, Regulatory, Financial, Operational, Evidence
    document_type_expected: str  # TruthGuard DocumentType
    authority_rank_expected: int
    title: str
    org_name: str
    jurisdiction: str
    doc_ref: str
    layout_style: str  # standard, multi_page_report, tabular_memo, scanned_ocr
    effective_date: str | None
    publication_date: str | None
    execution_date: str | None
    expiry_date: str | None
    signatory: str
    header_banner: str
    footer_banner: str
    sections: tuple[DocumentSectionBlock, ...]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderedDocumentResult:
    canonical_text: str
    page_texts: tuple[str, ...]
    file_size_bytes: int


def _wrap_text(text: str, max_chars: int = 86) -> list[str]:
    lines: list[str] = []
    for raw_line in text.splitlines():
        words = raw_line.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        for word in words[1:]:
            if len(cur) + 1 + len(word) <= max_chars:
                cur = f"{cur} {word}"
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def _build_body_blocks(spec: SyntheticDocumentSpec) -> list[tuple[str, str]]:
    """Build ordered (kind, text) blocks for layout-varied document generation."""
    blocks: list[tuple[str, str]] = [
        ("header", spec.header_banner),
        ("title", spec.title),
        ("meta", f"Document Reference: {spec.doc_ref} | Organization: {spec.org_name}"),
        ("meta", f"Jurisdiction: {spec.jurisdiction}"),
    ]
    if spec.publication_date:
        blocks.append(("meta", f"Publication Date: {spec.publication_date}"))
    if spec.execution_date:
        blocks.append(("meta", f"Execution Date: {spec.execution_date}"))
    if spec.effective_date:
        blocks.append(("meta", f"Effective Date: {spec.effective_date}"))
    if spec.expiry_date:
        blocks.append(("meta", f"Expiration Date: {spec.expiry_date}"))

    for sec in spec.sections:
        sec_title = f"{sec.clause_id} — {sec.heading}" if sec.clause_id else sec.heading
        blocks.append(("heading", sec_title))
        for p in sec.paragraphs:
            blocks.append(("para", p))
        if sec.table_rows:
            blocks.append(("table_header", " | ".join(sec.table_rows[0])))
            for row in sec.table_rows[1:]:
                blocks.append(("table_row", " | ".join(row)))

    blocks.append(("sig", f"Authorized Fictional Signatory: {spec.signatory}"))
    blocks.append(("footer", spec.footer_banner))
    return blocks


def _render_standard_pdf(spec: SyntheticDocumentSpec, target_path: Path) -> bytes:
    """Create a realistic, paginated PDF (supports multi-page layouts and bordered tables)."""
    doc = pymupdf.open()
    blocks = _build_body_blocks(spec)

    page = doc.new_page(width=612, height=792)
    y = 54.0
    max_y = 736.0
    page_num = 1

    def _draw_footer(p, num: int) -> None:
        p.insert_text(
            (48, 766),
            f"{spec.doc_ref}  •  FICTIONAL SYNTHETIC BENCHMARK  •  Page {num}",
            fontsize=8.5,
            color=(0.35, 0.35, 0.4),
        )

    for kind, content in blocks:
        wrapped = _wrap_text(content, max_chars=82 if kind != "title" else 64)
        fontsize = 13.5 if kind == "title" else (11.0 if kind == "heading" else 10.0)
        line_step = fontsize + 4.5
        needed = len(wrapped) * line_step + (8 if kind in ("heading", "title") else 4)

        if y + needed > max_y:
            _draw_footer(page, page_num)
            page_num += 1
            page = doc.new_page(width=612, height=792)
            page.insert_text(
                (48, 34),
                f"{spec.header_banner} (cont.)",
                fontsize=8.5,
                color=(0.35, 0.35, 0.4),
            )
            y = 54.0

        # Force multi-page split deliberately for multi_page_report layouts after first section
        if (
            spec.layout_style == "multi_page_report"
            and page_num == 1
            and kind == "sig"
        ):
            _draw_footer(page, page_num)
            page_num += 1
            page = doc.new_page(width=612, height=792)
            page.insert_text((48, 34), f"{spec.header_banner} (Page 2)", fontsize=8.5)
            y = 54.0

        if kind in ("table_header", "table_row"):
            rect = pymupdf.Rect(48, y - fontsize, 564, y + 6)
            page.draw_rect(
                rect,
                color=(0.55, 0.58, 0.65),
                fill=(0.94, 0.96, 0.99) if kind == "table_header" else None,
                width=0.6,
            )

        for line in wrapped:
            page.insert_text((52 if kind.startswith("table") else 48, y), line, fontsize=fontsize)
            y += line_step
        y += 5 if kind in ("heading", "title", "para") else 2

    _draw_footer(page, page_num)
    doc.set_metadata(
        {
            "creationDate": "D:20250101000000Z",
            "modDate": "D:20250101000000Z",
            "producer": "TruthGuardBenchmark",
            "creator": "TruthGuardBenchmark",
        }
    )
    pdf_bytes = doc.tobytes(no_new_id=True)
    doc.close()
    target_path.write_bytes(pdf_bytes)
    return pdf_bytes


def _render_scanned_ocr_pdf(spec: SyntheticDocumentSpec, target_path: Path) -> bytes:
    """Render actual page images via Pillow and overlay an imperfect invisible OCR text layer."""
    blocks = _build_body_blocks(spec)
    img = Image.new("RGB", (1224, 1584), color=(248, 247, 242))
    draw = ImageDraw.Draw(img)

    y_img = 90
    all_lines: list[tuple[float, str]] = []
    for _kind, content in blocks:
        for line in _wrap_text(content, max_chars=78):
            draw.text((88, y_img), line, fill=(32, 34, 38))
            all_lines.append((y_img / 2.0, line))
            y_img += 28
        y_img += 10

    # Add subtle scan speckle lines for authentic raster scan feel
    for offset in range(120, 1500, 320):
        draw.line([(40, offset), (1184, offset + 1)], fill=(230, 228, 222), width=1)

    png_buf = BytesIO()
    img.save(png_buf, format="PNG")
    png_bytes = png_buf.getvalue()

    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(pymupdf.Rect(0, 0, 612, 792), stream=png_bytes)
    # Invisible OCR text layer (render_mode=3) extracted cleanly by PyMuPDF just like OCR PDFs
    for y_pdf, line in all_lines:
        if 24 < y_pdf < 768:
            page.insert_text((44, y_pdf), line, fontsize=9.5, render_mode=3)

    doc.set_metadata(
        {
            "creationDate": "D:20250101000000Z",
            "modDate": "D:20250101000000Z",
            "producer": "TruthGuardBenchmark",
            "creator": "TruthGuardBenchmark",
        }
    )
    pdf_bytes = doc.tobytes(no_new_id=True)
    doc.close()
    target_path.write_bytes(pdf_bytes)
    return pdf_bytes


def _render_docx(spec: SyntheticDocumentSpec, target_path: Path) -> bytes:
    """Create a structured DOCX with headers, footers, numbered clauses, and optional tables."""
    doc = DocxDocument()
    section = doc.sections[0]
    section.header.paragraphs[0].text = spec.header_banner
    section.footer.paragraphs[0].text = f"{spec.doc_ref} | {spec.footer_banner}"

    doc.add_heading(spec.title, level=1)
    doc.add_paragraph(f"Document Reference: {spec.doc_ref} | Organization: {spec.org_name}")
    doc.add_paragraph(f"Jurisdiction: {spec.jurisdiction}")
    if spec.publication_date:
        doc.add_paragraph(f"Publication Date: {spec.publication_date}")
    if spec.execution_date:
        doc.add_paragraph(f"Execution Date: {spec.execution_date}")
    if spec.effective_date:
        doc.add_paragraph(f"Effective Date: {spec.effective_date}")
    if spec.expiry_date:
        doc.add_paragraph(f"Expiration Date: {spec.expiry_date}")

    for sec in spec.sections:
        sec_title = f"{sec.clause_id} — {sec.heading}" if sec.clause_id else sec.heading
        doc.add_heading(sec_title, level=2)
        for p in sec.paragraphs:
            doc.add_paragraph(p)
        if sec.table_rows:
            cols = len(sec.table_rows[0])
            table = doc.add_table(rows=len(sec.table_rows), cols=cols)
            table.style = "Table Grid"
            for r_idx, row in enumerate(sec.table_rows):
                for c_idx, val in enumerate(row):
                    table.cell(r_idx, c_idx).text = val

    doc.add_paragraph(f"Authorized Fictional Signatory: {spec.signatory}")
    doc.core_properties.created = datetime(2025, 1, 1, 0, 0, 0)
    doc.core_properties.modified = datetime(2025, 1, 1, 0, 0, 0)
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    norm_buf = BytesIO()
    with zipfile.ZipFile(buf, "r") as zin, zipfile.ZipFile(
        norm_buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for info in sorted(zin.infolist(), key=lambda i: i.filename):
            fixed_info = zipfile.ZipInfo(filename=info.filename, date_time=(2025, 1, 1, 0, 0, 0))
            fixed_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(fixed_info, zin.read(info.filename))
    raw = norm_buf.getvalue()
    target_path.write_bytes(raw)
    return raw


def _render_txt(spec: SyntheticDocumentSpec, target_path: Path) -> bytes:
    """Create a realistic UTF-8 structured text memo/email/policy/record."""
    lines: list[str] = [spec.header_banner, "=" * 68, spec.title, "=" * 68]
    lines.append(f"Document Reference: {spec.doc_ref}")
    lines.append(f"Organization: {spec.org_name}")
    lines.append(f"Jurisdiction: {spec.jurisdiction}")
    if spec.publication_date:
        lines.append(f"Publication Date: {spec.publication_date}")
    if spec.execution_date:
        lines.append(f"Execution Date: {spec.execution_date}")
    if spec.effective_date:
        lines.append(f"Effective Date: {spec.effective_date}")
    if spec.expiry_date:
        lines.append(f"Expiration Date: {spec.expiry_date}")
    lines.append("")

    for sec in spec.sections:
        sec_title = f"{sec.clause_id} — {sec.heading}" if sec.clause_id else sec.heading
        lines.append(sec_title)
        lines.append("-" * min(60, len(sec_title)))
        lines.extend(sec.paragraphs)
        if sec.table_rows:
            lines.append("")
            for row in sec.table_rows:
                lines.append(" | ".join(row))
        lines.append("")

    lines.append(f"Authorized Fictional Signatory: {spec.signatory}")
    lines.append(spec.footer_banner)

    raw_text = "\n".join(lines)
    raw_bytes = raw_text.encode("utf-8")
    target_path.write_bytes(raw_bytes)
    return raw_bytes


def render_document_file(
    spec: SyntheticDocumentSpec,
    dataset_root: Path,
) -> RenderedDocumentResult:
    """Render physical file on disk AND compute TruthGuard-compatible extracted text offsets."""
    target_path = dataset_root / spec.relative_path
    target_path.parent.mkdir(parents=True, exist_ok=True)

    if spec.file_format == "pdf":
        if spec.layout_style == "scanned_ocr":
            raw = _render_scanned_ocr_pdf(spec, target_path)
        else:
            raw = _render_standard_pdf(spec, target_path)
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            page_texts = tuple(
                "\n".join(line.rstrip() for line in p.get_text("text", sort=True).splitlines()).strip()
                for p in pdf
            )
    elif spec.file_format == "docx":
        raw = _render_docx(spec, target_path)
        doc = DocxDocument(BytesIO(raw))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        page_texts = ("\n".join(line.rstrip() for line in "\n".join(parts).splitlines()).strip(),)
    else:
        raw = _render_txt(spec, target_path)
        decoded = raw.decode("utf-8-sig")
        page_texts = ("\n".join(line.rstrip() for line in decoded.splitlines()).strip(),)

    canonical_text = "\n\f\n".join(page_texts).strip()
    return RenderedDocumentResult(
        canonical_text=canonical_text,
        page_texts=page_texts,
        file_size_bytes=len(raw),
    )


def find_quote_offsets(
    canonical_text: str,
    page_texts: tuple[str, ...],
    quote: str,
) -> tuple[int, int, int]:
    """Locate (page_number, start_offset, end_offset) in the extracted canonical representation."""
    idx = canonical_text.find(quote)
    if idx != -1:
        # Compute page number by counting \n\f\n markers before idx
        page_num = canonical_text[:idx].count("\n\f\n") + 1
        return page_num, idx, idx + len(quote)

    # Whitespace-collapsed fallback inside individual pages (e.g., line wrapped inside PDF)
    norm_quote = " ".join(quote.split())
    cursor = 0
    for p_idx, p_text in enumerate(page_texts, start=1):
        norm_page = " ".join(p_text.split())
        if norm_quote in norm_page:
            return p_idx, cursor, cursor + len(p_text)
        cursor += len(p_text) + 3
    return 1, 0, min(len(quote), len(canonical_text))
