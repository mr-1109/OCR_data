from __future__ import annotations

from typing import Tuple

import cv2
import numpy as np


def to_grayscale(image: np.ndarray) -> np.ndarray:
    if len(image.shape) == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def denoise(image: np.ndarray, strength: int = 12) -> np.ndarray:
    gray = to_grayscale(image)
    return cv2.fastNlMeansDenoising(gray, None, strength, 7, 21)


def sharpen(image: np.ndarray) -> np.ndarray:
    kernel = np.array([[0, -1, 0], [-1, 5.0, -1], [0, -1, 0]])
    return cv2.filter2D(image, -1, kernel)


def adaptive_threshold(image: np.ndarray, block_size: int = 31, c: int = 11) -> np.ndarray:
    gray = to_grayscale(image)
    return cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block_size, c,
    )


def otsu_threshold(image: np.ndarray) -> np.ndarray:
    gray = to_grayscale(image)
    _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return thresh


def upscale(image: np.ndarray, scale: float = 2.0) -> np.ndarray:
    if scale <= 1.0:
        return image
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


def _compute_skew_angle(binary_image: np.ndarray) -> float:
    coords = np.column_stack(np.where(binary_image < 200))
    if len(coords) < 100:
        return 0.0
    rect = cv2.minAreaRect(coords)
    angle = rect[-1]
    if angle < -45:
        angle = 90 + angle
    return -angle


def deskew(image: np.ndarray) -> np.ndarray:
    gray = to_grayscale(image)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, binary = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    angle = _compute_skew_angle(binary)
    if abs(angle) < 0.3:
        return image
    height, width = gray.shape[:2]
    center = (width // 2, height // 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(image, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def prepare_for_hindi_ocr(image: np.ndarray) -> np.ndarray:
    """Optimized single-pass preprocessing for Hindi text OCR."""
    gray = to_grayscale(image)
    denoised = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    binary = cv2.adaptiveThreshold(
        enhanced, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 25, 8,
    )
    return binary


def prepare_for_id_ocr(image: np.ndarray) -> np.ndarray:
    """High-contrast prep for alphanumeric ID regions."""
    gray = to_grayscale(image)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def prepare_for_number_ocr(image: np.ndarray) -> np.ndarray:
    """Bold contrast for small numeric boxes."""
    gray = to_grayscale(image)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    dilated = cv2.dilate(binary, kernel, iterations=1)
    return dilated


def preprocess_page(image: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    deskewed = deskew(image)
    gray = to_grayscale(deskewed)
    denoised = denoise(gray, strength=10)
    sharpened = sharpen(denoised)
    binary = adaptive_threshold(sharpened)
    return sharpened, binary
