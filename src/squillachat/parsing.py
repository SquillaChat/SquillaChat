"""Local document parsing -> plain text injection (Plan A), and image validation."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
DOC_EXTENSIONS = {
    ".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".java", ".c", ".cpp", ".h", ".sh", ".sql",
    ".html", ".css", ".toml", ".ini", ".log",
}
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024


def parse_pdf(data: bytes) -> str:
    import pdfplumber

    chunks = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            chunks.append(text)
    return "\n\n".join(chunks)


def parse_docx(data: bytes) -> str:
    import docx  # python-docx

    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def parse_xlsx(data: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines = []
    for ws in wb.worksheets:
        lines.append(f"### Sheet: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            vals = ["" if v is None else str(v) for v in row]
            if any(v.strip() for v in vals):
                lines.append(" | ".join(vals))
    return "\n".join(lines)


def parse_pptx(data: bytes) -> str:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    lines = []
    for i, slide in enumerate(prs.slides, start=1):
        lines.append(f"### Slide {i}")
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    lines.append(text)
    return "\n".join(lines)


def parse_plain(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def parse_csv(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")
    out = io.StringIO()
    reader = csv.reader(io.StringIO(text))
    for row in reader:
        out.write(" | ".join(row) + "\n")
    return out.getvalue()


def parse_document(filename: str, data: bytes) -> str:
    """Parse a document into plain text; raises ValueError for unsupported/too-large inputs."""
    ext = Path(filename).suffix.lower()
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"file too large: {filename} ({len(data)} bytes > {MAX_DOCUMENT_BYTES})")
    if ext == ".pdf":
        return parse_pdf(data)
    if ext == ".docx":
        return parse_docx(data)
    if ext in (".xlsx", ".xlsm"):
        return parse_xlsx(data)
    if ext == ".pptx":
        return parse_pptx(data)
    if ext == ".csv":
        return parse_csv(data)
    if ext in DOC_EXTENSIONS:
        return parse_plain(data)
    raise ValueError(f"unsupported document type: {ext or filename}")


def parse_documents_block(files: list[dict]) -> str:
    """Build a structured attachment text block from [{'name', 'data'(bytes)}]."""
    blocks = []
    for f in files:
        name = f.get("name") or "file"
        try:
            text = parse_document(name, f["data"])
        except ValueError as exc:
            blocks.append(f'<file name="{name}" error="{exc}"></file>')
            continue
        blocks.append(f'<file name="{name}">\n{text}\n</file>')
    return "\n\n".join(blocks)


def guess_mime(filename: str, declared: str | None) -> str | None:
    if declared and declared in ALLOWED_IMAGE_TYPES:
        return declared
    ext = Path(filename).suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext)
