"""Small deterministic normalizations for mixed Hindi and English requests."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageFacts:
    text: str
    diet: str | None = None
    budget_rupees: int | None = None
    quantity: int | None = None
    quantity_mode: str | None = None
    max_eta_minutes: int | None = None
    allergens: tuple[str, ...] = ()


_PHRASES = (
    (r"\bke\s+andar\b", "under"),
    (r"\bke\s+neeche\b", "under"),
    (r"\bsau\b", "hundred"),
    (r"\btak\b", "up to"),
    (r"\bse\s+kam\b", "less than"),
    (r"\bkam\s+teekha\b", "less spicy"),
    (r"\bkam\s+mirchi\b", "less spicy"),
    (r"\bshakahari\b|\bshaakahari\b|\bshakahaari\b", "vegetarian"),
    (r"\banda\s+rahit\b", "egg free"),
    (r"\bmoong?fali\b|\bmoongfali\b", "peanut"),
    (r"\bkuch\b", "something"),
    (r"\bchahiye\b|\bchaahiye\b", "want"),
    (r"\bmein\b", "in"),
    (r"\bnahi\b|\bnahin\b|\bnhi\b", "not"),
    (r"\bbina\b", "without"),
    (r"\bmat\b", "do not"),
    (r"\bteekha\b|\btikha\b", "spicy"),
    (r"\bthoda\b|\bthodi\b", "some"),
    (r"\baur\b", "more"),
    (r"\bkar\s+do\b|\bkardo\b", "set it"),
)

_WORD_NUMBERS = {
    "zero": 0, "shunya": 0, "one": 1, "ek": 1, "aik": 1,
    "two": 2, "do": 2, "teen": 3, "three": 3, "four": 4,
    "chaar": 4, "char": 4, "five": 5, "paanch": 5, "panch": 5,
    "six": 6, "chhe": 6, "che": 6, "seven": 7, "saat": 7,
    "eight": 8, "aath": 8, "eight": 8, "nine": 9, "nau": 9,
    "ten": 10, "das": 10, "eleven": 11, "gyarah": 11,
    "twelve": 12, "barah": 12, "thirteen": 13, "terah": 13,
    "fourteen": 14, "chaudah": 14, "fifteen": 15, "pandrah": 15,
    "sixteen": 16, "solah": 16, "seventeen": 17, "satrah": 17,
    "eighteen": 18, "atharah": 18, "nineteen": 19, "unnis": 19,
    "twenty": 20, "bees": 20,
}

_DEVANAGARI_NUMBERS = {
    "शून्य": "zero", "एक": "one", "दो": "two", "तीन": "three",
    "चार": "four", "पाँच": "five", "पांच": "five", "छह": "six",
    "सात": "seven", "आठ": "eight", "नौ": "nine", "दस": "ten",
    "ग्यारह": "eleven", "बारह": "twelve", "तेरह": "thirteen",
    "चौदह": "fourteen", "पंद्रह": "fifteen", "सोलह": "sixteen",
    "सत्रह": "seventeen", "अठारह": "eighteen", "उन्नीस": "nineteen",
    "बीस": "twenty", "सौ": "hundred",
}

_DEVANAGARI_PHRASES = {
    "शाकाहारी": "vegetarian", "तीखा": "spicy", "चाहिए": "want",
    "कुछ": "something", "के अंदर": "under", "के नीचे": "under",
    "तक": "up to", "मूंगफली": "peanut", "मूँगफली": "peanut",
    "नहीं": "not", "कर दो": "set it", "मिनट": "minute", "में": "in",
}

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_ALLERGENS = {
    "peanut": ("peanut", "peanuts", "groundnut", "groundnuts"),
    "tree_nut": ("tree nut", "tree nuts", "cashew", "almond", "walnut"),
    "dairy": ("dairy", "milk", "lactose"),
    "egg": ("egg", "eggs"),
    "soy": ("soy", "soybean", "soya"),
    "gluten": ("gluten", "wheat"),
    "sesame": ("sesame",),
    "fish": ("fish",),
    "shellfish": ("shellfish",),
}


def normalize_user_text(message: str) -> str:
    """Normalize common Hindi/code-switching forms without removing polarity."""
    if not isinstance(message, str):
        raise TypeError("message must be text")
    text = unicodedata.normalize("NFKC", message).translate(_DIGITS).casefold()
    for source, target in _DEVANAGARI_PHRASES.items():
        text = text.replace(source, target)
    for source, target in _DEVANAGARI_NUMBERS.items():
        text = re.sub(re.escape(source), target, text)
    text = "".join(
        " " if unicodedata.category(char)[0] in {"P", "S"} and char != "₹" else char
        for char in text
    )
    for pattern, replacement in _PHRASES:
        text = re.sub(pattern, replacement, text)
    text = re.sub(r"\bvegetarian\b", "veg", text)
    return re.sub(r"\s+", " ", text).strip()


def _number_pattern() -> str:
    words = "|".join(sorted((re.escape(key) for key in _WORD_NUMBERS), key=len, reverse=True))
    return rf"(?:\d{{1,6}}|{words})(?:\s+hundred)?"


def _read_number(value: str) -> int | None:
    parts = value.split()
    if not parts:
        return None
    try:
        first = int(parts[0])
    except ValueError:
        first = _WORD_NUMBERS.get(parts[0])
    if first is None:
        return None
    return first * 100 if len(parts) == 2 and parts[1] == "hundred" else first


def _extract_budget(text: str) -> int | None:
    number = _number_pattern()
    patterns = (
        rf"\b({number})\s+(?:under|up to|within)\b",
        rf"\b(?:under|below|less than|up to|within|budget(?: of)?)\s+({number})\b(?!\s+(?:minutes?|mins?)\b)",
        rf"₹\s*({number})\b",
        rf"\brs\s*\.?\s*({number})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            result = _read_number(match.group(1))
            return result if result is not None and 0 <= result <= 100000 else None
    return None


def _extract_quantity(text: str) -> tuple[int | None, str | None]:
    number = _number_pattern()
    set_forms = (
        rf"\b(?:make|set|change|keep)\s+(?:it\s+|the\s+quantity\s+to\s+)?({number})\b",
        rf"\b({number})\s+set\s+it\b",
        rf"\b({number})\s+set\b",
        rf"\b({number})\s+set\s+it\b",
    )
    add_forms = (
        rf"\badd\s+(?:another\s+)?({number})\s+(?:more\s+)?\b",
        rf"\b({number})\s+more\s+(?:please|item|items|dish|dishes)?\b",
        rf"\badd\s+another\b",
    )
    for pattern in set_forms:
        match = re.search(pattern, text)
        if match:
            value = 1 if match.lastindex is None else _read_number(match.group(1))
            if value is not None and 1 <= value <= 20:
                return value, "set"
    # “one no, two set it” is interpreted from the final explicit quantity command.
    for pattern in add_forms:
        match = re.search(pattern, text)
        if match:
            value = 1 if match.lastindex is None else _read_number(match.group(1))
            if value is not None and 1 <= value <= 20:
                return value, "add"
    return None, None


def _extract_diet(text: str) -> str | None:
    if re.search(r"\b(?:nonveg|non veg|non vegetarian|nonvegetarian|meat eating)\b", text):
        return "nonveg"
    if re.search(r"\beggetarian\b", text):
        return "eggetarian"
    if re.search(r"\bjain\b", text):
        return "jain"
    if re.search(r"\bveg\b", text):
        return "veg"
    return None


def _extract_allergens(text: str) -> tuple[str, ...]:
    exclusions = []
    for canonical, terms in _ALLERGENS.items():
        for term in terms:
            atom = re.escape(term).replace(r"\ ", r"\s+")
            if re.search(rf"\b(?:no|without|not|free\s+of)\s+(?:any\s+)?{atom}\b", text):
                exclusions.append(canonical)
                break
            if re.search(rf"\b{atom}\s+(?:is\s+)?(?:not|nahi|avoid)\b", text):
                exclusions.append(canonical)
                break
            if re.search(rf"\b{atom}\s+(?:allergy|allergic|intolerance)\b", text):
                exclusions.append(canonical)
                break
            if re.search(rf"\ballergic\s+to\s+{atom}\b", text):
                exclusions.append(canonical)
                break
    return tuple(sorted(set(exclusions)))


def normalize_request(message: str) -> LanguageFacts:
    normalized = normalize_user_text(message)
    eta_pattern = rf"\b(?:within|under|in)\s+({_number_pattern()})\s+(?:minutes?|mins?)\b"
    eta_after = rf"\b({_number_pattern()})\s+(?:minutes?|mins?)\s+in\b"
    eta_match = re.search(eta_pattern, normalized) or re.search(eta_after, normalized)
    eta = _read_number(eta_match.group(1)) if eta_match else None
    if eta is not None and not 1 <= eta <= 1000:
        eta = None
    quantity, mode = _extract_quantity(normalized)
    return LanguageFacts(
        text=normalized,
        diet=_extract_diet(normalized),
        budget_rupees=_extract_budget(normalized),
        quantity=quantity,
        quantity_mode=mode,
        max_eta_minutes=eta,
        allergens=_extract_allergens(normalized),
    )
