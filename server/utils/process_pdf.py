"""PDF -> cover + text chunks. No summary, quiz, audio or video here: the video worker makes those."""
import json
import os
import re
from datetime import datetime

import pymupdf

from config import IMAGES_DIR, JSON_DIR

WORDS_PER_CHUNK = 500


def make_name(title):
    """pdf title + current time, safe for filenames."""
    safe = re.sub(r"[^a-zA-Z0-9]+", "_", title).strip("_") or "untitled"
    return f"{safe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def read_pdf(pdf_path, filename):
    """Returns {"title", "name", "text", "cover_path"}; the cover (first page, png) is saved in images/."""
    doc = pymupdf.open(pdf_path)
    try:
        if doc.page_count == 0:
            raise ValueError("This PDF has no pages.")
        title = (doc.metadata or {}).get("title") or os.path.splitext(filename)[0]
        name = make_name(title)
        cover_path = os.path.join(IMAGES_DIR, f"{name}_cover.png")
        doc[0].get_pixmap(dpi=100).save(cover_path)
        text = "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()

    if not text.strip():
        os.remove(cover_path)
        raise ValueError("No text found in this PDF. Scanned PDFs need OCR first.")
    return {"title": title, "name": name, "text": text, "cover_path": cover_path}


def split_chunks(text, words_per_chunk=WORDS_PER_CHUNK) -> dict:
    """{"chunk_1": "500 words ...", "chunk_2": ...}"""
    words = text.split()
    return {f"chunk_{i // words_per_chunk + 1}": " ".join(words[i:i + words_per_chunk])
            for i in range(0, len(words), words_per_chunk)}


def save_chunks_json(name, chunks: dict) -> str:
    """json/<name>.json with {"chunk_1": {"text": ...}}: the project's record of what was sent."""
    path = os.path.join(JSON_DIR, f"{name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({k: {"text": t} for k, t in chunks.items()}, f, indent=2, ensure_ascii=False)
    return path
