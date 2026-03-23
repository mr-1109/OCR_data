from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np

from .layout_detector import card_internal_structure_score, detect_voter_cards_by_contours
from .parser import LABEL_CANONICALS, fuzzy_contains, normalize_ocr_text
from .utils import crop_with_padding, mean


HEADER_GROUPS = {
    "assembly": LABEL_CANONICALS["विधानसभा क्षेत्र की संख्या"],
    "section": LABEL_CANONICALS["अनुभाग की संख्या"],
    "section_name": LABEL_CANONICALS["अनुभाग की संख्या व नाम"],
    "part": LABEL_CANONICALS["भाग संख्या"],
}
BODY_GROUPS = {
    "voter_name": LABEL_CANONICALS["निर्वाचक का नाम"],
    "father_name": LABEL_CANONICALS["पिता का नाम"],
    "husband_name": LABEL_CANONICALS["पति का नाम"],
    "house_no": LABEL_CANONICALS["गृह संख्या"],
    "age": LABEL_CANONICALS["उम्र"],
    "sex": LABEL_CANONICALS["लिंग"],
}

SUPPLEMENTARY_KEYWORDS = [
    "घटक", "परिवर्धन", "सूची", "विलोपन",
]

NON_VOTER_KEYWORDS = [
    "पुनरीक्षण का वर्ष", "पुनरीक्षण", "अर्हता तिथि", "प्रकाशन की तिथि",
    "मतदान केन्द्र", "मतदान केंद्र", "Nazri Naksha", "Google Map",
    "Polling Station", "Cad View", "Key MAP",
    "मतदाताओं की संख्या", "निर्वाचकों का विवरण", "संशोधनों की संख्या",
    "नामावली का प्रकार", "भाग में आने वाले अनुभागों",
]

VOTER_PAGE_KEYWORDS = [
    "विधानसभा", "विधान सभा", "अनुभाग", "भाग संख्या",
    "निर्वाचक", "पिता का नाम", "पति का नाम", "गृह संख्या",
]


def _is_non_voter_page_native(native_text: str) -> bool:
    """Check non-voter page using free native PDF text (no OCR)."""
    lower = (native_text or "").lower()
    return any(kw.lower() in lower for kw in NON_VOTER_KEYWORDS)


def _classify_from_native_text(native_text: str) -> Dict | None:
    """Fast classification using only native PDF text.

    Returns a classification dict if confident, or None if OCR-based
    classification is needed.
    """
    if not native_text or len(native_text.strip()) < 20:
        return None

    if _is_non_voter_page_native(native_text):
        return {
            "is_target": False,
            "score": 0.0,
            "reasons": ["native_text_non_voter_page"],
            "header_text": "",
            "candidate_boxes": [],
        }

    normalized = normalize_ocr_text(native_text[:1500])
    matched_header = [
        gn for gn, variants in HEADER_GROUPS.items()
        if fuzzy_contains(normalized, variants, threshold=76)
    ]
    voter_kw_hits = sum(1 for kw in VOTER_PAGE_KEYWORDS if kw in native_text)

    if len(matched_header) >= 2 and voter_kw_hits >= 3:
        score = min(len(matched_header) * 0.14 + 0.20, 0.80)
        return {
            "is_target": True,
            "score": round(score, 3),
            "reasons": [f"native_header={','.join(matched_header)}", f"voter_kw={voter_kw_hits}", "fast_native_classify"],
            "header_text": "",
            "candidate_boxes": [],
        }

    if voter_kw_hits == 0 and len(matched_header) == 0:
        return {
            "is_target": False,
            "score": 0.0,
            "reasons": ["native_text_no_voter_signals"],
            "header_text": "",
            "candidate_boxes": [],
        }

    return None


