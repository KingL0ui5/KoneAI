"""Labware dimensions from page text: the fallback when a page comes back from Keenable without structured fields."""

from __future__ import annotations

import re

_NUM = r"(\d+(?:[.,]\d+)?)"
_UNIT = r"(mm|cm|m|inch(?:es)?|in|\")(?![a-z])"
_SEP = r"\s*(?:\((mm|cm|in)\))?[\s:=|]*(?:is\s+|of\s+)?"
_X = r"\s*[x×]\s*"
_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, '"': 25.4}
_LAYOUTS = {6: (2, 3), 12: (3, 4), 24: (4, 6), 48: (6, 8), 96: (8, 12), 384: (16, 24), 1536: (32, 48)}
_SLOTS = r"(?:wells?|holes?|positions?|places?|tips?|tubes?)"
_LABELS = {  # key -> (label in running text, single-letter label of a table row)
    "length_mm": (r"length", "L"),
    "width_mm": (r"width", "W"),
    "height_mm": (r"height", "H"),
    "well_diameter_mm": (r"(?:well|hole) diameter|diameter of (?:the )?(?:wells?|holes?)", None),
    "well_depth_mm": (r"(?:well|hole) depth|depth of (?:the )?(?:wells?|holes?)", None),
    "diameter_mm": (r"(?<!well )(?<!hole )diameter|o\.d\.?", "D"),
    "pitch_mm": (r"pitch|spacing|cent(?:er|re)[- ]to[- ]cent(?:er|re)(?: spacing| distance)?", "P"),
}
_OUTER = ("length_mm", "width_mm", "height_mm", "diameter_mm")


def _mm(value: str, unit: str | None) -> float:
    unit = (unit or "mm").lower()
    return round(float(value.replace(",", ".")) * _TO_MM["in" if unit.startswith("in") else unit], 3)


def _find(pattern: str, text: str) -> re.Match | None:
    return re.search(pattern, text, re.IGNORECASE)


def parse_dimensions(text: str) -> dict:
    """Labware dimensions found in page text. Only keys that were found are present."""
    out: dict = {}
    for key, (label, letter) in _LABELS.items():
        found = re.finditer(rf"(?<![a-z])(?:{label}){_SEP}{_NUM}\s*(?:{_UNIT})?", text, re.IGNORECASE)
        if m := next((m for m in found if m.group(1) or m.group(3)), None):  # a number with no unit is not a dimension
            out[key] = _mm(m.group(2), m.group(3) or m.group(1))
        elif letter and (m := _find(rf"\|\s*{letter}\s*\|\s*{_NUM}\s*{_UNIT}", text)):
            out["well_diameter_mm" if letter == "D" and _find(r"\bwells?\b", text) and "well_diameter_mm" not in out else key] = _mm(*m.groups())
    if m := _find(rf"(?:ø|⌀|diameter)\s*{_NUM}\s*(?:{_UNIT})?{_X}{_NUM}\s*{_UNIT}", text):
        out.setdefault("diameter_mm", _mm(m.group(1), m.group(2) or m.group(4)))
        out.setdefault("height_mm", _mm(m.group(3), m.group(4)))
    for key in ("diameter_mm", "height_mm", "length_mm", "width_mm"):
        if key not in out and (m := _find(rf"{_NUM}\s*{_UNIT}\s+{key[:-3]}", text)):
            out[key] = _mm(*m.groups())
    if m := _find(rf"{_NUM}\s*(?:{_UNIT})?{_X}{_NUM}\s*(?:{_UNIT})?{_X}{_NUM}\s*{_UNIT}", text):
        for key, i in (("length_mm", 1), ("width_mm", 3), ("height_mm", 5)):
            out.setdefault(key, _mm(m.group(i), m.group(i + 1) or m.group(6)))

    if m := _find(r"(\d+)\s*rows?\s+of\s+(\d+)", text):
        out["rows"], out["columns"] = int(m.group(1)), int(m.group(2))
    for key, word in (("rows", "rows?"), ("columns", "col(?:umn)?s?")):
        if key not in out and (m := _find(rf"(\d+)\s*{word}\b", text) or _find(rf"\b{word}\s*(?:\([^)]*\))?\s*[:|]\s*(\d+)", text)):
            out[key] = int(m.group(1))
    if not {"rows", "columns"} <= out.keys():
        if m := _find(rf"(\d+){_X}(\d+)[- ]?{_SLOTS}", text):
            out.setdefault("rows", int(m.group(1))), out.setdefault("columns", int(m.group(2)))
        elif (m := _find(rf"(\d+)[- ]?{_SLOTS}", text)) and int(m.group(1)) in _LAYOUTS:
            rows, cols = _LAYOUTS[int(m.group(1))]
            out.setdefault("rows", rows), out.setdefault("columns", cols)

    if m := _find(rf"(?:volume|capacity)[\s:=|]*(?:of\s+)?{_NUM}\s*([µμu]l|ml)\b", text) or _find(rf"{_NUM}\s*([µμu]l|ml)\b", text):
        out["volume_ml"] = round(float(m.group(1).replace(",", ".")) / (1 if m.group(2).lower() == "ml" else 1000), 4)
    return {k: v for k, v in out.items() if v > 0 and not (k in _OUTER and v > 2000)}
