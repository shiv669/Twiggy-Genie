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
    spice_preference: str | None = None


_PHRASES = (
    (r"\bki\s+jagah\b", "instead of"),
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
    "\u0936\u0942\u0928\u094d\u092f": "zero", "\u090f\u0915": "one", "\u0926\u094b": "two", "\u0924\u0940\u0928": "three",
    "\u091a\u093e\u0930": "four", "\u092a\u093e\u0901\u091a": "five", "\u092a\u093e\u0902\u091a": "five", "\u091b\u0939": "six",
    "\u0938\u093e\u0924": "seven", "\u0906\u0920": "eight", "\u0928\u094c": "nine", "\u0926\u0938": "ten",
    "\u0917\u094d\u092f\u093e\u0930\u0939": "eleven", "\u092c\u093e\u0930\u0939": "twelve", "\u0924\u0947\u0930\u0939": "thirteen",
    "\u091a\u094c\u0926\u0939": "fourteen", "\u092a\u0902\u0926\u094d\u0930\u0939": "fifteen", "\u0938\u094b\u0932\u0939": "sixteen",
    "\u0938\u0924\u094d\u0930\u0939": "seventeen", "\u0905\u0920\u093e\u0930\u0939": "eighteen", "\u0909\u0928\u094d\u0928\u0940\u0938": "nineteen",
    "\u092c\u0940\u0938": "twenty", "\u0938\u094c": "hundred",
}

_DEVANAGARI_PHRASES = {
    "\u0936\u093e\u0915\u093e\u0939\u093e\u0930\u0940": "vegetarian", "\u0924\u0940\u0916\u093e": "spicy", "\u091a\u093e\u0939\u093f\u090f": "want",
    "\u0915\u0941\u091b": "something", "\u0915\u0947 \u0905\u0902\u0926\u0930": "under", "\u0915\u0947 \u0928\u0940\u091a\u0947": "under",
    "\u0924\u0915": "up to", "\u092e\u0942\u0902\u0917\u092b\u0932\u0940": "peanut", "\u092e\u0942\u0901\u0917\u092b\u0932\u0940": "peanut",
    "\u0928\u0939\u0940\u0902": "not", "\u0915\u0930 \u0926\u094b": "set it", "\u0915\u0940 \u091c\u0917\u0939": "instead of", "\u092e\u093f\u0928\u091f": "minute", "\u092e\u0947\u0902": "in",
    "\u091c\u0948\u0928": "jain", "\u0930\u0941\u092a\u092f\u0947": "rupees",
}

_DIGITS = str.maketrans("\u0966\u0967\u0968\u0969\u096a\u096b\u096c\u096d\u096e\u096f", "0123456789")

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
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    for source, target in _DEVANAGARI_PHRASES.items():
        text = text.replace(source, target)
    for source, target in _DEVANAGARI_NUMBERS.items():
        text = re.sub(re.escape(source), target, text)
    text = "".join(
        " " if unicodedata.category(char)[0] in {"P", "S"} and char != "\u20b9" else char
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
        rf"\b(?:my\s+)?(?:spending\s+)?(?:limit|cap|budget)\s+to\s+({number})\b",
        rf"\b({number})(?:\s+rupees?)?\s+(?:under|up to|within)\b",
        rf"\b(?:under|below|less than|up to|within|budget(?: of)?)\s+({number})\b(?!\s+(?:minutes?|mins?)\b)",
        rf"\u20b9\s*({number})\b",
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
        rf"\b(?:exactly|a\s+total\s+of)\s+({number})\s+(?:servings?|portions?|orders?)\b",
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
    placed = re.search(rf"\b(?:order|get|buy|purchase|add)\s+({number})\b(?!\s+more\b)", text)
    if placed:
        value = _read_number(placed.group(1))
        if value is not None and 1 <= value <= 20:
            return value, None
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
    exclusions = set()
    mentions = []
    for canonical, terms in _ALLERGENS.items():
        for term in terms:
            atom = re.escape(term).replace(r"\ ", r"\s+")
            mentions.extend((match.start(), match.end(), canonical, term)
                            for match in re.finditer(rf"\b{atom}\b", text))
    mentions.extend((match.start(), match.end(), "tree_nut", "nuts")
                    for match in re.finditer(r"\b(?:nut|nuts)\b", text)
                    if not re.search(r"\btree\s+$", text[:match.start()]))
    mentions.sort()
    prior_negated = False
    prior_end = None
    for start, end, canonical, term in mentions:
        atom = re.escape(term).replace(r"\ ", r"\s+")
        negative = bool(re.search(
            r"\b(?:no|without|not|free\s+of)\s+(?:any\s+)?$",
            text[:start]))
        reverse = bool(re.search(
            rf"\b{atom}\s+(?:is\s+)?(?:not|nahi|avoid)\b|"
            rf"\b{atom}\s+(?:allergy|allergic|intolerance)\b|"
            rf"\ballergic\s+to\s+{atom}\b",
            text[max(0, start - 40):end + 40]))
        connected = (prior_negated and prior_end is not None and
                     re.fullmatch(r"\s*(?:(?:and|or)\s*)+", text[prior_end:start]))
        if negative or reverse or connected:
            if term in {"nut", "nuts"}:
                exclusions.update(("peanut", "tree_nut"))
            else:
                exclusions.add(canonical)
        prior_negated = negative or connected
        prior_end = end
    return tuple(sorted(exclusions))


def _extract_absolute_spice(text: str) -> str | None:
    if re.search(r"\b(?:less spicy|kam mirchi|kam teekha)\b", text):
        return None
    if re.search(r"\b(?:mild|not too spicy|not spicy|low spice|no spice)\b", text):
        return "mild"
    if re.search(r"\b(?:medium|moderate)(?: spice)?\b", text):
        return "medium"
    if re.search(r"\b(?:very spicy|extra spicy|spicy|hot|teekha|tikha)\b", text):
        return "hot"
    return None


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
        spice_preference=_extract_absolute_spice(normalized),
    )
