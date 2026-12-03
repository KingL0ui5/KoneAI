"""The check that keeps the AI honest: a value is "verified" only if the text it was quoted from really is on the
page (or in the pasted protocol) and the number can be read in that quote."""

from __future__ import annotations

import re
import unicodedata

_SWAPS = str.maketrans({"μ": "u", "µ": "u", "×": "x", "–": "-", "—": "-", "−": "-", "º": "°", "’": "'", "“": '"', "”": '"'})


def norm(text: str) -> str:
    """Lower-case, one kind of dash/micro sign, no markdown marks, single spaces."""
    text = unicodedata.normalize("NFKC", text or "").translate(_SWAPS).lower()
    text = re.sub(r"[*_`|#>\\]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def quote_on_page(quote: str, page: str) -> bool:
    q = norm(quote)
    return len(q) >= 4 and q in norm(page)


def number_in_quote(value: float, quote: str) -> bool:
    """12.5 is readable in "12.5 µL", "12,5 µl" or "12.50"; 20 in "20 µL" but not in "200 µL"."""
    digits = re.sub(r"[^\d.,]", " ", unicodedata.normalize("NFKC", quote or ""))
    forms = {f"{value:g}", f"{value:g}".replace(".", ","), f"{value:.1f}", f"{value:.2f}", f"{value:.2f}".replace(".", ",")}
    if float(value).is_integer():
        forms.add(str(int(value)))
    if abs(value) >= 1000:  # 38,125.00 or 38,125
        forms |= {f"{value:,.2f}", f"{value:,.0f}"}
    return any(re.search(rf"(?<![\d.,]){re.escape(f)}(?![\d])", digits) for f in forms)


def check(value, quote: str, page: str) -> str:
    """"verified", "quote_not_found", "number_not_in_quote" or "no_quote"."""
    if not quote:
        return "no_quote"
    if not quote_on_page(quote, page):
        return "quote_not_found"
    if isinstance(value, (int, float)) and not isinstance(value, bool) and not number_in_quote(value, quote):
        return "number_not_in_quote"
    return "verified"
