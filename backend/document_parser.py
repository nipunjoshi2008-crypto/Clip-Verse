import os
import re
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("document_parser")

def extract_text_from_document(file_path: str, max_words: int = 4000) -> str:
    """
    Extract readable text content from uploaded reference documents
    (PDF, DOCX, TXT, MD, JSON, SRT, VTT) to guide the AI clipping engine.
    """
    if not file_path or not os.path.exists(file_path):
        return ""

    path = Path(file_path)
    ext = path.suffix.lower()
    raw_text = ""

    try:
        if ext in (".txt", ".md", ".json", ".srt", ".vtt", ".csv"):
            raw_text = _extract_plain_text(file_path)
        elif ext == ".pdf":
            raw_text = _extract_pdf_text(file_path)
        elif ext in (".docx", ".doc"):
            raw_text = _extract_docx_text(file_path)
        else:
            # Fallback attempt plain text
            raw_text = _extract_plain_text(file_path)
    except Exception as e:
        logger.warning(f"Error extracting text from document {file_path}: {e}")
        return ""

    # Normalize whitespace
    cleaned = re.sub(r"[ \t]+", " ", raw_text)
    cleaned = re.sub(r"\n\s*\n+", "\n\n", cleaned).strip()

    # Limit to max_words to stay safely within AI prompt token limits
    words = cleaned.split()
    if len(words) > max_words:
        cleaned = " ".join(words[:max_words]) + f"\n... [Truncated: {len(words)} total words]"

    return cleaned

def _extract_plain_text(file_path: str) -> str:
    for encoding in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
        try:
            with open(file_path, "r", encoding=encoding, errors="ignore") as f:
                return f.read()
        except Exception:
            continue
    return ""

def _extract_pdf_text(file_path: str) -> str:
    text_parts = []
    try:
        from pypdf import PdfReader
        reader = PdfReader(file_path)
        for idx, page in enumerate(reader.pages):
            page_text = page.extract_text() or ""
            if page_text.strip():
                text_parts.append(page_text.strip())
            # Don't read more than 50 pages for clipping guidance
            if idx > 50:
                break
    except Exception as e:
        logger.warning(f"pypdf extraction failed for {file_path}: {e}")
    return "\n\n".join(text_parts)

def _extract_docx_text(file_path: str) -> str:
    text_parts = []
    try:
        import docx
        doc = docx.Document(file_path)
        for p in doc.paragraphs:
            if p.text.strip():
                text_parts.append(p.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    text_parts.append(row_text)
    except Exception as e:
        logger.warning(f"python-docx extraction failed for {file_path}: {e}")
    return "\n".join(text_parts)
