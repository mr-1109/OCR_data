from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

from rapidfuzz import fuzz

from .utils import clean_hindi_text, normalize_digits, normalize_whitespace, safe_int


LABEL_CANONICALS = {
    "निर्वाचक का नाम": [
        "निर्वाचक का नाम", "निर्वाचकका नाम", "निर्वाचक नाम",
        "निर्वाचक का नाम:", "निर्वांचक का नाम", "निर्वाचक्र का नाम",
        "निर्वाचक कानाम", "निव्वोचक का नाम",
    ],
    "पिता का नाम": [
        "पिता का नाम", "पिता का नाम:", "पिता का",
        "पिताका नाम", "प्रिता का नाम", "पिता कानाम",
    ],
    "पति का नाम": [
        "पति का नाम", "पति का नाम:", "पतिका नाम",
        "पति का", "प्रति का नाम", "पतिकानाम",
    ],
    "गृह संख्या": [
        "गृह संख्या", "गृहसंख्या", "घर संख्या", "गृह संख्या:",
        "गृड़ संख्या", "गृह संक्या", "गृह सख्या", "मकान नं",
    ],
    "उम्र": ["उम्र", "आयु", "उमर", "उप्र"],
    "लिंग": ["लिंग", "जेंडर", "लिग"],
    "विधानसभा क्षेत्र की संख्या": [
        "विधानसभा क्षेत्र की संख्या",
        "विधान सभा क्षेत्र की संख्या",
        "विधानसभा क्षेत्र की संख्य",
        "विधानसभा क्षेत्र की संख्या व नाम",
        "विधान सभा क्षेत्र की संख्या व नाम",
    ],
    "अनुभाग की संख्या व नाम": [
        "अनुभाग की संख्या व नाम",
        "अनुभाग की संख्या नाम",
        "अनुभाग की संख्या वनाम",
        "अनुभाग की सख्या व नाम",
    ],
    "अनुभाग की संख्या": ["अनुभाग की संख्या", "अनुभाग की सख्या"],
    "अनुभाग का नाम": ["अनुभाग का नाम", "अनुभाग की नाम", "अनुभाग नाम"],
    "भाग संख्या": ["भाग संख्या", "भाग संख्", "भागसंख्या", "भाग सख्या"],
}


