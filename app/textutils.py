"""Pieniä tekstityökaluja agenttipilotin harjoitustehtäviä varten."""

import math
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


def is_palindrome(text: str) -> bool:
    """Palauta True, jos teksti on sama etu- ja takaperin.

    Vain kirjaimilla ja numeroilla on merkitystä; kirjainkoko, välilyönnit ja
    välimerkit ohitetaan. Tyhjä teksti on palindromi.
    """
    s = "".join(c for c in text if c.isalnum()).casefold()
    return s == s[::-1]


def truncate(text: str, n: int) -> str:
    """Lyhennä teksti enintään n merkkiin. Lyhennetyn lopussa on `…`, joka lasketaan n:ään."""
    if n < 0:
        raise ValueError("n ei voi olla negatiivinen")
    if len(text) <= n:
        return text
    if n == 0:
        return ""
    return text[: n - 1] + "…"


def normalize_whitespace(text: str) -> str:
    """Korvaa jokainen tyhjämerkkijakso yhdellä välilyönnillä ja poista tyhjämerkit alusta ja lopusta.

    Tyhjämerkkejä ovat välilyönti, tabulaattori, rivinvaihdot ja Unicoden tyhjämerkit
    (esim. sitova välilyönti U+00A0). Muut merkit, myös ääkköset, säilyvät ennallaan.
    """
    return " ".join(text.split())


_EDGE_PUNCT = ".,!?:;\"'"


def word_frequencies(text: str) -> dict[str, int]:
    """Laske, kuinka monta kertaa kukin sana esiintyy tekstissä.

    Teksti käsitellään ensin `normalize_whitespace`-funktiolla ja jaetaan välilyönneistä.
    Sanat muutetaan pienaakkosiksi ja niiden alusta ja lopusta poistetaan välimerkit
    `.,!?:;"'`; sanan keskellä olevia välimerkkejä ei poisteta. Tyhjäksi jäävät sanat
    ohitetaan, joten tyhjä teksti ja pelkät välimerkit palauttavat `{}`.
    """
    counts: dict[str, int] = {}
    for raw in normalize_whitespace(text).split(" "):
        word = raw.lower().strip(_EDGE_PUNCT)
        if word:
            counts[word] = counts.get(word, 0) + 1
    return counts


def reading_time(text: str, wpm: int = 200) -> int:
    """Palauta tekstin arvioitu lukuaika kokonaisina minuutteina (pyöristetään ylöspäin).

    Sanamäärä lasketaan `word_count`-funktiolla. Tyhjä teksti tai pelkät tyhjämerkit
    palauttavat 0. Jos `wpm` on 0 tai negatiivinen, nostetaan `ValueError`.
    """
    if wpm <= 0:
        raise ValueError("wpm on oltava positiivinen")
    return math.ceil(word_count(text) / wpm)


_SENTENCE_END = re.compile(r"[.!?]+")


def count_sentences(text: str) -> int:
    """Laske tekstin virkkeet.

    Virke päättyy merkkiin `.`, `!` tai `?`; peräkkäiset päätemerkit (`?!`, `...`)
    lasketaan yhdeksi päätteeksi. Viimeinen virke lasketaan, vaikka päätemerkki
    puuttuisi. Virkkeessä on oltava vähintään yksi kirjain tai numero, joten tyhjä
    teksti, pelkät tyhjämerkit ja pelkät välimerkit palauttavat 0.
    """
    return sum(
        1 for part in _SENTENCE_END.split(text) if any(c.isalnum() for c in part)
    )


def _is_accent_mark(char: str) -> bool:
    """Onko merkki poistettava diakriittinen merkki (ei emojin tai variaatiovalitsin)."""
    if not unicodedata.category(char).startswith("M"):
        return False
    if unicodedata.category(char) == "Me":  # esim. keycap U+20E3
        return False
    code = ord(char)
    return not (0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF)


def strip_accents(text: str) -> str:
    """Poista kirjaimista diakriittiset merkit (esim. `é` → `e`, `ñ` → `n`, `ä` → `a`).

    Teksti hajotetaan NFD-muotoon, yhdistyvät merkit (Unicode-luokka M) poistetaan
    ja tulos yhdistetään takaisin NFC-muotoon, jotta esim. hangul-tavut säilyvät.
    Emojien osina olevat merkit (variaatiovalitsimet U+FE00–FE0F ja ympäröivät
    merkit kuten keycap U+20E3) säilytetään.
    Merkit, joilla ei ole diakriittistä merkkiä (numerot, välimerkit, emojit,
    kiinalaiset merkit), säilyvät ennallaan. Tyhjä merkkijono palauttaa `""`.
    """
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(c for c in decomposed if not _is_accent_mark(c))
    return unicodedata.normalize("NFC", stripped)
