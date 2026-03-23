import os
import re
from typing import Iterable, List, Sequence, Tuple

import cv2
import numpy as np


EXPECTED_COLUMNS = [
    "VOTER_ID",
    "IDCARD_NO",
    "VNAME",
    "FNAME",
    "HNO",
    "AGE",
    "SEX",
    "AC_NO",
    "SECTION_NO",
    "PART_NO",
    "AREACOLONY",
    "RELATION",
    "RELATION_TYPE",
]

DEVANAGARI_DIGIT_MAP = str.maketrans("०१२३४५६७८९", "0123456789")


def ensure_directory(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def sort_boxes_top_left(
    boxes: Sequence[Tuple[int, int, int, int]],
    row_tolerance: int = 30,
) -> List[Tuple[int, int, int, int]]:
    if not boxes:
        return []
    prepared = sorted(boxes, key=lambda box: (box[1], box[0]))
    rows: List[List[Tuple[int, int, int, int]]] = []
    for box in prepared:
        if not rows or abs(rows[-1][0][1] - box[1]) > row_tolerance:
            rows.append([box])
        else:
            rows[-1].append(box)
    ordered: List[Tuple[int, int, int, int]] = []
    for row in rows:
        ordered.extend(sorted(row, key=lambda item: item[0]))
    return ordered


def crop_with_padding(
    image: np.ndarray,
    box: Tuple[int, int, int, int],
    padding: int = 0,
) -> np.ndarray:
    x, y, w, h = box
    height, width = image.shape[:2]
    x1 = max(0, x - padding)
    y1 = max(0, y - padding)
    x2 = min(width, x + w + padding)
    y2 = min(height, y + h + padding)
    return image[y1:y2, x1:x2].copy()


def safe_int(value: str) -> str:
    if value is None:
        return ""
    match = re.search(r"\d+", str(value))
    return match.group(0) if match else ""


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def normalize_digits(text: str) -> str:
    return (text or "").translate(DEVANAGARI_DIGIT_MAP)


def clean_hindi_text(text: str) -> str:
    text = (text or "").replace("|", "।")
    text = re.sub(r"[“”\"`]", "", text)
    text = re.sub(r"[^\S\r\n]+", " ", text)
    return text.strip()


def to_binary(image: np.ndarray) -> np.ndarray:
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image
    _, binary = cv2.threshold(
        gray,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    return binary


def expand_box(
    box: Tuple[int, int, int, int],
    image_shape: Tuple[int, int, int],
    x_pad: int,
    y_pad: int,
) -> Tuple[int, int, int, int]:
    x, y, w, h = box
    height, width = image_shape[:2]
    x1 = max(0, x - x_pad)
    y1 = max(0, y - y_pad)
    x2 = min(width, x + w + x_pad)
    y2 = min(height, y + h + y_pad)
    return x1, y1, x2 - x1, y2 - y1


def mean(values: Iterable[float]) -> float:
    values = list(values)
    return float(sum(values) / len(values)) if values else 0.0