def normalize_ocr_text(text: str) -> str:
    text = normalize_digits(clean_hindi_text(text or ""))
    text = text.replace(":", " : ")
    text = re.sub(r"[;]+", ",", text)
    text = re.sub(r"\s*-\s*", "-", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_lines(text: str) -> List[str]:
    prepared = text.replace("\r", "\n")
    lines = [normalize_ocr_text(line) for line in prepared.split("\n")]
    return [line for line in lines if line]


def fuzzy_contains(text: str, candidates: Iterable[str], threshold: int = 80) -> bool:
    text = normalize_ocr_text(text)
    if not text:
        return False
    for candidate in candidates:
        if candidate in text:
            return True
        if fuzz.partial_ratio(text, candidate) >= threshold or fuzz.partial_ratio(candidate, text) >= threshold:
            return True
    return False


def _value_after_label(text: str, labels: List[str]) -> str:
    normalized = normalize_ocr_text(text)
    for label in labels:
        pattern = rf"{re.escape(label)}\s*[:：\-]?\s*(.+)"
        match = re.search(pattern, normalized)
        if match:
            return normalize_whitespace(match.group(1))
    return ""


def _extract_ac_no(text: str) -> str:
    compact = normalize_ocr_text(text)
    for label in LABEL_CANONICALS["विधानसभा क्षेत्र की संख्या"]:
        match = re.search(rf"{re.escape(label)}.*?[:：\-]?\s*([0-9]+)", compact)
        if match:
            return safe_int(match.group(1))
    match = re.search(r"विधान\s*सभा.*?(?:संख्या|नाम)\s*[:：\-]?\s*([0-9]+)", compact)
    if match:
        return safe_int(match.group(1))
    match = re.search(r"विधानसभा.*?[:：\-]\s*([0-9]+)", compact)
    if match:
        return safe_int(match.group(1))
    match = re.search(r"(?:क्षेत्र|सभा).*?[:：\-]\s*([0-9]+)", compact)
    if match:
        return safe_int(match.group(1))
    return ""


def _extract_section_no_and_area(text: str) -> Tuple[str, str]:
    text = normalize_ocr_text(text)
    combined_patterns = [
        r"अनुभाग.*?संख्या.*?नाम\s*[:：\-]?\s*([0-9]+)\s*[-,।]\s*(.+?)(?=भाग\s*संख्या|निर्वाचक|$)",
        r"अनुभाग.*?संख्या\s*[:：\-]?\s*([0-9]+)\s*[-,।]\s*(.+?)(?=भाग\s*संख्या|निर्वाचक|$)",
        r"अनुभाग.*?[:：\-]?\s*([0-9]+)\s*[-,।]\s*(.+?)(?=भाग\s*संख्या|निर्वाचक|$)",
    ]
    for pattern in combined_patterns:
        match = re.search(pattern, text)
        if match:
            return safe_int(match.group(1)), _clean_area_text(match.group(2))

    section_no = ""
    area = ""
    match = re.search(r"अनुभाग.*?संख्या\s*[:：\-]?\s*([0-9]+)", text)
    if match:
        section_no = safe_int(match.group(1))
    match = re.search(r"अनुभाग\s*(?:का|की)\s*नाम\s*[:：\-]?\s*(.+)", text)
    if match:
        area = _clean_area_text(match.group(1))
    if not section_no:
        match = re.search(r"अनुभाग.*?[:：\-]\s*([0-9]+)", text)
        if match:
            section_no = safe_int(match.group(1))
    return section_no, area


def _clean_area_text(area: str) -> str:
    area = normalize_ocr_text(area)
    area = re.split(r"(?:\b[A-Za-z]{2,}\b|[A-Za-z]{2,}[0-9]{3,}|/[0-9]|[0-9]{6,}|निर्वाचक|भाग\s*संख्या)", area, maxsplit=1)[0]
    area = re.split(r"[—…]+", area, maxsplit=1)[0]
    area = re.sub(r"[|_\[\]]+", " ", area)
    area = re.sub(r"\s+", " ", area).strip(" ,-:।")
    return area


def parse_header_fields(text: str) -> Dict[str, str]:
    normalized = normalize_ocr_text(text)
    ac_no = _extract_ac_no(normalized)
    section_no, area = _extract_section_no_and_area(normalized)
    part_no = ""
    match = re.search(r"भाग\s*संख्या(?:\s*[:：\-;|])*\s*([0-9]+)", normalized)
    if match:
        part_no = safe_int(match.group(1))
    return {
        "AC_NO": ac_no,
        "SECTION_NO": section_no,
        "PART_NO": part_no,
        "AREACOLONY": _clean_area_text(area),
    }


def _extract_field_from_lines(lines: List[str], label_variants: List[str]) -> str:
    for line in lines:
        value = _value_after_label(line, label_variants)
        if value:
            return value
    return ""


def _extract_inline_field(
    text: str,
    labels: List[str],
    stop_labels: List[str],
) -> str:
    normalized = normalize_ocr_text(text)
    stop_pattern = "|".join(re.escape(label) for label in stop_labels if label)
    for label in labels:
        if stop_pattern:
            pattern = rf"{re.escape(label)}\s*[:：\-]?\s*(.+?)(?=(?:{stop_pattern})\s*[:：\-]?|$)"
        else:
            pattern = rf"{re.escape(label)}\s*[:：\-]?\s*(.+)$"
        match = re.search(pattern, normalized)
        if match:
            value = normalize_whitespace(match.group(1))
            value = re.sub(r"^[|,\-]+", "", value).strip()
            return value
    return ""


def _extract_age_and_sex(lines: List[str]) -> Tuple[str, str]:
    age = ""
    sex = ""
    full_text = normalize_ocr_text(" ".join(lines))

    age_match = re.search(r"(?:उम्र|आयु|उमर|उप्र)\s*[:：\-]?\s*([0-9]{1,3})", full_text)
    if age_match:
        age = safe_int(age_match.group(1))

    sex_match = re.search(r"(?:लिंग|लिग)\s*[:：\-]?\s*(पुरुष|महिला|अन्य)", full_text)
    if sex_match:
        sex = sex_match.group(1)
    else:
        if "पुरुष" in full_text:
            sex = "पुरुष"
        elif "महिला" in full_text:
            sex = "महिला"

    return age, sex


def extract_voter_id_from_text(text: str) -> str:
    normalized = normalize_ocr_text(text)
    leading_match = re.match(r"^\s*[\[\(|]?\s*([0-9]{1,4})\s*[\]\)|]?", normalized)
    if leading_match:
        return safe_int(leading_match.group(1))
    standalone = re.findall(r"(?<![A-Z0-9/])([0-9]{1,4})(?![A-Z0-9/])", normalized)
    if standalone:
        return safe_int(standalone[0])
    match = re.search(r"[\[\(]?\s*([0-9]{1,4})\s*[\]\)]?(?=\s*[A-Z]{2,4}|$)", normalized)
    if match:
        return safe_int(match.group(1))
    return ""


def extract_idcard_no_from_text(text: str) -> str:
    normalized = normalize_digits((text or "").upper())
    normalized = re.sub(r"\s+", "", normalized)
    rj_match = re.search(r"(RJ/[0-9]{1,3}/[0-9]{1,4}/[0-9]{3,7})", normalized)
    if rj_match:
        return rj_match.group(1)
    slash_match = re.search(r"([A-Z]{1,3}/[0-9]{1,4}/[0-9]{1,4}/[0-9]{1,7})", normalized)
    if slash_match:
        return slash_match.group(1)
    match = re.search(r"([A-Z]{3}[0-9]{7})", normalized)
    if match:
        return match.group(1)
    match = re.search(r"([A-Z]{2,3}[0-9]{6,8})", normalized)
    if match:
        return match.group(1)
    match = re.search(r"([A-Z]{2}[0-9]{5,7})", normalized)
    if match:
        return match.group(1)
    return ""


def parse_voter_card_fields(text: str) -> Dict[str, str]:
    normalized = normalize_ocr_text(text)
    lines = normalize_lines(normalized)

    stop_after_name = (
        LABEL_CANONICALS["पिता का नाम"]
        + LABEL_CANONICALS["पति का नाम"]
        + LABEL_CANONICALS["गृह संख्या"]
        + LABEL_CANONICALS["उम्र"]
        + LABEL_CANONICALS["लिंग"]
    )
    stop_after_relation = (
        LABEL_CANONICALS["गृह संख्या"]
        + LABEL_CANONICALS["उम्र"]
        + LABEL_CANONICALS["लिंग"]
    )

    voter_name = (
        _extract_inline_field(normalized, LABEL_CANONICALS["निर्वाचक का नाम"], stop_after_name)
        or _extract_field_from_lines(lines, LABEL_CANONICALS["निर्वाचक का नाम"])
    )
    father_name = (
        _extract_inline_field(normalized, LABEL_CANONICALS["पिता का नाम"], stop_after_relation)
        or _extract_field_from_lines(lines, LABEL_CANONICALS["पिता का नाम"])
    )
    husband_name = (
        _extract_inline_field(normalized, LABEL_CANONICALS["पति का नाम"], stop_after_relation)
        or _extract_field_from_lines(lines, LABEL_CANONICALS["पति का नाम"])
    )
    age, sex = _extract_age_and_sex(lines)

    relation = father_name or husband_name
    relation_type = ""
    if father_name:
        relation_type = "father"
    elif husband_name:
        relation_type = "husband"

    voter_name = re.sub(r"(पिता|पति)\s*का\s*नाम.*$", "", voter_name).strip()
    relation = re.sub(r"(गृह|उम्र|लिंग|लिग)\s*.*$", "", relation).strip()
    return {
        "VNAME": voter_name,
        "FNAME": relation,
        "HNO": "0",
        "AGE": age,
        "SEX": sex,
        "RELATION": relation,
        "RELATION_TYPE": relation_type,
    }
