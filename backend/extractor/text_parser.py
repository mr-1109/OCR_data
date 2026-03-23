"""
Parse OCR text from voter card images into structured records.

Handles both Surya OCR output (clean, line-based) and Tesseract output
(noisier, requires more aggressive pattern matching).
"""
from __future__ import annotations

import re
from typing import Dict, Tuple

from .utils import EXPECTED_COLUMNS, normalize_whitespace

DEVANAGARI_DIGIT_MAP = str.maketrans("०१२३४५६७८९", "0123456789")


def _norm(text: str) -> str:
    text = (text or "").translate(DEVANAGARI_DIGIT_MAP)
    text = text.replace("\u201c", "").replace("\u201d", "").replace("`", "")
    text = re.sub(r"[|।]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def parse_header_from_text(text: str) -> Dict[str, str]:
    normalized = _norm(text)
    ac_no = ""
    section_no = ""
    part_no = ""
    area = ""

    for pat in [
        r"(?:विधान\s*सभा|विधानसभा).*?(?:संख्या|नाम)\s*[:：\-;]?\s*(\d+)",
        r"क्षेत्र.*?[:：\-;]\s*(\d+)",
    ]:
        m = re.search(pat, normalized)
        if m:
            ac_no = m.group(1)
            break

    # Try combined "अनुभाग की संख्या व नाम : N-AreaName"
    for pat in [
        r"अनुभाग.*?(?:संख्या|नाम)\s*[:：\-;]?\s*(\d+)\s*[-–,।\s]+\s*(.+?)(?=भाग|निर्वाचक|निव|\[|\(|\d{3,}[A-Z]|$)",
        r"अनुभाग.*?[:：\-;]\s*(\d+)\s*[-–,।\s]+\s*(.+?)(?=भाग|निर्वाचक|निव|\[|\(|\d{3,}[A-Z]|$)",
    ]:
        m = re.search(pat, normalized)
        if m:
            section_no = m.group(1)
            raw_area = m.group(2).strip()
            raw_area = re.split(r"(?:भाग|निर्वाचक|निव|\[|\(|[A-Z]{2,}|\d{5,})", raw_area)[0]
            raw_area = re.sub(r"[|_\[\]]+", " ", raw_area)
            area = re.sub(r"\s+", " ", raw_area).strip(" ,-:।;")
            break

    if not section_no:
        m = re.search(r"अनुभाग.*?संख्या\s*[:：\-;]?\s*(\d+)", normalized)
        if m:
            section_no = m.group(1)

    for pat in [
        r"भाग\s*संख्या(?:\s*[:：\-;|])*\s*(\d+)",
        r"भाग\s*संख्य[ाि]?(?:\s*[:：\-;|])*\s*(\d+)",
        r"(?:part)\s*(?:no|number)(?:\s*[:：\-;|])*\s*(\d+)",
    ]:
        m = re.search(pat, normalized, re.IGNORECASE)
        if m:
            part_no = m.group(1)
            break

    # Also try per-line matching for multi-line headers
    if not section_no or not area or not part_no:
        for line in text.split("\n"):
            line_n = _norm(line)
            if not section_no:
                m = re.search(r"अनुभाग.*?(\d+)\s*[-–,।\s]+\s*(.+)", line_n)
                if m:
                    section_no = m.group(1)
                    if not area:
                        raw = m.group(2).strip()
                        raw = re.split(r"(?:\[|\(|[A-Z]{2,}|\d{5,})", raw)[0]
                        area = re.sub(r"\s+", " ", raw).strip(" ,-:।;")
            if not part_no:
                m = re.search(r"भाग\s*संख्या(?:\s*[:：\-;|])*\s*(\d+)", line_n)
                if m:
                    part_no = m.group(1)

    area = _clean_area_name(area)
    return {"AC_NO": ac_no, "SECTION_NO": section_no, "PART_NO": part_no, "AREACOLONY": area}


def _clean_area_name(area: str) -> str:
    """Strip OCR garbage that leaks from card content below the header."""
    if not area:
        return area
    # Replace common OCR misreads of Hindi area names
    area = re.sub(r"^gare\b", "डूंगरी", area)
    area = re.sub(r"^F\s+बाजार", "मुख्य बाजार", area)
    area = re.sub(r"^FRe\s+बाजार", "मुख्य बाजार", area)
    area = re.sub(r"^aengal\b", "बलाइयों", area, flags=re.IGNORECASE)
    area = re.sub(r"^Hsal\b", "कडवों", area, flags=re.IGNORECASE)
    area = re.sub(r"\bsoft\s+er\b", "", area)

    area = re.split(r"\s+(?:ll|lL|le|ee|eee|भस|भसस|हि|lle|lee|lll)\s*", area)[0]
    area = re.split(r"\s+[0-9.]{3,}", area)[0]
    area = re.split(r"\s+[#]", area)[0]
    area = re.split(r"\s+[A-Za-z/\[\]()]{2,}", area)[0]
    area = re.split(r"\s+एिज|\s+एिआ|\s+आस\s", area)[0]
    area = re.sub(r"\s*(?:ll|lL|le|ee|lle|lee|lll|भस|भसस|हि)\s*$", "", area)
    area = re.sub(r"[.]+\s*ओ?\s*$", "", area)
    area = re.sub(r"\s+/\d+.*$", "", area)
    area = re.sub(r"\s*(?:OO|ओ|जी)\s*$", "", area)
    return area.strip(" ,-:।;")


def parse_card_ocr_text(text: str) -> Dict[str, str]:
    """Parse OCR text from a single voter card into structured fields.

    Works with both Surya (clean) and Tesseract (noisy) output.
    """
    norm = _norm(text)

    voter_id = _extract_voter_id_from_text(norm, text)
    idcard_no = _extract_idcard(norm)
    vname = _extract_vname(norm)
    fname, relation_type = _extract_fname(norm)

    if vname:
        # If a relation keyword bled into vname (OCR collapsed lines), split it.
        # Always clean VNAME; only override FNAME/type when not already found.
        split_match = re.search(
            r"(.+?)\s+(पिता|पिदा|पिठा|पिवा|पिव|प्रिता|पति|प्रति|पवि|पत्रि|माता|अन्य)\s*(?:(?:का|कां)\s*(?:नाम|art|ara)\s*)?[:：;\-]\s*(.+)",
            vname
        )
        if split_match:
            vname = _clean_name(split_match.group(1))
            if not fname:
                fname = _clean_name(split_match.group(3))
                kw = split_match.group(2)
                if re.search(r"माता", kw):
                    relation_type = "mother"
                elif re.search(r"पिता|पिदा|पिठा|पिवा|पिव|प्रिता", kw):
                    relation_type = "father"
                elif re.search(r"अन्य", kw):
                    relation_type = "other"
                else:
                    relation_type = "husband"

    age = _extract_age(norm)
    sex = _extract_sex(norm)

    return {
        "VOTER_ID": voter_id,
        "IDCARD_NO": idcard_no,
        "VNAME": vname,
        "FNAME": fname,
        "RELATION": fname,
        "RELATION_TYPE": relation_type,
        "HNO": "0",
        "AGE": age,
        "SEX": sex,
    }


def _extract_voter_id_from_text(norm: str, raw: str = "") -> str:
    """Extract voter serial number from beginning of card text.

    Surya often puts the number on its own line at the start.
    """
    lines = (raw or norm).split("\n")
    for line in lines[:4]:
        line = line.strip()
        clean = line.translate(DEVANAGARI_DIGIT_MAP)
        m = re.match(r"^[\s=\-\[\(।]*(\d{1,4})\s*[\]\)।\-\s]*$", clean)
        if m and 1 <= int(m.group(1)) <= 999:
            return m.group(1)

    first_part = norm.split("निर्वा")[0] if "निर्वा" in norm else norm[:60]
    m = re.match(r"[\s=\-\[\(।कोकेHe]*(\d{1,4})[\s\]\)।\-]", first_part)
    if m and 1 <= int(m.group(1)) <= 999:
        return m.group(1)
    return ""


def _extract_idcard(text: str) -> str:
    upper = re.sub(r"[|।]", "", text.upper())
    for pat in [
        r"(RJ/\d+/\d+/\d+)",
        r"(\d{2}/\d+/\d+/\d+)",
        r"([A-Z]{3}\d{7})",
        r"([A-Z]{2,3}\d{6,8})",
        r"([A-Z]{1,3}[O0I1]{0,2}\d{5,})",
    ]:
        m = re.search(pat, upper)
        if m:
            result = m.group(1)
            result = result.replace("O", "0").replace("I", "1")
            return result
    return ""


_REL_STOP = r"पिता|पिदा|पिठा|पिवा|पिव|प्रिता|पति|प्रति|पवि|पत्रि|माता|अन्य"

_VNAME_PATTERNS = [
    r"निर्वा(?:चक|चिक|चंक|ंचक)\s*(?:का|कां)?\s*(?:नाम|art|ara|nam|माम)\s*[:：;\-]?\s*(.+?)(?=" + _REL_STOP + r"|गृह|[Ww]ea|[Tt]ea|उम्र|आयु|लिंग|फोटो|fan|fna|$)",
    r"निव(?:र)?चिक\s*(?:का|कां)?\s*(?:नाम|art|ara|nam|माम)\s*[:：;\-]?\s*(.+?)(?=" + _REL_STOP + r"|गृह|[Ww]ea|[Tt]ea|उम्र|आयु|लिंग|फोटो|fan|fna|$)",
    r"नि(?:र्वा|वा|वर|र्व|:वा)(?:चक|चिक|चंक)\s*(?:का|कां)?\s*(?:नाम|art|ara|nam|माम)\s*[:：;\-]?\s*(.+?)(?=" + _REL_STOP + r"|गृह|उम्र|आयु|लिंग|फोटो|$)",
    r"(?:Patten|Patra|Pattern|nivar)\s*(?:का|कां)?\s*(?:नाम|art|ara|nam|माम)\s*[:：;\-]?\s*(.+?)(?=" + _REL_STOP + r"|गृह|उम्र|आयु|लिंग|फोटो|$)",
]

_VNAME_FALLBACK_PATTERN = re.compile(
    r"(?:>>|>|का)\s*(?:नाम|art|ara|nam|माम)\s*[:：;\-]?\s*(.+?)(?=पिता|पति|प्रति|गृह|उम्र|लिंग|$)"
)


def _extract_vname(text: str) -> str:
    for pat in _VNAME_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean_name(m.group(1))

    lines = text.split("\n") if "\n" in text else text.split(" ")
    for line in lines:
        line = line.strip()
        # Match "का नाम :" not preceded by पिता/पति/गृह
        m = re.match(
            r".*?(?:का|कां)\s*(?:नाम|art|ara|nam|माम)\s*[:：;\-]?\s*(.+?)(?=पिता|पति|प्रति|गृह|उम्र|लिंग|$)",
            line
        )
        if m and not re.search(r"पिता|पति|प्रति|गृह", line[:line.find("का नाम") if "का नाम" in line else 0]):
            name = _clean_name(m.group(1))
            if name and len(name) > 1:
                return name

    # Fallback: ">> का नाम : Name" (Tesseract sometimes drops "निर्वाचक")
    m = _VNAME_FALLBACK_PATTERN.search(text)
    if m:
        name = _clean_name(m.group(1))
        if name and len(name) > 1:
            return name
    return ""


_MOTHER_PATTERNS = [
    r"(?:माता)\s*(?:का|कां)?\s*(?:नाम|art|ara|man|nam|माम)\s*[:：;\-]?\s*(.+?)(?=गृह|[Ww]ea|[Tt]ea|dem|उम्र|आयु|लिंग|फोटो|फ़ोटो|$)",
]

# पिठा/पिवा/पिव are OCR variants of पिता; consolidated here so they don't
# need a separate fallback block.
_FATHER_PATTERNS = [
    r"(?:पिता|पिदा|पिठा|पिवा|पिव|प्रिता|pita)\s*(?:का|कां)?\s*(?:नाम|art|ara|man|nam|माम)\s*[:：;\-]?\s*(.+?)(?=गृह|[Ww]ea|[Tt]ea|dem|उम्र|आयु|लिंग|फोटो|फ़ोटो|$)",
    r"(?:fan|fna)\s*(?:man|nam|art|माम)?\s*[:：;\-]?\s*(.+?)(?=गृह|[Ww]ea|[Tt]ea|dem|उम्र|आयु|लिंग|फोटो|फ़ोटो|$)",
]

# पवि/पत्रि/पत्ति are OCR variants of पति; consolidated here.
_HUSBAND_PATTERNS = [
    r"(?:पति|प्रति|पवि|पात|पत्रि|pat)\s*(?:का|कां)?\s*(?:नाम|art|ara|man|nam|माम)\s*[:：;\-]?\s*(.+?)(?=गृह|[Ww]ea|[Tt]ea|dem|उम्र|आयु|लिंग|फोटो|फ़ोटो|$)",
    r"(?:चति|पत्ति)\s*(?:का|कां)?\s*(?:नाम|art|ara|man|nam|माम)\s*[:：;\-]?\s*(.+?)(?=गृह|[Ww]ea|[Tt]ea|dem|उम्र|आयु|लिंग|फोटो|फ़ोटो|$)",
]

_OTHER_PATTERNS = [
    # "अन्य का नाम: ..." or just "अन्य; ..." (OCR often drops का नाम entirely)
    r"(?:अन्य)\s*(?:(?:का|कां)\s*(?:नाम|art|ara|man|nam|माम)\s*)?[:：;\-]\s*(.+?)(?=गृह|[Ww]ea|[Tt]ea|dem|उम्र|आयु|लिंग|फोटो|फ़ोटो|$)",
]


def _extract_fname(text: str) -> Tuple[str, str]:
    for pat in _MOTHER_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean_name(m.group(1)), "mother"
    for pat in _FATHER_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean_name(m.group(1)), "father"
    for pat in _HUSBAND_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean_name(m.group(1)), "husband"
    for pat in _OTHER_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean_name(m.group(1)), "other"
    return "", ""


def _extract_age(text: str) -> str:
    # Standard: उम्र : 42
    for pat in [
        r"(?:उम्र|आयु|उप्र|[Ww]a)\s*[:：;\-]?\s*(\d{1,3})",
    ]:
        m = re.search(pat, text)
        if m:
            val = int(m.group(1))
            if 1 <= val <= 150:
                return m.group(1)
    # Tesseract sometimes puts Hindi noise chars before the digit:
    # "उम्र; प्7" or "उम्र: ह42" -- extract any digits after उम्र
    m = re.search(r"(?:उम्र|आयु|उप्र)\s*[:：;\-]?\s*\S*?(\d{1,3})", text)
    if m:
        val = int(m.group(1))
        if 1 <= val <= 150:
            return m.group(1)
    # Last resort: look for "NN लिंग" pattern (age right before लिंग)
    m = re.search(r"(\d{1,3})\s*(?:लिंग|लिग)", text)
    if m:
        val = int(m.group(1))
        if 1 <= val <= 150:
            return m.group(1)
    return ""


def _extract_sex(text: str) -> str:
    m = re.search(r"(?:लिंग|लिग)\s*[:：;\-]?\s*(पुरुष|महिला|अन्य)", text)
    if m:
        return m.group(1)
    if "पुरुष" in text:
        return "पुरुष"
    if "महिला" in text:
        return "महिला"
    return ""


def _clean_name(value: str) -> str:
    value = re.sub(r"(?:फोटो|उपलब्ध|फ़ोटो).*$", "", value)
    value = re.sub(r"[|।]+$", "", value)
    value = re.sub(r"\s*[Ww]ea\s*[:：;\-]?\s*$", "", value)
    value = re.sub(r"\s*[Tt]ea(?:st)?\s*[:：;\-]?\s*$", "", value)
    value = re.sub(r"\s*(?:eae|gee|den|dem|[Gg]ar)\s*[:：;\-]?\s*$", "", value)
    return normalize_whitespace(value)


parse_header_from_full_text = parse_header_from_text
