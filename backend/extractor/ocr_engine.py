from __future__ import annotations

import os
import re
from typing import List

import cv2
import numpy as np
import pytesseract

from .image_preprocess import (
    prepare_for_hindi_ocr,
    prepare_for_id_ocr,
    prepare_for_number_ocr,
    to_grayscale,
    upscale,
)

TESSERACT_CMD = os.getenv("TESSERACT_CMD")
if TESSERACT_CMD:
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


def _ocr_single(image: np.ndarray, lang: str, config: str) -> str:
    try:
        text = pytesseract.image_to_string(image, lang=lang, config=config)
        return re.sub(r"\s+", " ", text).strip()
    except Exception:
        return ""


def _ocr_best_of(image: np.ndarray, lang: str, configs: List[str], min_chars: int = 2) -> str:
    best_text = ""
    best_score = -1
    for config in configs:
        text = _ocr_single(image, lang, config)
        score = len(re.sub(r"\s", "", text))
        if score > best_score:
            best_text = text
            best_score = score
        if best_score >= min_chars * 3:
            break
    return best_text


def _ocr_with_fallback(
    image: np.ndarray,
    preprocessed: np.ndarray,
    lang: str,
    configs: List[str],
    scale: float = 1.0,
    min_chars: int = 2,
) -> str:
    target = upscale(preprocessed, scale) if scale > 1.0 else preprocessed
    result = _ocr_best_of(target, lang, configs, min_chars)
    if len(re.sub(r"\s", "", result)) >= min_chars:
        return result
    gray = to_grayscale(image)
    fallback_img = upscale(gray, scale) if scale > 1.0 else gray
    fallback = _ocr_best_of(fallback_img, lang, configs, min_chars)
    return fallback if len(re.sub(r"\s", "", fallback)) > len(re.sub(r"\s", "", result)) else result


def ocr_header_strip(image: np.ndarray) -> str:
    preprocessed = prepare_for_hindi_ocr(image)
    configs = ["--oem 3 --psm 6", "--oem 3 --psm 4"]
    return _ocr_with_fallback(image, preprocessed, "hin+eng", configs, scale=2.0)


def ocr_hindi_block(image: np.ndarray) -> str:
    preprocessed = prepare_for_hindi_ocr(image)
    configs = ["--oem 3 --psm 6", "--oem 3 --psm 4", "--oem 3 --psm 3"]
    return _ocr_with_fallback(image, preprocessed, "hin", configs, scale=2.5)


def ocr_mixed_id(image: np.ndarray) -> str:
    preprocessed = prepare_for_id_ocr(image)
    scaled = upscale(preprocessed, 3.0)
    configs = [
        "--oem 3 --psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/",
        "--oem 3 --psm 8 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/",
        "--oem 3 --psm 13 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/",
    ]
    result = _ocr_best_of(scaled, "eng", configs, min_chars=3)
    if len(re.sub(r"\s", "", result)) < 5:
        gray = to_grayscale(image)
        scaled_gray = upscale(gray, 3.0)
        fallback = _ocr_best_of(scaled_gray, "eng", configs, min_chars=3)
        if len(re.sub(r"\s", "", fallback)) > len(re.sub(r"\s", "", result)):
            result = fallback
    return re.sub(r"[^A-Z0-9/\\-]", "", result.upper())


def ocr_numeric_box(image: np.ndarray) -> str:
    preprocessed = prepare_for_number_ocr(image)
    configs = [
        "--oem 3 --psm 10 -c tessedit_char_whitelist=0123456789",
        "--oem 3 --psm 8 -c tessedit_char_whitelist=0123456789",
        "--oem 3 --psm 13 -c tessedit_char_whitelist=0123456789",
    ]
    result = _ocr_with_fallback(image, preprocessed, "eng", configs, scale=3.0)
    return re.sub(r"\D", "", result)


def ocr_card_top_strip(image: np.ndarray) -> str:
    preprocessed = prepare_for_id_ocr(image)
    configs = ["--oem 3 --psm 7", "--oem 3 --psm 6"]
    return _ocr_with_fallback(image, preprocessed, "eng+hin", configs, scale=2.5)


def ocr_quick_classify(image: np.ndarray, lang: str = "hin+eng") -> str:
    preprocessed = prepare_for_hindi_ocr(image)
    return _ocr_single(preprocessed, lang, "--oem 3 --psm 6")
