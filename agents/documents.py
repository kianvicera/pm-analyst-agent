from __future__ import annotations

import csv
import io
import json
from pathlib import Path


class DocumentError(ValueError):
    """Raised when an uploaded document cannot be parsed safely."""


SUPPORTED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".docx", ".pdf", ".xlsx"}


def parse_document(filename: str, content: bytes) -> str:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentError(f"Unsupported file type {extension or '(none)'}")
    if not content:
        raise DocumentError("The file is empty")
    try:
        if extension in {".txt", ".md"}:
            text = content.decode("utf-8-sig").strip()
            if not text:
                raise DocumentError("The file contains no readable text")
            return text
        if extension == ".csv":
            rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
            if not rows:
                raise DocumentError("The CSV file contains no rows")
            headers = [header.strip() or f"Column {index + 1}" for index, header in enumerate(rows[0])]
            text = "\n".join(
                "; ".join(f"{headers[index]}: {cell.strip()}" for index, cell in enumerate(row) if cell.strip())
                for row in rows[1:]
            )
            if not text.strip():
                raise DocumentError("The CSV file contains headers but no data rows")
            return text
        if extension == ".json":
            return json.dumps(json.loads(content.decode("utf-8-sig")), ensure_ascii=False, indent=2)
        if extension == ".docx":
            from docx import Document

            document = Document(io.BytesIO(content))
            paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
            for table in document.tables:
                paragraphs.extend(" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows)
            return "\n".join(paragraphs)
        if extension == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content))
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
            if not text:
                raise DocumentError("No selectable text found; scanned PDFs need OCR before upload")
            return text
        if extension == ".xlsx":
            from openpyxl import load_workbook

            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            lines: list[str] = []
            for sheet in workbook.worksheets:
                lines.append(f"[Sheet: {sheet.title}]")
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value).strip() if value is not None else "" for value in row]
                    if any(values):
                        lines.append(" | ".join(values))
            return "\n".join(lines)
    except DocumentError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, OSError, ValueError, ImportError) as exc:
        raise DocumentError(f"Unable to parse this file: {exc}") from exc
    raise DocumentError(f"No parser is available for {extension}")
