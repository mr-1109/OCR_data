"""
Surya OCR engine wrapper.

Models are loaded once and reused. Supports eager pre-loading at startup.
"""
from __future__ import annotations

import logging
import threading
from typing import Dict, List

import numpy as np
from PIL import Image

LOGGER = logging.getLogger("voter-extractor.surya")

_foundation = None
_rec_predictor = None
_det_predictor = None
_initialized = False
_init_lock = threading.Lock()


def _ensure_models():
    global _foundation, _rec_predictor, _det_predictor, _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        LOGGER.info("Loading Surya OCR models...")
        from surya.foundation import FoundationPredictor
        from surya.recognition import RecognitionPredictor
        from surya.detection import DetectionPredictor

        _det_predictor = DetectionPredictor()
        _foundation = FoundationPredictor()
        _rec_predictor = RecognitionPredictor(_foundation)
        _initialized = True
        LOGGER.info("Surya OCR models loaded.")


def preload_models():
    """Call at server startup to pre-warm models."""
    _ensure_models()


def _np_to_pil(img: np.ndarray) -> Image.Image:
    if img.ndim == 2:
        return Image.fromarray(img, mode="L").convert("RGB")
    if img.shape[2] == 4:
        img = img[:, :, :3]
    return Image.fromarray(img[:, :, ::-1])


def ocr_images_batch(images: List[np.ndarray]) -> List[str]:
    """Run Surya OCR on a batch of numpy images.

    Returns one text string per image with lines joined by newlines.
    """
    if not images:
        return []
    _ensure_models()
    pil_images = [_np_to_pil(img) for img in images]
    results = _rec_predictor(pil_images, det_predictor=_det_predictor)
    texts: List[str] = []
    for res in results:
        lines = [tl.text for tl in res.text_lines]
        texts.append("\n".join(lines))
    return texts


def ocr_single_image(image: np.ndarray) -> str:
    result = ocr_images_batch([image])
    return result[0] if result else ""
