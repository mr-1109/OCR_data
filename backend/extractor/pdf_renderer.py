from __future__ import annotations

from typing import Dict, List

import fitz
import numpy as np


def render_pdf_pages(pdf_bytes: bytes, scale: float = 2.5) -> List[Dict]:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    rendered_pages: List[Dict] = []
    matrix = fitz.Matrix(scale, scale)
    for index, page in enumerate(document):
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        buffer = np.frombuffer(pix.samples, dtype=np.uint8)
        image = buffer.reshape(pix.height, pix.width, pix.n).copy()
        rendered_pages.append(
            {
                "page_index": index,
                "page_number": index + 1,
                "image": image,
                "width": pix.width,
                "height": pix.height,
                "text": page.get_text("text") or "",
            }
        )
    document.close()
    return rendered_pages


def render_single_page(pdf_bytes: bytes, page_index: int, scale: float = 2.5) -> Dict:
    """Render a single page by index. Used for parallel processing."""
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    page = document[page_index]
    matrix = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=matrix, alpha=False)
    buffer = np.frombuffer(pix.samples, dtype=np.uint8)
    image = buffer.reshape(pix.height, pix.width, pix.n).copy()
    result = {
        "page_index": page_index,
        "page_number": page_index + 1,
        "image": image,
        "width": pix.width,
        "height": pix.height,
        "text": page.get_text("text") or "",
    }
    document.close()
    return result


def get_page_count(pdf_bytes: bytes) -> int:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    count = len(document)
    document.close()
    return count