def classify_page_as_target(page_image: np.ndarray, native_text: str = "") -> Dict:
    """Classify whether a page contains voter cards.

    Uses native PDF text first (free, instant). Falls back to OCR-based
    classification only when native text is inconclusive.
    """
    fast_result = _classify_from_native_text(native_text)
    if fast_result is not None:
        return fast_result

    from .ocr_engine import ocr_quick_classify

    height = page_image.shape[0]
    header_height = max(int(height * 0.08), 150)
    header_strip = page_image[:header_height, :]
    header_text = ocr_quick_classify(header_strip, lang="hin+eng")

    top_quarter = page_image[:int(height * 0.30), :]
    top_quarter_text = ocr_quick_classify(top_quarter, lang="hin+eng")

    combined_text = f"{header_text} {top_quarter_text}"
    normalized_combined = normalize_ocr_text(combined_text).lower()
    if any(kw.lower() in normalized_combined for kw in NON_VOTER_KEYWORDS):
        return {
            "is_target": False,
            "score": 0.0,
            "reasons": ["non_voter_page_detected"],
            "header_text": header_text,
            "candidate_boxes": [],
        }

    header_score, header_reasons = score_header_keywords(header_text, native_text)
    layout_score, layout_reasons, boxes = score_card_layout(page_image)

    if header_score >= 0.28 and layout_score >= 0.10:
        visual_score, visual_reasons = score_layout_consistency(boxes, page_image)
        total_score = min(header_score + layout_score + visual_score + 0.10, 1.0)
        return {
            "is_target": True,
            "score": round(total_score, 3),
            "reasons": header_reasons + layout_reasons + visual_reasons + ["fast_path=header+layout"],
            "header_text": header_text,
            "candidate_boxes": boxes,
        }

    if header_score >= 0.28 and layout_score == 0.0:
        return {
            "is_target": True,
            "score": round(header_score + 0.10, 3),
            "reasons": header_reasons + layout_reasons + ["header_only_match=grid_scan_needed"],
            "header_text": header_text,
            "candidate_boxes": [],
        }

    if layout_score == 0.0 and header_score < 0.14:
        return {
            "is_target": False,
            "score": round(header_score, 3),
            "reasons": header_reasons + layout_reasons + ["early_reject=no_cards_weak_header"],
            "header_text": header_text,
            "candidate_boxes": [],
        }

    visual_score, visual_reasons = score_layout_consistency(boxes, page_image)
    sample_score, sample_reasons = score_sample_card_labels(page_image, boxes)

    native_bonus = 0.08 if any(
        fuzzy_contains(native_text, variants, threshold=76)
        for variants in HEADER_GROUPS.values()
    ) else 0.0

    total_score = min(header_score + layout_score + visual_score + sample_score + native_bonus, 1.0)
    reasons = header_reasons + layout_reasons + visual_reasons + sample_reasons
    if native_bonus:
        reasons.append("native_text_hint=1")

    ocr_assisted_match = (
        total_score >= 0.38
        and (header_score >= 0.12 or sample_score >= 0.12)
        and layout_score >= 0.10
    )
    visual_fallback_match = (
        layout_score >= 0.14
        and (visual_score >= 0.06 or sample_score >= 0.08)
        and total_score >= 0.35
    )
    header_strong_match = header_score >= 0.28 and total_score >= 0.32
    is_target = bool(ocr_assisted_match or visual_fallback_match or header_strong_match)
    return {
        "is_target": is_target,
        "score": round(total_score, 3),
        "reasons": reasons,
        "header_text": header_text,
        "candidate_boxes": boxes,
    }


def _has_supplementary_header(text: str) -> bool:
    normalized = normalize_ocr_text(text)
    return any(kw in normalized for kw in SUPPLEMENTARY_KEYWORDS)


def score_header_keywords(header_text: str, native_text: str = "") -> Tuple[float, List[str]]:
    combined = normalize_ocr_text(f"{header_text} {native_text[:800]}")
    matched_groups = [
        group_name
        for group_name, variants in HEADER_GROUPS.items()
        if fuzzy_contains(combined, variants, threshold=76)
    ]
    is_supplementary = _has_supplementary_header(combined)
    score = min(len(matched_groups) * 0.14, 0.42)
    if is_supplementary and score < 0.14:
        score = max(score, 0.14)
    reasons = [f"header_keywords={','.join(matched_groups)}"] if matched_groups else ["header_keywords=none"]
    if is_supplementary:
        reasons.append("supplementary_header=1")
    return score, reasons


