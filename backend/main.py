import logging
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote
from uuid import uuid4

import cv2
import numpy as np
import pytesseract
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from pytesseract import TesseractNotFoundError
from pdf2image import convert_from_bytes

from extractor.excel_writer import rows_to_excel
from extractor.image_preprocess import prepare_for_hindi_ocr, to_grayscale
from extractor.page_classifier import classify_page_as_target
from extractor.pdf_renderer import get_page_count, render_single_page
from extractor.text_parser import parse_card_ocr_text, parse_header_from_full_text
from extractor.utils import EXPECTED_COLUMNS

logging.basicConfig(level=logging.INFO)
LOGGER = logging.getLogger("voter-extractor")

app = FastAPI(title="Hindi Voter PDF Extractor", version="5.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

JOB_OUTPUT_DIR = Path(__file__).resolve().parent / ".job_output"
JOB_OUTPUT_DIR.mkdir(exist_ok=True)
JOBS: Dict[str, Dict] = {}
JOBS_LOCK = threading.Lock()
ProgressCallback = Optional[Callable[[Dict], None]]

RENDER_SCALE = 3.5
GRID_ROW_STARTS = [97, 374, 651, 930, 1207, 1485, 1762, 2039, 2316, 2593]
GRID_COL_STARTS = [49, 714, 1379]
GRID_CARD_W = 649
GRID_CARD_H = 261
GRID_REF_W = 2083
GRID_REF_H = 2947
GRID_HEADER_H = 97

# HNO geometry (relative to one voter card)
HNO_Y1_REL = 0.43
HNO_Y2_REL = 0.62
HNO_X1_REL = 0.00
HNO_X2_REL = 0.68
HNO_RENDER_DPI = 400
HNO_ENABLE_SMOOTHING = False

DEVANAGARI_DIGIT_MAP = str.maketrans("०१२३४५६७८९", "0123456789")

# Lazy EasyOCR reader — initialised on first use (only for single-digit AGE fallback)
_EASY_OCR_READER = None
_EASY_OCR_LOCK = threading.Lock()

def _get_easy_ocr_reader():
    global _EASY_OCR_READER
    if _EASY_OCR_READER is None:
        with _EASY_OCR_LOCK:
            if _EASY_OCR_READER is None:
                try:
                    import easyocr
                    _EASY_OCR_READER = easyocr.Reader(["hi", "en"], gpu=False, verbose=False)
                except Exception as e:
                    LOGGER.warning("EasyOCR not available: %s", e)
                    _EASY_OCR_READER = False   # sentinel: don't retry
    return _EASY_OCR_READER if _EASY_OCR_READER else None

IDCARD_PATTERNS = [
    re.compile(r"(RJ/\d+/\d+/\d+)"),
    re.compile(r"(\d{2}/\d+/\d+/\d+)"),
    re.compile(r"([A-Z]{3}\d{7})"),
    re.compile(r"([A-Z]{2,3}\d{6,8})"),
    re.compile(r"([A-Z]{1,3}\d{5,})"),
]

TESS_WORKERS = 8
PAGE_PARALLEL = 4
 
# ───────── Grid helpers ─────────
def _compute_card_grid(img_h: int, img_w: int) -> List[Tuple[int, int, int, int]]:
    sx = img_w / GRID_REF_W
    sy = img_h / GRID_REF_H
    boxes: List[Tuple[int, int, int, int]] = []
    for ry in GRID_ROW_STARTS:
        y = int(ry * sy)
        h = int(GRID_CARD_H * sy)
        if y + h > img_h:
            break
        for cx in GRID_COL_STARTS:
            x = int(cx * sx)
            w = int(GRID_CARD_W * sx)
            if x + w <= img_w:
                boxes.append((x, y, w, h))
    return boxes


def _is_blank_card(card_img: np.ndarray) -> bool:
    gray = to_grayscale(card_img)
    h, w = gray.shape
    inner = gray[int(h * 0.15):int(h * 0.85), int(w * 0.05):int(w * 0.55)]
    if inner.size == 0:
        return True
    dark_ratio = np.sum(inner < 140) / inner.size
    return dark_ratio < 0.015


# ───────── Box detection: VOTER_ID + optional SECTION_NO ─────────

def _find_number_boxes(card_img: np.ndarray) -> Tuple[str, str]:
    """Detect numbered boxes at top of card using morphological line detection.

    Returns (voter_id_str, section_no_from_box_str).
    Style 1 (1 box): voter_id only.
    Style 2 (2 boxes): voter_id + section_no.
    """
    h, w = card_img.shape[:2]
    strip = card_img[:int(h * 0.22), :int(w * 0.55)]
    sh, sw = strip.shape[:2]
    gray = to_grayscale(strip)
    _, binary = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY_INV)

    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(sw // 4, 40), 1))
    h_lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel)
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(sh // 3, 10)))
    v_lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, v_kernel)

    boxes_mask = cv2.add(h_lines, v_lines)
    boxes_mask = cv2.dilate(boxes_mask, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(boxes_mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    rects = []
    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        if cw > 50 and ch > 20 and cw < sw * 0.7 and ch < sh * 0.85:
            rects.append((x, y, cw, ch))

    rects.sort(key=lambda r: r[0])
    filtered: List[Tuple[int, int, int, int]] = []
    for r in rects:
        if not filtered:
            filtered.append(r)
        else:
            prev = filtered[-1]
            if r[0] >= prev[0] and r[0] + r[2] <= prev[0] + prev[2] + 5:
                if r[2] * r[3] < prev[2] * prev[3]:
                    filtered[-1] = r
            elif r[0] > prev[0] + prev[2] * 0.5:
                filtered.append(r)

    values: List[str] = []
    for bx, by, bw, bh in filtered:
        inner = strip[by + 3:by + bh - 3, bx + 3:bx + bw - 3]
        if inner.size == 0:
            values.append("")
            continue
        scaled = cv2.resize(inner, None, fx=4.0, fy=4.0, interpolation=cv2.INTER_CUBIC)
        g = to_grayscale(scaled)
        _, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        text = pytesseract.image_to_string(
            b, lang="eng",
            config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789"
        ).strip()
        if not text:
            text = pytesseract.image_to_string(
                b, lang="eng",
                config="--oem 3 --psm 8 -c tessedit_char_whitelist=0123456789"
            ).strip()
        values.append(text)

    voter_id = values[0] if len(values) > 0 else ""
    section_box = values[1] if len(values) > 1 else ""
    return voter_id, section_box


# ───────── Tesseract OCR per card ─────────

def _ocr_card_body(card_img: np.ndarray) -> str:
    h, w = card_img.shape[:2]
    body = card_img[int(h * 0.12):, :int(w * 0.70)]
    if body.size == 0:
        return ""
    prep = prepare_for_hindi_ocr(body)
    try:
        return pytesseract.image_to_string(prep, lang="hin", config="--oem 3 --psm 6")
    except Exception:
        return ""


def _ocr_body_highres(card_img: np.ndarray) -> Dict[str, str]:
    """Re-OCR the card body at multiple higher resolutions for better AGE.

    At 3.5x Tesseract misreads thin digit "1" as "4" or drops it entirely.
    We try 6 progressively higher scales and preprocessing variants:
      1.15x prep, 1.3x prep, 1.3x Otsu, 1.5x prep, 2.0x Otsu, 1.15x sharpened.
    - A single-digit age from one attempt does NOT stop the loop; we keep trying
      until a 2-digit age is found (or all attempts are exhausted).
    - `age_115` is the age read specifically from the 1.15x attempt (used later
      as a tiebreaker alongside the 1.05x tiebreaker to distinguish genuine "4"
      from misread "1").

    Returns dict with keys: 'age', 'age_115'.
    """
    from extractor.text_parser import _extract_age, _norm

    h, w = card_img.shape[:2]
    body = card_img[int(h * 0.12):, :int(w * 0.70)]
    if body.size == 0:
        return {"age": "", "age_115": ""}

    # Build attempts list; first entry is always 1.15x (stored separately)
    attempts = []

    up1 = cv2.resize(body, None, fx=1.15, fy=1.15, interpolation=cv2.INTER_CUBIC)
    attempts.append(prepare_for_hindi_ocr(up1))

    # Attempt 2: 1.3x with prepare_for_hindi_ocr (catches digits missed by Otsu alone)
    up2a = cv2.resize(body, None, fx=1.3, fy=1.3, interpolation=cv2.INTER_CUBIC)
    attempts.append(prepare_for_hindi_ocr(up2a))

    # Attempt 3: 1.3x with Otsu binary
    up2 = cv2.resize(body, None, fx=1.3, fy=1.3, interpolation=cv2.INTER_CUBIC)
    gray2 = to_grayscale(up2)
    _, otsu2 = cv2.threshold(gray2, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    attempts.append(otsu2)

    up3 = cv2.resize(body, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    attempts.append(prepare_for_hindi_ocr(up3))

    up4 = cv2.resize(body, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    gray4 = to_grayscale(up4)
    _, otsu4 = cv2.threshold(gray4, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    attempts.append(otsu4)

    up5 = cv2.resize(body, None, fx=1.15, fy=1.15, interpolation=cv2.INTER_CUBIC)
    gray5 = to_grayscale(up5)
    sharp_k = np.array([[-1, -1, -1], [-1, 9, -1], [-1, -1, -1]])
    sharp5 = cv2.filter2D(gray5, -1, sharp_k)
    _, bin5 = cv2.threshold(sharp5, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    attempts.append(bin5)

    best_age = ""   # Prefer 2-digit over 1-digit
    age_115 = ""    # Age from attempt 0 (1.15x) specifically

    for i, prep in enumerate(attempts):
        try:
            text = pytesseract.image_to_string(prep, lang="hin", config="--oem 3 --psm 6")
        except Exception:
            if i == 0:
                age_115 = ""
            continue
        age = _extract_age(_norm(text))
        if i == 0:
            age_115 = age   # always record the 1.15x result
        if age:
            # Prefer a 2-digit result over any previous single-digit result
            if len(age) > len(best_age):
                best_age = age
        if len(best_age) >= 2:
            break

    return {"age": best_age, "age_115": age_115}


def _ocr_age_tiebreaker(card_img: np.ndarray) -> str:
    """OCR just the age-line region at 1.05x to resolve ambiguous 1→4 misreads.

    At 3.5x: digit "1" reads as "4".
    At 1.15x upscale: "1" sometimes still reads as "4", sometimes disappears.
    At 1.05x upscale: "1" reliably disappears → the ones digit "4" vanishes.
                      Genuine "4" stays at 1.05x.

    This is called ONLY when the merged AGE ends in "4", to check whether
    that "4" was a genuine digit or a misread "1".
    Returns the age string at 1.05x (may be empty or single/double digit).
    """
    from extractor.text_parser import _extract_age, _norm
    h, w = card_img.shape[:2]
    # Use the same body crop as the main OCR so the age line is always included
    age_region = card_img[int(h * 0.12):, :int(w * 0.70)]
    if age_region.size == 0:
        return ""
    up = cv2.resize(age_region, None, fx=1.05, fy=1.05, interpolation=cv2.INTER_CUBIC)
    prep = prepare_for_hindi_ocr(up)
    try:
        text = pytesseract.image_to_string(prep, lang="hin", config="--oem 3 --psm 6")
        return _extract_age(_norm(text))
    except Exception:
        return ""


def _ocr_fields_easyocr(card_img: np.ndarray) -> Dict[str, str]:
    """Run EasyOCR once on the card body and return AGE only.

    Called as a fallback when Tesseract returns single-digit AGE.

    EasyOCR reads Devanagari numerals (e.g. ७१ → 71) which Tesseract cannot see at
    any scale — it genuinely reads faint ink that Tesseract's thresholding misses.
    """
    reader = _get_easy_ocr_reader()
    if reader is None:
        return {"age": ""}
    h, w = card_img.shape[:2]
    body = card_img[int(h * 0.12):, :int(w * 0.70)]
    if body.size == 0:
        return {"age": ""}
    up = cv2.resize(body, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    try:
        lines = reader.readtext(up, detail=0)
    except Exception:
        return {"age": ""}

    age_pat = re.compile(
        r"(?:उम्र|उन्र|आयु|umra?|age)[^\d०-९]*([०-९\d]{1,3})",
        re.IGNORECASE,
    )

    result_age = ""
    for line in lines:
        m = age_pat.search(line)
        if m:
            raw = m.group(1).translate(DEVANAGARI_DIGIT_MAP)
            if raw.isdigit():
                result_age = raw
                break

    return {"age": result_age}


def _preprocess_hno(crop_bgr: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY) if len(crop_bgr.shape) == 3 else crop_bgr
    gray = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    kernel = np.array([[-1, -1, -1], [-1, 9, -1], [-1, -1, -1]])
    sharp = cv2.filter2D(gray, -1, kernel)
    _, binary = cv2.threshold(sharp, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def _detect_hno_cards(page_bgr: np.ndarray) -> List[Tuple[int, int, int, int]]:
    gray = cv2.cvtColor(page_bgr, cv2.COLOR_BGR2GRAY)
    _, thresh = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY_INV)
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (50, 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 50))
    grid = cv2.addWeighted(
        cv2.morphologyEx(thresh, cv2.MORPH_OPEN, h_kernel, iterations=2),
        0.5,
        cv2.morphologyEx(thresh, cv2.MORPH_OPEN, v_kernel, iterations=2),
        0.5,
        0.0,
    )
    _, grid_thresh = cv2.threshold(grid, 50, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(grid_thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes = [cv2.boundingRect(c) for c in contours]
    boxes = [(x, y, w, h) for (x, y, w, h) in boxes if 700 < w < 2500 and 300 < h < 900]
    boxes = sorted(boxes, key=lambda b: b[1])

    rows: List[List[Tuple[int, int, int, int]]] = []
    if boxes:
        row = [boxes[0]]
        last_y = boxes[0][1]
        for box in boxes[1:]:
            if abs(box[1] - last_y) > 120:
                rows.append(sorted(row, key=lambda b: b[0]))
                row = [box]
                last_y = box[1]
            else:
                row.append(box)
        rows.append(sorted(row, key=lambda b: b[0]))

    return [box for row in rows for box in row]


def _crop_hno_line(card_bgr: np.ndarray, reader) -> Tuple[np.ndarray, np.ndarray, Dict[str, float | str]]:
    ch, cw = card_bgr.shape[:2]

    gy1 = int(ch * HNO_Y1_REL)
    gy2 = int(ch * HNO_Y2_REL)
    gx1 = int(cw * HNO_X1_REL)
    gx2 = int(cw * HNO_X2_REL)
    geom_crop = card_bgr[gy1:gy2, gx1:gx2]

    results = []
    if reader is not None:
        try:
            results = reader.readtext(card_bgr, detail=1)
        except Exception:
            results = []

    label_keywords = ["संख्या", "गृह", "मकान", "HNO", "H.N", "संख्"]
    anchor = None
    for bbox, text, conf in results:
        if conf < 0.25:
            continue
        if any(k in text for k in label_keywords):
            xs = [int(p[0]) for p in bbox]
            ys = [int(p[1]) for p in bbox]
            anchor = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            break

    annotated = card_bgr.copy()
    if anchor:
        ax, ay, aw, ah = anchor
        ry1 = max(0, ay - 5)
        ry2 = min(ch, ay + ah + 5)
        rx1 = 0
        rx2 = int(cw * HNO_X2_REL)
        hno_raw = card_bgr[ry1:ry2, rx1:rx2]
        cv2.rectangle(annotated, (ax, ay), (ax + aw, ay + ah), (0, 200, 0), 3)
        cv2.rectangle(annotated, (rx1, ry1), (rx2, ry2), (255, 100, 0), 2)
        info = {
            "method": "EasyOCR anchor",
            "rel_y1": (ry1 / ch) if ch else 0.0,
            "rel_y2": (ry2 / ch) if ch else 0.0,
        }
        return hno_raw, annotated, info

    cv2.rectangle(annotated, (gx1, gy1), (gx2, gy2), (0, 0, 255), 2)
    info = {"method": "Geometry fallback", "rel_y1": HNO_Y1_REL, "rel_y2": HNO_Y2_REL}
    return geom_crop, annotated, info


def _convert_hindi_digits(text: str) -> str:
    hindi_to_eng = {
        "०": "0",
        "१": "1",
        "२": "2",
        "३": "3",
        "४": "4",
        "५": "5",
        "६": "6",
        "७": "7",
        "८": "8",
        "९": "9",
    }
    for h, e in hindi_to_eng.items():
        text = text.replace(h, e)
    return text


def _clean_hno(value: str) -> str:
    for junk in ["फोटो", "फ़ोटो", "उपलब्ध", "Photo", "photo", "उपलबध"]:
        value = value.split(junk)[0]
    value = re.sub(r"[^\u0900-\u097FA-Za-z0-9\-\/]", "", value).strip()
    value = re.sub(r"^[\u0900-\u097F]+(?=\d)", "", value)
    return value.strip()


def _is_hno_label_artifact(value: str) -> bool:
    compact = re.sub(r"\s+", "", value or "")
    if not compact:
        return False
    if compact in {"गृहसंख्या", "गृहसख्या", "मकानसंख्या", "संख्या", "गृह", "मकान"}:
        return True
    return all(ch in "।॥:;.-|" for ch in compact)


def _parse_hno(text: str) -> str:
    text = (text or "").replace("\n", " ").strip()
    text = _convert_hindi_digits(text)
    text = (
        text.replace(";", ":")
        .replace("GEM", "संख्या")
        .replace("Wg", "गृह")
        .replace("ae", "संख्या")
        .replace("*", ":")
        .replace("|", ":")
    )

    for keyword in ["संख्या", "मकान", "No", "HNO", "H.N"]:
        if keyword in text:
            parts = text.split(keyword)
            if len(parts) > 1:
                candidate = parts[-1].strip()
                if ":" in candidate:
                    candidate = candidate.split(":")[-1].strip()
                else:
                    candidate = candidate.lstrip(":.- ").strip()
                final = _clean_hno(candidate)
                if final:
                    return final

    if ":" in text:
        return _clean_hno(text.split(":")[-1])

    for token in text.split():
        cleaned = re.sub(r"[^\u0900-\u097FA-Za-z0-9\-\/]", "", token)
        if re.search(r"\d", cleaned):
            return cleaned

    return _clean_hno(text)


def _ocr_hno_crop(crop_bgr: np.ndarray, reader) -> Tuple[str, np.ndarray]:
    processed = _preprocess_hno(crop_bgr)

    raw_tess = pytesseract.image_to_string(
        processed,
        lang="hin+eng",
        config="--psm 7 --oem 3",
    ).strip()
    val_tess = _parse_hno(raw_tess)
    if _is_hno_label_artifact(val_tess):
        val_tess = ""

    val_easy = ""
    if reader is not None:
        try:
            raw_results = reader.readtext(crop_bgr, detail=0)
        except Exception:
            raw_results = []
        raw_easy = " ".join(raw_results)
        val_easy = _parse_hno(raw_easy)
        if _is_hno_label_artifact(val_easy):
            val_easy = ""

    if val_easy and val_tess:
        if val_easy == val_tess:
            return val_easy, processed
        if re.search(r"\d", val_easy) and not re.search(r"\d", val_tess):
            return val_easy, processed
        if re.search(r"\d", val_tess) and not re.search(r"\d", val_easy):
            return val_tess, processed
        if val_tess in ["7", "77"] and "1" in val_easy:
            return val_easy, processed
        return val_easy, processed

    return (val_easy or val_tess or ""), processed


def _extract_hno_from_card(card_bgr: np.ndarray) -> str:
    reader = _get_easy_ocr_reader()
    hno_raw_crop, _, _ = _crop_hno_line(card_bgr, reader)
    hno_value, _ = _ocr_hno_crop(hno_raw_crop, reader)
    return hno_value


def _extract_hno_idcard_no(card_bgr: np.ndarray) -> str:
    h, w = card_bgr.shape[:2]
    crop = card_bgr[0:int(h * 0.18), int(w * 0.60):w]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    text = pytesseract.image_to_string(
        binary,
        lang="eng",
        config="--psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    ).strip()
    return re.sub(r"[^A-Z0-9]", "", text)


def _extract_page_hno_records(pdf_bytes: bytes, page_index: int) -> List[Dict[str, str]]:
    try:
        pil_pages = convert_from_bytes(
            pdf_bytes,
            dpi=HNO_RENDER_DPI,
            first_page=page_index + 1,
            last_page=page_index + 1,
            thread_count=1,
        )
    except Exception as exc:
        LOGGER.warning("Page %d HNO render failed: %s", page_index + 1, exc)
        return []

    if not pil_pages:
        return []

    page_rgb = np.array(pil_pages[0].convert("RGB"))
    page_bgr = cv2.cvtColor(page_rgb, cv2.COLOR_RGB2BGR)
    boxes = _detect_hno_cards(page_bgr)
    if not boxes:
        return []

    reader = _get_easy_ocr_reader()
    records: List[Dict[str, str]] = []
    for card_index, (bx, by, bw, bh) in enumerate(boxes, start=1):
        card_bgr = page_bgr[by + 4:by + bh - 4, bx + 4:bx + bw - 4]
        if card_bgr.size == 0 or _is_blank_card(card_bgr):
            continue
        hno_raw_crop, _, _ = _crop_hno_line(card_bgr, reader)
        hno_value, _ = _ocr_hno_crop(hno_raw_crop, reader)
        records.append(
            {
                "CARD_INDEX": str(card_index),
                "IDCARD_NO": _extract_hno_idcard_no(card_bgr),
                "HNO": hno_value,
            }
        )
    return records


def _smooth_hno(hno_list: List[str]) -> List[str]:
    def get_num(value: str) -> Optional[int]:
        match = re.search(r"\d+", str(value))
        return int(match.group()) if match else None

    def is_significant_text(value: str) -> bool:
        cleaned = re.sub(r"\s+", "", str(value))
        return len(cleaned) > 2

    clean = list(hno_list)
    nums = [get_num(x) for x in hno_list]
    n = len(nums)

    anchors: List[Tuple[int, int]] = []
    for i, x in enumerate(nums):
        if x is not None and x < 50:
            anchors.append((i, x))
            break

    if not anchors:
        return clean

    curr_max = anchors[0][1]
    for i in range(anchors[0][0] + 1, n):
        if nums[i] is None:
            continue
        diff = nums[i] - curr_max
        if diff >= 0:
            spike = False
            verified = False
            for j in range(i + 1, min(i + 20, n)):
                if nums[j] is not None:
                    if nums[j] < nums[i] - 5:
                        spike = True
                        break
                    if nums[j] >= nums[i] - 5:
                        verified = True
                        break
            if diff > 10 and not verified:
                spike = True
            if not spike:
                anchors.append((i, nums[i]))
                curr_max = nums[i]

    for k in range(len(anchors) - 1):
        i1, v1 = anchors[k]
        i2, v2 = anchors[k + 1]
        for j in range(i1 + 1, i2):
            interpolated = v1 + round(((j - i1) / (i2 - i1)) * (v2 - v1))
            original = nums[j]
            if original is None:
                clean[j] = str(interpolated)

    fi, fv = anchors[0]
    for j in range(0, fi):
        if not is_significant_text(clean[j]) and nums[j] is None:
            clean[j] = str(fv)

    li, lv = anchors[-1]
    for j in range(li + 1, n):
        if not is_significant_text(clean[j]) and nums[j] is None:
            clean[j] = str(lv)

    return clean


def _extract_idcard_from_text(text: str) -> str:
    text = text.translate(DEVANAGARI_DIGIT_MAP).strip()
    upper = text.upper().replace("O", "0").replace("I", "1")
    # Remove spurious '/' inserted by Tesseract within digit sequences
    # (e.g. "UHK20275/71" → "UHK2027571"). Preserve genuine RJ/XX/XXX/NNNNNN slashes.
    if not re.search(r"^RJ/", upper):
        upper = re.sub(r"(?<=[A-Z0-9])/(?=[0-9])", "", upper)
    for pat in IDCARD_PATTERNS:
        m = pat.search(upper)
        if m:
            return m.group(1)
    return ""


def _merge_age(age_35x: str, age_highres: str) -> str:
    """Merge AGE from 3.5x body OCR and ~4.0x high-res OCR.

    At 3.5x render scale Tesseract misreads thin digits: 1→4, 6→8.
    At ~4.0x (1.15x upscale), digit "1" often disappears entirely while
    "6" reads correctly.

    Merge rules:
    - 2-digit(3.5x) + 1-digit(4.0x): ones was "1" → return "{tens}1"
    - 1-digit(3.5x) + 2-digit(4.0x) ending in "4": likely 1→4 misread
      at high-res too → return "{tens}1"
    - Both 2-digit differing in ones: prefer high-res (fixes 6→8)
    - Both same: return as-is
    """
    a, b = age_35x.strip(), age_highres.strip()
    if not a:
        return b
    if not b:
        return a
    if a == b:
        return a

    if not a.isdigit() or not b.isdigit():
        return a

    # 2-digit at 3.5x, 1-digit at high-res: one digit "1" disappeared.
    # Determine WHICH position disappeared by checking which body digit
    # matches the surviving highres digit.
    if len(a) == 2 and len(b) == 1:
        misread_map = {"4": "1", "8": "6"}
        tens_a, ones_a = a[0], a[1]
        tens_corrected = misread_map.get(tens_a, tens_a)
        ones_corrected = misread_map.get(ones_a, ones_a)

        # Ones digit disappeared → ones was "1", tens survived as highres digit
        if tens_a == b or tens_corrected == b:
            return f"{b}1"

        # Tens digit disappeared → tens was "1", ones survived as highres digit
        if ones_a == b or ones_corrected == b:
            return f"1{b}"

    # 1-digit at 3.5x, 2-digit at high-res: body dropped a digit.
    # High-res found both digits -- trust it directly. The "1→4" misread
    # pattern manifests as digit disappearing, not as a single digit at body.
    if len(a) == 1 and len(b) == 2:
        return b

    # Both 2-digit but differ
    if len(a) == 2 and len(b) == 2:
        if a[0] == b[0] and a[1] != b[1]:
            return b
        if a[0] != b[0] and a[1] == b[1]:
            return b

    if 1 <= int(b) <= 150:
        return b
    return a


def _is_strong_idcard(idc: str) -> bool:
    """Check if an IDCARD_NO is a high-confidence match (3-letter prefix + 7 digits,
    or RJ/NN/NNN/NNNNNN format)."""
    if not idc:
        return False
    if re.match(r"^RJ/\d+/\d+/\d+$", idc):
        return True
    if re.match(r"^[A-Z]{3}\d{7}$", idc):
        return True
    return False


def _ocr_card_id_strip(card_img: np.ndarray) -> str:
    h, w = card_img.shape[:2]
    strip = card_img[0:int(h * 0.25), :]
    if strip.size == 0:
        return ""
    scaled = cv2.resize(strip, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    gray = to_grayscale(scaled)

    best = ""
    for prep, psm in [
        (cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1], "7"),
        (prepare_for_hindi_ocr(scaled), "7"),
        (cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1], "13"),
    ]:
        try:
            text = pytesseract.image_to_string(prep, lang="eng+hin", config=f"--oem 3 --psm {psm}")
            idc = _extract_idcard_from_text(text)
            if _is_strong_idcard(idc):
                return idc
            if idc and not best:
                best = idc
        except Exception:
            continue

    # Always try right strip (eng-only whitelist) -- often more reliable
    right_strip = card_img[0:int(h * 0.25), int(w * 0.35):]
    if right_strip.size > 0:
        rs = cv2.resize(right_strip, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        rs_gray = to_grayscale(rs)
        _, rs_bin = cv2.threshold(rs_gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        try:
            text = pytesseract.image_to_string(
                rs_bin, lang="eng",
                config="--oem 3 --psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/"
            )
            idc = _extract_idcard_from_text(text)
            if _is_strong_idcard(idc):
                return idc
            if idc and not best:
                best = idc
        except Exception:
            pass

    return best


def _ocr_single_card(card_img: np.ndarray) -> Dict[str, str]:
    """OCR a single card: body text, IDCARD_NO, VOTER_ID (from box), SECTION_NO (from box)."""
    body_text = _ocr_card_body(card_img)
    idcard = _ocr_card_id_strip(card_img)
    if not idcard:
        idcard = _extract_idcard_from_text(body_text)
    voter_id_box, section_box = _find_number_boxes(card_img)
    highres = _ocr_body_highres(card_img)
    age_tb = _ocr_age_tiebreaker(card_img)
    return {
        "body_text": body_text,
        "idcard": idcard,
        "voter_id_box": voter_id_box,
        "section_box": section_box,
        "age_highres": highres.get("age", ""),
        "age_115": highres.get("age_115", ""),
        "age_tiebreaker": age_tb,
    }


# ───────── Header OCR ─────────

def _extract_part_no_from_text(text: str) -> str:
    normalized = (text or "").translate(DEVANAGARI_DIGIT_MAP)
    for pat in [
        r"भाग\s*संख्या(?:\s*[:：\-;|])*\s*(\d+)",
        r"भाग\s*संख्य[ाि]?(?:\s*[:：\-;|])*\s*(\d+)",
        r"(?:part)\s*(?:no|number)(?:\s*[:：\-;|])*\s*(\d+)",
    ]:
        m = re.search(pat, normalized, re.IGNORECASE)
        if m:
            return m.group(1)
    return ""


def _ocr_part_no_corner(image: np.ndarray) -> str:
    h, w = image.shape[:2]
    candidate_crops = [
        image[:max(int(h * 0.04), 60), int(w * 0.58):int(w * 0.98)],
        image[:max(int(h * 0.05), 70), int(w * 0.58):int(w * 0.98)],
        image[:max(int(h * 0.05), 70), int(w * 0.62):],
    ]

    reader = _get_easy_ocr_reader()
    for corner in candidate_crops:
        if corner.size == 0:
            continue

        if reader is not None:
            try:
                easy_text = " ".join(reader.readtext(corner, detail=0))
            except Exception:
                easy_text = ""
            part_no = _extract_part_no_from_text(easy_text)
            if part_no:
                return part_no

        texts: List[str] = []
        variants = [
            prepare_for_hindi_ocr(corner),
            to_grayscale(corner),
            prepare_for_hindi_ocr(cv2.resize(corner, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)),
        ]
        for variant in variants:
            for psm in ("6", "7", "11", "12"):
                try:
                    texts.append(
                        pytesseract.image_to_string(
                            variant,
                            lang="hin+eng",
                            config=f"--oem 3 --psm {psm}",
                        )
                    )
                except Exception:
                    continue

        for text in texts:
            part_no = _extract_part_no_from_text(text)
            if part_no:
                return part_no
    return ""


def _ocr_header(image: np.ndarray) -> Dict[str, str]:
    img_h = image.shape[0]
    header_frac = GRID_HEADER_H / GRID_REF_H
    header_h = int(img_h * header_frac) + 5

    # OCR the second line (अनुभाग) at higher resolution for better digit accuracy
    line2_start = int(header_h * 0.45)
    line2_img = image[line2_start:header_h, :]
    if line2_img.size > 0 and line2_img.shape[0] > 5:
        big = cv2.resize(line2_img, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        gray = to_grayscale(big)
        _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        try:
            section_text = pytesseract.image_to_string(otsu, lang="hin+eng", config="--oem 3 --psm 7").strip()
        except Exception:
            section_text = ""
    else:
        section_text = ""

    # OCR full header at normal resolution for AC_NO
    header_img = image[:header_h, :]
    prep = prepare_for_hindi_ocr(header_img)
    try:
        full_text = pytesseract.image_to_string(prep, lang="hin+eng", config="--oem 3 --psm 6")
    except Exception:
        full_text = ""

    result = parse_header_from_full_text(full_text)

    # Re-parse section from high-res second line if available
    if section_text:
        section_result = parse_header_from_full_text(section_text)
        if section_result.get("SECTION_NO"):
            result["SECTION_NO"] = section_result["SECTION_NO"]
        if section_result.get("AREACOLONY"):
            result["AREACOLONY"] = section_result["AREACOLONY"]
        if not result.get("PART_NO") and section_result.get("PART_NO"):
            result["PART_NO"] = section_result["PART_NO"]

    if not result.get("PART_NO"):
        corner_part = _ocr_part_no_corner(image)
        if corner_part:
            result["PART_NO"] = corner_part

    return result


# ───────── Card cropping ─────────

def _crop_non_blank_cards(image: np.ndarray) -> List[np.ndarray]:
    img_h, img_w = image.shape[:2]
    grid = _compute_card_grid(img_h, img_w)
    card_images = []
    pad = 4
    for x, y, w, h in grid:
        y1, y2 = max(0, y - pad), min(img_h, y + h + pad)
        x1, x2 = max(0, x - pad), min(img_w, x + w + pad)
        card = image[y1:y2, x1:x2]
        if card.size == 0 or _is_blank_card(card):
            continue
        card_images.append(card)
    return card_images


# ───────── Sequential VOTER_ID inference ─────────

def _infer_sequential_voter_ids(raw_ids: List[Optional[int]]) -> List[int]:
    """Given a list of OCR'd VOTER_IDs (some may be None or wrong),
    infer the correct sequential values.

    VOTER_IDs are sequential across the full document. We find anchors
    (values that are consistent with neighbors) and interpolate the rest.
    """
    n = len(raw_ids)
    if n == 0:
        return []

    # Build candidate anchors: positions where OCR'd value looks consistent
    # with at least one neighbor
    anchors: List[Tuple[int, int]] = []
    for i in range(n):
        if raw_ids[i] is None:
            continue
        v = raw_ids[i]
        # Check if this value is consistent with neighbors
        consistent = False
        for di in [-3, -2, -1, 1, 2, 3]:
            j = i + di
            if 0 <= j < n and raw_ids[j] is not None:
                if raw_ids[j] == v + di:
                    consistent = True
                    break
        if consistent:
            anchors.append((i, v))

    if not anchors:
        # No consistent anchors found -- use the most common step=1 assumption
        # Find any non-None value and extrapolate
        for i in range(n):
            if raw_ids[i] is not None:
                anchors = [(i, raw_ids[i])]
                break
        if not anchors:
            return list(range(1, n + 1))

    # Use the first anchor and extrapolate assuming step=1
    ref_idx, ref_val = anchors[0]
    result = [ref_val + (i - ref_idx) for i in range(n)]

    # Validate with other anchors -- if majority agree, we're good
    agree = sum(1 for ai, av in anchors if result[ai] == av)
    if agree < len(anchors) * 0.5 and len(anchors) > 2:
        # Try median-based approach
        offsets = [av - ai for ai, av in anchors]
        offsets.sort()
        median_offset = offsets[len(offsets) // 2]
        result = [median_offset + i for i in range(n)]

    return result


# ───────── Post-processing validation ─────────

def _fix_idcard_no(idc: str) -> str:
    """Fix common Tesseract misreads of IDCARD_NO.

    Tesseract often misreads 'RJ' as digits (e.g., '14', '84', '80', '33')
    in the RJ/12/094/NNNNNN format, and drops prefix letters from codes
    like UCW, MWJ.
    """
    if not idc:
        return idc
    # Fix numeric prefix that should be 'RJ': NN/N+/NNN/N+
    m = re.match(r"^(\d{2})/(\d+)/(\d{3})/(\d+)$", idc)
    if m:
        return f"RJ/{m.group(2)}/{m.group(3)}/{m.group(4)}"
    # Fix: 'R00224' -> too short, likely incomplete
    if re.match(r"^R\d{4,5}$", idc):
        return ""
    # Fix: 'T76630' -> single letter + 5-6 digits, unclear prefix
    if re.match(r"^[A-Z]\d{5,6}$", idc):
        return ""
    return idc


def _validate_rows(rows: List[Dict[str, str]]) -> None:
    for row in rows:
        if row.get("AGE"):
            try:
                age = int(row["AGE"])
                if age < 1 or age > 150:
                    row["AGE"] = ""
            except ValueError:
                row["AGE"] = ""
        sex = row.get("SEX", "")
        if sex and sex not in ("पुरुष", "महिला", "अन्य"):
            row["SEX"] = ""
        if row.get("IDCARD_NO"):
            idc = row["IDCARD_NO"]
            if not re.match(r"^[A-Z0-9/]+$", idc):
                idc = re.sub(r"[^A-Z0-9/]", "", idc.upper())
                row["IDCARD_NO"] = idc if len(idc) >= 5 else ""
            row["IDCARD_NO"] = _fix_idcard_no(row["IDCARD_NO"])
        if row.get("HNO"):
            row["HNO"] = str(row["HNO"]).translate(DEVANAGARI_DIGIT_MAP).strip()
        if row.get("FNAME") and row.get("RELATION") != row.get("FNAME"):
            row["RELATION"] = row["FNAME"]
        if row.get("FNAME") and not row.get("RELATION_TYPE"):
            row["RELATION_TYPE"] = "father"


# ───────── Process a single page ─────────

def _process_single_page(pdf_bytes: bytes, page_index: int) -> Dict:
    try:
        page = render_single_page(pdf_bytes, page_index, RENDER_SCALE)
    except Exception as exc:
        LOGGER.warning("Page %d render failed: %s", page_index + 1, exc)
        return {
            "debug": {"page_number": page_index + 1, "matched": False, "score": 0,
                       "reasons": ["render_failed"], "rows_extracted": 0},
            "rows": [], "matched": False,
        }

    image = page["image"]
    classification = classify_page_as_target(image, native_text=page.get("text", ""))
    debug = {
        "page_number": page["page_number"], "matched": classification["is_target"],
        "score": classification["score"], "reasons": classification["reasons"],
        "rows_extracted": 0,
    }

    if not classification["is_target"]:
        return {"debug": debug, "rows": [], "matched": False}

    header_fields = _ocr_header(image)
    card_images = _crop_non_blank_cards(image)

    if not card_images:
        return {"debug": debug, "rows": [], "matched": True}

    page_hno_records = _extract_page_hno_records(pdf_bytes, page_index)
    page_hno_values = [record["HNO"] for record in page_hno_records]
    page_hno_by_id: Dict[str, str] = {}
    for record in page_hno_records:
        idcard = record.get("IDCARD_NO", "")
        if idcard and idcard not in page_hno_by_id:
            page_hno_by_id[idcard] = record.get("HNO", "")

    if page_hno_records and len(page_hno_records) != len(card_images):
        LOGGER.warning(
            "Page %d HNO card count mismatch: detected=%d grid=%d",
            page_index + 1,
            len(page_hno_records),
            len(card_images),
        )

    # Parallel OCR: body + ID + box detection for all cards on this page
    card_results: List[Dict[str, str]] = [{}] * len(card_images)
    with ThreadPoolExecutor(max_workers=TESS_WORKERS) as executor:
        futures = {executor.submit(_ocr_single_card, img): i for i, img in enumerate(card_images)}
        for fut in as_completed(futures):
            idx = futures[fut]
            try:
                card_results[idx] = fut.result()
            except Exception:
                card_results[idx] = {"body_text": "", "idcard": "", "voter_id_box": "", "section_box": ""}

    rows: List[Dict[str, str]] = []
    raw_voter_ids: List[Optional[int]] = []

    for idx, (cr, card_img) in enumerate(zip(card_results, card_images)):
        record = parse_card_ocr_text(cr["body_text"])
        if not (record.get("VNAME") or record.get("FNAME") or record.get("AGE")):
            continue
        if cr["idcard"] and not record["IDCARD_NO"]:
            record["IDCARD_NO"] = cr["idcard"]

        hno_value = ""
        idcard_no = record.get("IDCARD_NO", "")
        if idcard_no:
            hno_value = page_hno_by_id.get(idcard_no, "")
        if not hno_value and len(page_hno_values) == len(card_images):
            hno_value = page_hno_values[idx]
        if not hno_value:
            hno_value = _extract_hno_from_card(card_img)
        record["HNO"] = hno_value

        # ── AGE: multi-scale Tesseract merge + tiebreaker ────────────────────
        # Merge AGE from high-res OCR (fixes 1→4, 6→8 misreads at 3.5x)
        age_hr = cr.get("age_highres", "")   # best 2-digit from 1.15-2.0x attempts
        age_115 = cr.get("age_115", "")      # specifically from 1.15x attempt
        age_tb = cr.get("age_tiebreaker", "") # from 1.05x
        age_body = record.get("AGE", "")

        if age_hr and age_body:
            merged_age = _merge_age(age_body, age_hr)
        elif age_hr:
            merged_age = age_hr
        else:
            merged_age = age_body

        # Tiebreaker: if merged age ends in '4', determine if it's genuine or misread '1'.
        # Genuine '4': BOTH 1.05x (age_tb) AND 1.15x (age_115) independently show 'X4'.
        # Misread '1': Only one of them shows 'X4' (inconsistent across scales).
        if merged_age and merged_age[-1] == "4":
            if age_tb == merged_age and age_115 == merged_age:
                pass  # Both agree → genuine '4', keep as-is
            else:
                tens_part = merged_age[:-1] if len(merged_age) > 1 else merged_age
                merged_age = tens_part + "1"

        # EasyOCR fallback for AGE when Tesseract returns a single digit.
        age_needs_easy = bool(merged_age and len(merged_age) == 1)
        if age_needs_easy:
            easy = _ocr_fields_easyocr(card_img)
            easy_age = easy.get("age", "")
            if easy_age and len(easy_age) >= 2:
                merged_age = easy_age

        record["AGE"] = merged_age

        # SECTION_NO from box overrides header if present (Style 2 cards)
        box_section = cr.get("section_box", "")

        final = {col: "" for col in EXPECTED_COLUMNS}
        final.update(header_fields)
        final.update(record)
        if box_section:
            final["SECTION_NO"] = box_section
        final["SOURCE_PAGE"] = page["page_number"]

        # Parse box voter_id
        vid_str = cr.get("voter_id_box", "")
        vid_int = None
        if vid_str:
            try:
                vid_int = int(vid_str)
            except ValueError:
                pass
        raw_voter_ids.append(vid_int)
        rows.append(final)

    # Infer sequential VOTER_IDs from box OCR
    if rows:
        corrected = _infer_sequential_voter_ids(raw_voter_ids)
        for i, vid in enumerate(corrected):
            rows[i]["VOTER_ID"] = str(vid)

    debug["rows_extracted"] = len(rows)
    debug["header_fields"] = header_fields
    return {"debug": debug, "rows": rows, "matched": True}


# ───────── Main pipeline ─────────

def process_pdf(pdf_bytes: bytes, progress_callback: ProgressCallback = None) -> Dict:
    t_start = time.monotonic()

    if progress_callback:
        progress_callback({"stage": "rendering_pages", "total_pages": 0, "processed_pages": 0,
                           "matched_pages": 0, "skipped_pages": 0, "extracted_rows_count": 0,
                           "status_text": "Counting PDF pages...", "eta_seconds": None})

    try:
        total_pages = get_page_count(pdf_bytes)
    except Exception as exc:
        LOGGER.exception("Failed to read PDF")
        raise HTTPException(status_code=400, detail=f"Unable to read PDF: {exc}") from exc

    page_debug: List[Dict] = []
    all_rows: List[Dict[str, str]] = []
    matched = 0
    processed = 0
    extracted_running = 0

    page_indices = list(range(total_pages))

    with ThreadPoolExecutor(max_workers=PAGE_PARALLEL) as executor:
        futures = {
            executor.submit(_process_single_page, pdf_bytes, pi): pi
            for pi in page_indices
        }
        batch_results: Dict[int, Dict] = {}
        for fut in as_completed(futures):
            pi = futures[fut]
            try:
                result = fut.result()
            except Exception as exc:
                LOGGER.warning("Page %d failed: %s", pi + 1, exc)
                result = {
                    "debug": {"page_number": pi + 1, "matched": False, "score": 0,
                               "reasons": ["exception"], "rows_extracted": 0},
                    "rows": [], "matched": False,
                }
            batch_results[pi] = result

            processed += 1
            if result["matched"]:
                matched += 1
            extracted_running += len(result["rows"])

            elapsed = time.monotonic() - t_start
            per_page = elapsed / processed if processed > 0 else 0
            remaining = max(0, total_pages - processed)
            eta = round(per_page * remaining)
            if remaining > 0 and eta <= 0:
                eta = 1

            if progress_callback:
                progress_callback({
                    "stage": "processing_pages",
                    "total_pages": total_pages,
                    "processed_pages": processed,
                    "matched_pages": matched,
                    "skipped_pages": processed - matched,
                    "extracted_rows_count": extracted_running,
                    "status_text": f"Processing page {processed} of {total_pages}...",
                    "eta_seconds": 0 if remaining == 0 else eta,
                })

    for pi in page_indices:
        cr = batch_results[pi]
        page_debug.append(cr["debug"])
        all_rows.extend(cr["rows"])

    # Global sequential inference across all pages
    global_raw_ids: List[Optional[int]] = []
    for row in all_rows:
        vid = row.get("VOTER_ID", "")
        try:
            global_raw_ids.append(int(vid))
        except (ValueError, TypeError):
            global_raw_ids.append(None)

    corrected_global = _infer_sequential_voter_ids(global_raw_ids)
    for i, vid in enumerate(corrected_global):
        all_rows[i]["VOTER_ID"] = str(vid)

    if HNO_ENABLE_SMOOTHING and all_rows:
        smoothed_hno = _smooth_hno([row.get("HNO", "") for row in all_rows])
        for i, value in enumerate(smoothed_hno):
            all_rows[i]["HNO"] = value

    _fix_section_numbers(all_rows)
    _propagate_header_fields(all_rows)
    _validate_rows(all_rows)

    return {
        "total_pages": total_pages,
        "matched_pages": matched,
        "skipped_pages": total_pages - matched,
        "page_debug_info": page_debug,
        "extracted_rows": all_rows,
    }


def _fix_section_numbers(rows: List[Dict[str, str]]) -> None:
    """Fix Tesseract 1→4 misread in SECTION_NO.

    Section numbers are sequential (1, 2, 3, ...) and Tesseract misreads the
    thin digit "1" as "4". This produces patterns like:
      [4, 2, 3, 4, 5, 6, 7, 8, 9, 40, 44, 42, 43, 44, 45, 46, 47, 48, 49]
    which should be:
      [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]

    Uses (section, area) pairs to avoid conflating same-number different-area
    sections. Corrections are applied per unique (sec, area) pair.
    """
    # Collect ordered unique (section_no, area) pairs
    ordered_pairs: List[Tuple[str, str]] = []
    seen: set = set()
    for row in rows:
        sec = row.get("SECTION_NO", "")
        area = row.get("AREACOLONY", "")
        key = (sec, area)
        if sec and key not in seen:
            ordered_pairs.append(key)
            seen.add(key)

    if len(ordered_pairs) < 2:
        return

    # Parse integer values
    int_vals = []
    for sec, _ in ordered_pairs:
        try:
            int_vals.append(int(sec))
        except ValueError:
            int_vals.append(None)

    # Build correction map: (old_sec, area) → corrected_sec
    pair_correction: Dict[Tuple[str, str], str] = {}

    # First: check if the very first section is "4" but should be "1"
    # (i.e., next section is 2 or 3, meaning 4 doesn't fit sequentially)
    if int_vals[0] == 4 and len(int_vals) > 1 and int_vals[1] in (2, 3):
        pair_correction[ordered_pairs[0]] = "1"
        int_vals[0] = 1

    # Detect the 10+ misread zone: after section 9, sections 10-19 get misread
    # The trigger: a value drops to < prev (e.g., 9→40, 9→0, 9→4)
    for i in range(1, len(int_vals)):
        prev = int_vals[i - 1]
        curr = int_vals[i]
        if prev is None or curr is None:
            continue

        # Already in the 10+ zone (prev >= 10)
        if prev >= 10:
            expected = prev + 1
            if curr == expected:
                continue
            exp_ones = expected % 10
            # "1X" misread as "4X", or just "X" (tens digit dropped), or "4" (ones dropped)
            if curr in (40 + exp_ones, exp_ones, 4) and curr != expected:
                pair_correction[ordered_pairs[i]] = str(expected)
                int_vals[i] = expected
                continue
            # "1X" misread as "44" when expected is 14 (both digits → 4)
            if expected % 10 == 4 and curr == 44:
                pair_correction[ordered_pairs[i]] = str(expected)
                int_vals[i] = expected
                continue

        # Transition from single digits to 10+
        # 9→40 or 9→0 means 10
        if prev == 9 and curr in (40, 0, 4):
            pair_correction[ordered_pairs[i]] = "10"
            int_vals[i] = 10
            continue

        # Still in single-digit zone; no correction needed here
        # (real section 4 vs misread section 4 for 1 was handled above)

    # Don't correct pairs with empty area (likely from supplementary list pages
    # where the section_box is the actual section for the added voter)
    pair_correction = {k: v for k, v in pair_correction.items() if k[1]}

    if not pair_correction:
        return

    LOGGER.info("Section corrections: %s",
                {f"{s}-{a[:15]}": v for (s, a), v in pair_correction.items()})

    for row in rows:
        key = (row.get("SECTION_NO", ""), row.get("AREACOLONY", ""))
        if key in pair_correction:
            row["SECTION_NO"] = pair_correction[key]


def _propagate_header_fields(rows: List[Dict[str, str]]) -> None:
    # Build canonical section→area mapping from first occurrence of each section
    canonical: Dict[str, str] = {}
    for row in rows:
        sec = row.get("SECTION_NO", "")
        area = row.get("AREACOLONY", "")
        if sec and area and sec not in canonical:
            canonical[sec] = area

    last_ac = ""
    last_section = ""
    last_part = ""
    last_area = ""
    for row in rows:
        if row.get("AC_NO"):
            last_ac = row["AC_NO"]
        elif last_ac:
            row["AC_NO"] = last_ac

        if row.get("PART_NO"):
            last_part = row["PART_NO"]
        elif last_part:
            row["PART_NO"] = last_part

        sec = row.get("SECTION_NO", "")
        area = row.get("AREACOLONY", "")

        # If section+area doesn't match canonical mapping and previous area
        # matches current area, inherit previous section (handles supplementary
        # list pages that have wrong section headers)
        if sec and area and sec in canonical and canonical[sec] != area:
            if last_section and last_area == area:
                row["SECTION_NO"] = last_section
                sec = last_section

        if sec:
            last_section = sec
        elif last_section:
            row["SECTION_NO"] = last_section

        if area:
            last_area = area
        elif last_area:
            row["AREACOLONY"] = last_area


# ───────── Job management ─────────

def ensure_tesseract_ready() -> None:
    try:
        pytesseract.get_tesseract_version()
        languages = set(pytesseract.get_languages(config=""))
    except TesseractNotFoundError as exc:
        raise HTTPException(status_code=500, detail="Tesseract is not installed or not on PATH.") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unable to validate Tesseract: {exc}") from exc
    if "hin" not in languages:
        raise HTTPException(status_code=500, detail="Tesseract Hindi language data is missing.")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_pdf_filename(filename: str) -> str:
    normalized_name = (filename or "").strip()
    if not normalized_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF uploads are supported.")
    return normalized_name


def _validate_folder_path(folder_path: str) -> Path:
    normalized = (folder_path or "").strip()
    if not normalized:
        raise HTTPException(status_code=400, detail="Folder path is required.")
    try:
        folder = Path(normalized).expanduser().resolve()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid folder path: {exc}") from exc
    if not folder.exists():
        raise HTTPException(status_code=400, detail="Folder path does not exist.")
    if not folder.is_dir():
        raise HTTPException(status_code=400, detail="Folder path must point to a directory.")
    return folder


def _choose_folder_path() -> str:
    if sys.platform == "darwin":
        script = 'POSIX path of (choose folder with prompt "Select a folder containing PDF files")'
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                check=False,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Unable to open folder picker: {exc}") from exc
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            if "User canceled" in stderr or result.returncode == 1:
                raise HTTPException(status_code=400, detail="Folder selection was cancelled.")
            raise HTTPException(status_code=500, detail=stderr or "Folder picker failed.")
        selected = (result.stdout or "").strip()
        if not selected:
            raise HTTPException(status_code=400, detail="No folder was selected.")
        return str(_validate_folder_path(selected))

    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Native folder picker is not available on this system: {exc}",
        ) from exc

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        selected = filedialog.askdirectory(title="Select a folder containing PDF files")
    finally:
        root.destroy()
    if not selected:
        raise HTTPException(status_code=400, detail="Folder selection was cancelled.")
    return str(_validate_folder_path(selected))


def _list_folder_pdfs(folder: Path) -> List[Path]:
    pdf_files = sorted(
        (path for path in folder.iterdir() if path.is_file() and path.suffix.lower() == ".pdf"),
        key=lambda path: path.name.lower(),
    )
    if not pdf_files:
        raise HTTPException(status_code=400, detail="No PDF files found in the selected folder.")
    return pdf_files


def _build_output_filename(upload_filename: str) -> str:
    stem = Path((upload_filename or "").strip()).stem or "extracted_voters"
    safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", stem).strip() or "extracted_voters"
    return f"{safe_stem}.xlsx"


def _build_content_disposition(filename: str) -> str:
    ascii_filename = filename.encode("ascii", "ignore").decode("ascii") or "extracted_voters.xlsx"
    encoded_filename = quote(filename)
    return f"attachment; filename=\"{ascii_filename}\"; filename*=UTF-8''{encoded_filename}"


def _job_progress_percent(job: Dict) -> int:
    if job.get("job_type") == "folder":
        status = job.get("status")
        total_files = int(job.get("total_files", 0) or 0)
        processed_files = int(job.get("processed_files", 0) or 0)
        total_pages = int(job.get("total_pages", 0) or 0)
        processed_pages = int(job.get("processed_pages", 0) or 0)
        if status == "completed":
            return 100
        if total_files <= 0:
            return 0
        current_fraction = (processed_pages / total_pages) if total_pages > 0 else 0.0
        return min(99, int(((processed_files + current_fraction) / total_files) * 100))

    status = job.get("status")
    stage = job.get("stage")
    processed = int(job.get("processed_pages", 0) or 0)
    total = int(job.get("total_pages", 0) or 0)
    if status == "completed":
        return 100
    if stage == "rendering_pages":
        return 5
    if stage == "processing_pages" and total > 0:
        return min(95, 5 + int((processed / total) * 90))
    if stage == "generating_excel":
        return 96
    return 0


def _default_job_status_text(job: Dict) -> str:
    if job.get("job_type") == "folder":
        status = job.get("status")
        total_files = int(job.get("total_files", 0) or 0)
        processed_files = int(job.get("processed_files", 0) or 0)
        current_file = job.get("current_file", "")
        if status == "queued":
            return "Folder queued. Waiting to start processing..."
        if status == "failed":
            return job.get("error") or "Folder processing failed."
        if status == "completed":
            return "Folder processing complete. Excel files were saved to the output folder."
        if current_file and total_files > 0:
            return f"Processing file {processed_files + 1} of {total_files}: {current_file}"
        if total_files > 0:
            return f"Processing folder: {processed_files} of {total_files} files completed."
        return "Processing folder..."

    status = job.get("status")
    stage = job.get("stage")
    processed = int(job.get("processed_pages", 0) or 0)
    total = int(job.get("total_pages", 0) or 0)
    if status == "queued":
        return "Upload complete. Waiting to start processing..."
    if status == "failed":
        return job.get("error") or "Extraction failed."
    if status == "completed":
        return "Extraction complete. Excel is ready to download."
    if stage == "rendering_pages":
        return "Rendering PDF pages..."
    if stage == "processing_pages" and total > 0:
        return f"Processing page {processed} of {total}..."
    if stage == "generating_excel":
        return "Generating Excel file..."
    return "Processing..."


def _new_job(upload_filename: str) -> Dict:
    job_id = uuid4().hex
    now = _utc_now()
    job = {
        "job_id": job_id,
        "status": "queued", "stage": "queued",
        "status_text": "Upload complete. Waiting to start processing...",
        "progress_percent": 0,
        "upload_filename": upload_filename,
        "download_filename": _build_output_filename(upload_filename),
        "download_ready": False,
        "total_pages": 0, "processed_pages": 0,
        "matched_pages": 0, "skipped_pages": 0,
        "extracted_rows_count": 0,
        "eta_seconds": None,
        "summary": None, "error": "",
        "excel_path": "", "created_at": now, "updated_at": now,
    }
    with JOBS_LOCK:
        JOBS[job_id] = job
    return _public_job(job)


def _new_folder_job(folder_path: str) -> Dict:
    folder = _validate_folder_path(folder_path)
    pdf_files = _list_folder_pdfs(folder)
    now = _utc_now()
    job_id = uuid4().hex
    excel_dir = folder.parent / f"{folder.name}_extracted_excel"
    processed_dir = folder.parent / f"{folder.name}_processed_pdf"
    job = {
        "job_id": job_id,
        "job_type": "folder",
        "status": "queued",
        "stage": "queued",
        "status_text": "Folder queued. Waiting to start processing...",
        "progress_percent": 0,
        "upload_filename": "",
        "download_filename": "",
        "download_ready": False,
        "total_pages": 0,
        "processed_pages": 0,
        "matched_pages": 0,
        "skipped_pages": 0,
        "extracted_rows_count": 0,
        "eta_seconds": None,
        "summary": None,
        "error": "",
        "excel_path": "",
        "created_at": now,
        "updated_at": now,
        "input_folder": str(folder),
        "excel_output_dir": str(excel_dir),
        "processed_pdf_dir": str(processed_dir),
        "total_files": len(pdf_files),
        "processed_files": 0,
        "successful_files": 0,
        "failed_files": 0,
        "current_file": "",
        "current_file_index": 0,
        "file_results": [],
    }
    with JOBS_LOCK:
        JOBS[job_id] = job
    return _public_job(job)


def _public_job(job: Dict) -> Dict:
    public = deepcopy(job)
    public.pop("excel_path", None)
    return public


def _get_job_or_404(job_id: str) -> Dict:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return deepcopy(job)


def _update_job(job_id: str, **updates) -> Dict:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise KeyError(f"Job not found: {job_id}")
        job.update(updates)
        if "status_text" not in updates:
            job["status_text"] = _default_job_status_text(job)
        job["progress_percent"] = _job_progress_percent(job)
        job["download_ready"] = job.get("status") == "completed" and bool(job.get("excel_path"))
        job["updated_at"] = _utc_now()
        return _public_job(job)


def _start_job_worker(job_id: str, pdf_bytes: bytes) -> None:
    worker = threading.Thread(target=_run_extraction_job, args=(job_id, pdf_bytes), daemon=True)
    worker.start()


def _start_folder_job_worker(job_id: str, folder_path: str) -> None:
    worker = threading.Thread(target=_run_folder_extraction_job, args=(job_id, folder_path), daemon=True)
    worker.start()


def _unique_destination_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    counter = 1
    while True:
        candidate = path.with_name(f"{stem}_{counter}{suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _run_extraction_job(job_id: str, pdf_bytes: bytes) -> None:
    try:
        _update_job(job_id, status="running", stage="rendering_pages", status_text="Rendering PDF pages...")

        def progress_callback(update: Dict) -> None:
            _update_job(job_id, status="running", **update)

        result = process_pdf(pdf_bytes, progress_callback=progress_callback)
        _update_job(
            job_id, status="running", stage="generating_excel",
            total_pages=result["total_pages"],
            processed_pages=result["total_pages"],
            matched_pages=result["matched_pages"],
            skipped_pages=result["skipped_pages"],
            extracted_rows_count=len(result["extracted_rows"]),
            status_text="Generating Excel file...",
        )

        excel_bytes = rows_to_excel(result["extracted_rows"])
        excel_path = JOB_OUTPUT_DIR / f"{job_id}.xlsx"
        excel_path.write_bytes(excel_bytes)

        _update_job(
            job_id, status="completed", stage="completed",
            total_pages=result["total_pages"],
            processed_pages=result["total_pages"],
            matched_pages=result["matched_pages"],
            skipped_pages=result["skipped_pages"],
            extracted_rows_count=len(result["extracted_rows"]),
            summary=result, excel_path=str(excel_path),
            eta_seconds=0,
            status_text="Extraction complete. Excel is ready to download.",
        )
    except Exception as exc:
        LOGGER.exception("Extraction job %s failed", job_id)
        msg = str(getattr(exc, "detail", None) or exc) or exc.__class__.__name__
        _update_job(job_id, status="failed", stage="failed", error=msg, status_text=msg)


def _run_folder_extraction_job(job_id: str, folder_path: str) -> None:
    folder = _validate_folder_path(folder_path)
    pdf_files = _list_folder_pdfs(folder)
    excel_dir = folder.parent / f"{folder.name}_extracted_excel"
    processed_dir = folder.parent / f"{folder.name}_processed_pdf"
    excel_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    total_files = len(pdf_files)
    successful_files = 0
    failed_files = 0
    total_rows_extracted = 0
    file_results: List[Dict[str, str | int]] = []
    started_at = time.monotonic()

    try:
        _update_job(
            job_id,
            status="running",
            stage="processing_folder",
            input_folder=str(folder),
            excel_output_dir=str(excel_dir),
            processed_pdf_dir=str(processed_dir),
            total_files=total_files,
            processed_files=0,
            successful_files=0,
            failed_files=0,
            current_file="",
            current_file_index=0,
            file_results=[],
            total_pages=0,
            processed_pages=0,
            eta_seconds=None,
            status_text=f"Processing folder with {total_files} PDF files...",
        )

        for index, pdf_path in enumerate(pdf_files, start=1):
            current_name = pdf_path.name

            def update_folder_eta(processed_pages: int, total_pages: int) -> int | None:
                completed_units = (index - 1)
                if total_pages > 0:
                    completed_units += processed_pages / total_pages
                if completed_units <= 0:
                    return None
                elapsed = time.monotonic() - started_at
                remaining_units = max(0.0, total_files - completed_units)
                if remaining_units <= 0:
                    return 0
                eta = round((elapsed / completed_units) * remaining_units)
                return max(1, eta)

            def progress_callback(update: Dict) -> None:
                processed_pages = int(update.get("processed_pages", 0) or 0)
                total_pages = int(update.get("total_pages", 0) or 0)
                update_payload = dict(update)
                update_payload.update(
                    {
                        "stage": "processing_folder",
                        "current_file": current_name,
                        "current_file_index": index,
                        "total_files": total_files,
                        "processed_files": index - 1,
                        "successful_files": successful_files,
                        "failed_files": failed_files,
                        "eta_seconds": update_folder_eta(processed_pages, total_pages),
                        "status_text": f"Processing file {index} of {total_files}: {current_name}",
                    }
                )
                _update_job(job_id, status="running", **update_payload)

            _update_job(
                job_id,
                status="running",
                stage="processing_folder",
                current_file=current_name,
                current_file_index=index,
                total_files=total_files,
                processed_files=index - 1,
                successful_files=successful_files,
                failed_files=failed_files,
                total_pages=0,
                processed_pages=0,
                matched_pages=0,
                skipped_pages=0,
                extracted_rows_count=total_rows_extracted,
                status_text=f"Processing file {index} of {total_files}: {current_name}",
            )

            try:
                pdf_bytes = pdf_path.read_bytes()
                result = process_pdf(pdf_bytes, progress_callback=progress_callback)
                excel_bytes = rows_to_excel(result["extracted_rows"])

                output_filename = _build_output_filename(pdf_path.name)
                excel_output_path = _unique_destination_path(excel_dir / output_filename)
                excel_output_path.write_bytes(excel_bytes)

                moved_pdf_path = _unique_destination_path(processed_dir / pdf_path.name)
                shutil.move(str(pdf_path), str(moved_pdf_path))

                rows_count = len(result["extracted_rows"])
                total_rows_extracted += rows_count
                successful_files += 1
                file_results.append(
                    {
                        "pdf_name": pdf_path.name,
                        "status": "completed",
                        "rows_extracted": rows_count,
                        "excel_path": str(excel_output_path),
                        "processed_pdf_path": str(moved_pdf_path),
                        "error": "",
                    }
                )
            except Exception as exc:
                LOGGER.exception("Folder job %s failed for %s", job_id, pdf_path.name)
                failed_files += 1
                msg = str(getattr(exc, "detail", None) or exc) or exc.__class__.__name__
                file_results.append(
                    {
                        "pdf_name": pdf_path.name,
                        "status": "failed",
                        "rows_extracted": 0,
                        "excel_path": "",
                        "processed_pdf_path": "",
                        "error": msg,
                    }
                )

            elapsed = time.monotonic() - started_at
            completed_files = successful_files + failed_files
            if completed_files <= 0:
                eta_seconds = None
            elif completed_files >= total_files:
                eta_seconds = 0
            else:
                eta_seconds = max(
                    1,
                    round((elapsed / completed_files) * (total_files - completed_files)),
                )

            _update_job(
                job_id,
                status="running",
                stage="processing_folder",
                current_file="",
                current_file_index=index,
                total_files=total_files,
                processed_files=completed_files,
                successful_files=successful_files,
                failed_files=failed_files,
                total_pages=0,
                processed_pages=0,
                matched_pages=0,
                skipped_pages=0,
                extracted_rows_count=total_rows_extracted,
                eta_seconds=eta_seconds,
                file_results=file_results,
                status_text=f"Completed {completed_files} of {total_files} files.",
            )

        summary = {
            "input_folder": str(folder),
            "excel_output_dir": str(excel_dir),
            "processed_pdf_dir": str(processed_dir),
            "total_files": total_files,
            "processed_files": total_files,
            "successful_files": successful_files,
            "failed_files": failed_files,
            "total_rows_extracted": total_rows_extracted,
            "files": file_results,
        }
        _update_job(
            job_id,
            status="completed",
            stage="completed",
            current_file="",
            current_file_index=total_files,
            total_files=total_files,
            processed_files=total_files,
            successful_files=successful_files,
            failed_files=failed_files,
            total_pages=0,
            processed_pages=0,
            matched_pages=0,
            skipped_pages=0,
            extracted_rows_count=total_rows_extracted,
            eta_seconds=0,
            file_results=file_results,
            summary=summary,
            status_text="Folder processing complete. Excel files were saved to the output folder.",
        )
    except Exception as exc:
        LOGGER.exception("Folder extraction job %s failed", job_id)
        msg = str(getattr(exc, "detail", None) or exc) or exc.__class__.__name__
        _update_job(job_id, status="failed", stage="failed", error=msg, status_text=msg)


class FolderJobRequest(BaseModel):
    folder_path: str


# ───────── API endpoints ─────────

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.post("/extract-jobs")
async def create_extract_job(file: UploadFile = File(...)) -> JSONResponse:
    upload_filename = _validate_pdf_filename(file.filename)
    ensure_tesseract_ready()
    pdf_bytes = await file.read()
    job = _new_job(upload_filename)
    _start_job_worker(job["job_id"], pdf_bytes)
    return JSONResponse(job, status_code=202)


@app.post("/extract-folder-jobs")
def create_extract_folder_job(request: FolderJobRequest) -> JSONResponse:
    ensure_tesseract_ready()
    job = _new_folder_job(request.folder_path)
    _start_folder_job_worker(job["job_id"], request.folder_path)
    return JSONResponse(job, status_code=202)


@app.get("/extract-folder-picker")
def pick_extract_folder() -> JSONResponse:
    return JSONResponse({"folder_path": _choose_folder_path()})


@app.get("/extract-jobs/{job_id}")
def get_extract_job(job_id: str) -> JSONResponse:
    return JSONResponse(_public_job(_get_job_or_404(job_id)))


@app.get("/extract-folder-jobs/{job_id}")
def get_extract_folder_job(job_id: str) -> JSONResponse:
    return JSONResponse(_public_job(_get_job_or_404(job_id)))


@app.get("/extract-jobs/{job_id}/download")
def download_extract_job(job_id: str) -> StreamingResponse:
    job = _get_job_or_404(job_id)
    if job.get("status") != "completed" or not job.get("download_ready"):
        raise HTTPException(status_code=409, detail="Excel file is not ready yet.")
    excel_path = Path(job["excel_path"])
    if not excel_path.exists():
        raise HTTPException(status_code=404, detail="Excel file not found.")
    headers = {"Content-Disposition": _build_content_disposition(job["download_filename"])}
    return StreamingResponse(
        iter([excel_path.read_bytes()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


@app.post("/extract-json")
async def extract_json(file: UploadFile = File(...)) -> JSONResponse:
    _validate_pdf_filename(file.filename)
    ensure_tesseract_ready()
    pdf_bytes = await file.read()
    result = process_pdf(pdf_bytes)
    return JSONResponse(result)


@app.post("/extract")
async def extract_excel(file: UploadFile = File(...)) -> StreamingResponse:
    upload_filename = _validate_pdf_filename(file.filename)
    ensure_tesseract_ready()
    pdf_bytes = await file.read()
    result = process_pdf(pdf_bytes)
    excel_bytes = rows_to_excel(result["extracted_rows"])
    output_filename = _build_output_filename(upload_filename)
    headers = {"Content-Disposition": _build_content_disposition(output_filename)}
    return StreamingResponse(
        iter([excel_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )
