"""Pieniä tekstityökaluja agenttipilotin harjoitustehtäviä varten."""

import re
import unicodedata

_TRANSLIT = str.maketrans(
    {
        "ß": "ss", "ẞ": "ss",
        "ø": "o", "Ø": "o",
        "æ": "ae", "Æ": "ae",
        "œ": "oe", "Œ": "oe",
    }
)
_REMOVE = str.maketrans("", "", "!?'\"\u2019\u2018\u201c\u201d")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    """Muuta teksti URL-ystävälliseksi tunnisteeksi (vain a-z, 0-9 ja yksittäiset viivat).

    Ääkköset ja muut aksentit muunnetaan ASCIIksi, lainausmerkit ja ! ? poistetaan,
    muut merkit korvataan yhdellä viivalla. Tyhjä tulos palautetaan tyhjänä.
    """
    s = unicodedata.normalize("NFKD", text.translate(_TRANSLIT))
    s = "".join(c for c in s if not unicodedata.category(c).startswith("M")).lower()
    return _NON_ALNUM.sub("-", s.translate(_REMOVE)).strip("-")


def word_count(text: str) -> int:
    """Laske tekstin sanat (välilyönneillä erotetut)."""
    return len(text.split())


def truncate(text: str, n: int) -> str:
    """Lyhennä teksti enintään n merkkiin. Lyhennetyn lopussa on `…`, joka lasketaan n:ään."""
    if n < 0:
        raise ValueError("n ei voi olla negatiivinen")
    if len(text) <= n:
        return text
    if n == 0:
        return ""
    return text[: n - 1] + "…"