def score_card_layout(page_image: np.ndarray) -> Tuple[float, List[str], List[Tuple[int, int, int, int]]]:
    boxes = detect_voter_cards_by_contours(page_image)
    count = len(boxes)
    if count >= 20:
        score = 0.34
    elif count >= 12:
        score = 0.28
    elif count >= 6:
        score = 0.20
    elif count >= 3:
        score = 0.14
    elif count >= 1:
        score = 0.10
    else:
        score = 0.0
    reasons = [f"card_boxes={count}"]
    return score, reasons, boxes


def score_layout_consistency(
    candidate_boxes: List[Tuple[int, int, int, int]],
    page_image: np.ndarray,
) -> Tuple[float, List[str]]:
    if len(candidate_boxes) < 2:
        if len(candidate_boxes) == 1:
            return 0.06, ["layout_consistency=single_card"]
        return 0.0, ["layout_consistency=low"]

    widths = np.array([box[2] for box in candidate_boxes], dtype=np.float32)
    heights = np.array([box[3] for box in candidate_boxes], dtype=np.float32)
    page_area = float(page_image.shape[0] * page_image.shape[1])
    box_area = float(np.sum(widths * heights))

    width_cv = float(np.std(widths) / max(np.mean(widths), 1.0))
    height_cv = float(np.std(heights) / max(np.mean(heights), 1.0))
    area_ratio = box_area / max(page_area, 1.0)

    size_score = 0.0
    if width_cv <= 0.18 and height_cv <= 0.20:
        size_score = 0.12
    elif width_cv <= 0.30 and height_cv <= 0.32:
        size_score = 0.08
    elif width_cv <= 0.40 and height_cv <= 0.42:
        size_score = 0.04

    row_tolerance = max(30, int(np.median(heights) * 0.55))
    sorted_boxes = sorted(candidate_boxes, key=lambda item: (item[1], item[0]))
    rows: List[List[Tuple[int, int, int, int]]] = []
    for box in sorted_boxes:
        if not rows or abs(rows[-1][0][1] - box[1]) > row_tolerance:
            rows.append([box])
        else:
            rows[-1].append(box)

    row_lengths = [len(row) for row in rows]
    row_score = 0.0
    if len(rows) >= 3 and max(row_lengths) >= 2:
        median_row_length = float(np.median(row_lengths))
        if median_row_length >= 3:
            row_score = 0.10
        elif median_row_length >= 2:
            row_score = 0.06
    elif len(rows) >= 1:
        row_score = 0.03

    coverage_score = 0.0
    if 0.01 <= area_ratio <= 0.72:
        coverage_score = 0.04

    score = min(size_score + row_score + coverage_score, 0.28)
    reasons = [
        f"layout_consistency={score:.2f}",
        f"rows={len(rows)}",
        f"box_area_ratio={area_ratio:.2f}",
    ]
    return score, reasons


def score_sample_card_labels(
    page_image: np.ndarray,
    candidate_boxes: List[Tuple[int, int, int, int]],
) -> Tuple[float, List[str]]:
    if not candidate_boxes:
        return 0.0, ["sample_labels=none"]

    from .ocr_engine import ocr_quick_classify

    max_samples = min(2, len(candidate_boxes))
    indices = [0]
    if len(candidate_boxes) > 1:
        indices.append(len(candidate_boxes) // 2)
    sampled = [candidate_boxes[i] for i in indices[:max_samples]]

    matched_groups = set()
    structure_scores = []
    for box in sampled:
        crop = crop_with_padding(page_image, box, padding=8)
        height, width = crop.shape[:2]
        text_region = crop[:, : int(width * 0.68)]
        text = ocr_quick_classify(text_region, lang="hin")
        normalized = normalize_ocr_text(text)
        for group_name, variants in BODY_GROUPS.items():
            if fuzzy_contains(normalized, variants, threshold=76):
                matched_groups.add(group_name)
        structure_scores.append(card_internal_structure_score(crop))

    label_score = min(len(matched_groups) * 0.08, 0.24)
    structure_score = min(mean(structure_scores), 0.24)
    score = min(label_score + structure_score, 0.38)
    reasons = [
        f"sample_labels={len(matched_groups)}",
        f"internal_structure={structure_score:.2f}",
    ]
    return score, reasons
