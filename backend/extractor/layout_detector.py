from __future__ import annotations

from typing import List, Tuple

import cv2
import numpy as np

from .image_preprocess import adaptive_threshold, otsu_threshold, to_grayscale
from .utils import sort_boxes_top_left


def _dedupe_boxes(
    boxes: List[Tuple[int, int, int, int]],
    overlap_thresh: float = 0.5,
) -> List[Tuple[int, int, int, int]]:
    if not boxes:
        return []
    sorted_boxes = sorted(boxes, key=lambda b: b[2] * b[3], reverse=True)
    keep: List[Tuple[int, int, int, int]] = []
    for box in sorted_boxes:
        bx, by, bw, bh = box
        is_dup = False
        for kx, ky, kw, kh in keep:
            ix1 = max(bx, kx)
            iy1 = max(by, ky)
            ix2 = min(bx + bw, kx + kw)
            iy2 = min(by + bh, ky + kh)
            if ix1 < ix2 and iy1 < iy2:
                intersection = (ix2 - ix1) * (iy2 - iy1)
                smaller_area = min(bw * bh, kw * kh)
                if intersection / max(smaller_area, 1) > overlap_thresh:
                    is_dup = True
                    break
        if not is_dup:
            keep.append(box)
    return keep


def _find_card_contours(image: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Detect rectangular voter-card outlines using line-based morphology."""
    gray = to_grayscale(image)
    page_h, page_w = gray.shape[:2]

    binary = adaptive_threshold(gray)
    inverted = 255 - binary

    horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, page_w // 40), 1))
    vert_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, page_h // 40)))
    horizontal = cv2.morphologyEx(inverted, cv2.MORPH_OPEN, horiz_kernel, iterations=2)
    vertical = cv2.morphologyEx(inverted, cv2.MORPH_OPEN, vert_kernel, iterations=2)
    grid = cv2.add(horizontal, vertical)

    close_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (13, 13))
    closed = cv2.morphologyEx(grid, cv2.MORPH_CLOSE, close_kernel, iterations=3)

    contours, _ = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    expected_w = page_w / 3.0
    expected_h = (page_h * 0.82) / 7.0
    min_w = int(expected_w * 0.50)
    max_w = int(expected_w * 1.50)
    min_h = int(expected_h * 0.45)
    max_h = int(expected_h * 1.55)
    header_cutoff = int(page_h * 0.04)

    candidates: List[Tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if y < header_cutoff:
            continue
        if w < min_w or w > max_w or h < min_h or h > max_h:
            continue
        aspect = w / float(max(h, 1))
        if not (1.0 <= aspect <= 5.0):
            continue
        candidates.append((x, y, w, h))

    return candidates


def _find_card_contours_otsu(image: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Fallback contour detection using Otsu thresholding."""
    gray = to_grayscale(image)
    page_h, page_w = gray.shape[:2]

    binary = otsu_threshold(gray)
    inverted = 255 - binary

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    morphed = cv2.morphologyEx(inverted, cv2.MORPH_CLOSE, kernel, iterations=2)

    contours, _ = cv2.findContours(morphed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    expected_w = page_w / 3.0
    expected_h = (page_h * 0.82) / 7.0
    min_w = int(expected_w * 0.50)
    max_w = int(expected_w * 1.50)
    min_h = int(expected_h * 0.45)
    max_h = int(expected_h * 1.55)
    header_cutoff = int(page_h * 0.04)

    candidates: List[Tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if y < header_cutoff:
            continue
        if w < min_w or w > max_w or h < min_h or h > max_h:
            continue
        aspect = w / float(max(h, 1))
        if not (1.0 <= aspect <= 5.0):
            continue
        candidates.append((x, y, w, h))

    return candidates


def _find_card_contours_simple(image: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Simple contour detection for pages with thin/light card borders."""
    gray = to_grayscale(image)
    page_h, page_w = gray.shape[:2]

    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 30, 100)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    dilated = cv2.dilate(edges, kernel, iterations=3)

    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    expected_w = page_w / 3.0
    expected_h = (page_h * 0.82) / 7.0
    min_w = int(expected_w * 0.50)
    max_w = int(expected_w * 1.50)
    min_h = int(expected_h * 0.45)
    max_h = int(expected_h * 1.55)
    header_cutoff = int(page_h * 0.04)

    candidates: List[Tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if y < header_cutoff:
            continue
        if w < min_w or w > max_w or h < min_h or h > max_h:
            continue
        aspect = w / float(max(h, 1))
        if not (1.0 <= aspect <= 5.0):
            continue
        candidates.append((x, y, w, h))

    return candidates


def detect_voter_cards_by_contours(image: np.ndarray) -> List[Tuple[int, int, int, int]]:
    candidates = _find_card_contours(image)
    deduped = _dedupe_boxes(candidates, overlap_thresh=0.4)

    if len(deduped) < 3:
        otsu_candidates = _find_card_contours_otsu(image)
        combined = deduped + otsu_candidates
        deduped = _dedupe_boxes(combined, overlap_thresh=0.4)

    if len(deduped) < 1:
        simple_candidates = _find_card_contours_simple(image)
        combined = deduped + simple_candidates
        deduped = _dedupe_boxes(combined, overlap_thresh=0.4)

    page_h = image.shape[0]
    return sort_boxes_top_left(deduped, row_tolerance=max(25, page_h // 40))


def fallback_grid_segmentation(
    image: np.ndarray,
    detected_boxes: List[Tuple[int, int, int, int]] = None,
) -> List[Tuple[int, int, int, int]]:
    """Adaptive grid based on detected card positions, or full 3×7 if none detected."""
    page_h, page_w = image.shape[:2]

    if detected_boxes and len(detected_boxes) >= 1:
        return _refine_with_grid(image, detected_boxes)

    top_margin = int(page_h * 0.050)
    bottom_margin = int(page_h * 0.025)
    left_margin = int(page_w * 0.012)
    usable_w = page_w - 2 * left_margin
    usable_h = page_h - top_margin - bottom_margin
    cols = 3
    rows = 7
    cell_w = usable_w // cols
    cell_h = usable_h // rows
    boxes: List[Tuple[int, int, int, int]] = []
    for row in range(rows):
        for col in range(cols):
            x = left_margin + col * cell_w + 2
            y = top_margin + row * cell_h + 2
            w = cell_w - 4
            h = cell_h - 4
            boxes.append((x, y, w, h))
    return sort_boxes_top_left(boxes, row_tolerance=max(20, cell_h // 3))


def _refine_with_grid(
    image: np.ndarray,
    detected_boxes: List[Tuple[int, int, int, int]],
) -> List[Tuple[int, int, int, int]]:
    """Use detected boxes to infer the grid parameters, then fill in missing cells."""
    page_h, page_w = image.shape[:2]
    widths = [b[2] for b in detected_boxes]
    heights = [b[3] for b in detected_boxes]
    med_w = int(np.median(widths))
    med_h = int(np.median(heights))

    sorted_by_y = sorted(detected_boxes, key=lambda b: b[1])
    row_tolerance = max(int(med_h * 0.4), 30)
    rows: List[List[Tuple[int, int, int, int]]] = []
    for box in sorted_by_y:
        if not rows or abs(rows[-1][0][1] - box[1]) > row_tolerance:
            rows.append([box])
        else:
            rows[-1].append(box)

    col_xs = sorted(set(b[0] for b in detected_boxes))
    if len(col_xs) >= 3:
        col_positions = _cluster_values(col_xs, threshold=med_w // 2)
    elif len(col_xs) >= 2:
        col_positions = _cluster_values(col_xs, threshold=med_w // 2)
    else:
        col_positions = col_xs

    if not col_positions:
        return detected_boxes

    result: List[Tuple[int, int, int, int]] = []
    for row_boxes in rows:
        row_y = int(np.median([b[1] for b in row_boxes]))
        existing_xs = {b[0] for b in row_boxes}
        result.extend(row_boxes)
        for cx in col_positions:
            already_has = any(abs(ex - cx) < med_w * 0.4 for ex in existing_xs)
            if not already_has:
                candidate = (cx, row_y, med_w, med_h)
                if cx + med_w <= page_w and row_y + med_h <= page_h:
                    result.append(candidate)

    deduped = _dedupe_boxes(result, overlap_thresh=0.4)
    return sort_boxes_top_left(deduped, row_tolerance=row_tolerance)


def _cluster_values(values: List[int], threshold: int = 50) -> List[int]:
    if not values:
        return []
    sorted_vals = sorted(values)
    clusters: List[List[int]] = [[sorted_vals[0]]]
    for v in sorted_vals[1:]:
        if v - clusters[-1][-1] < threshold:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [int(np.median(c)) for c in clusters]


def card_internal_structure_score(card_image: np.ndarray) -> float:
    gray = to_grayscale(card_image)
    binary = adaptive_threshold(gray)
    inverted = 255 - binary
    contours, _ = cv2.findContours(inverted, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ch, cw = gray.shape[:2]
    photo_hits = 0
    number_hits = 0
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w * h < 200:
            continue
        if x < cw * 0.15 and y < ch * 0.22 and 0.5 <= (w / max(h, 1)) <= 2.5:
            number_hits += 1
        if x > cw * 0.55 and y > ch * 0.15 and w > cw * 0.18 and h > ch * 0.35:
            photo_hits += 1
    score = 0.0
    if number_hits:
        score += 0.2
    if photo_hits:
        score += 0.2
    return min(score, 0.4)
