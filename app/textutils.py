"""Pieniä tekstityökaluja agenttipilotin harjoitustehtäviä varten."""


def slugify(text: str) -> str:
    """Muuta teksti URL-ystävälliseksi tunnisteeksi: pienet kirjaimet, välit viivoiksi."""
    words = text.strip().lower().split()
    return "-".join(words)


def word_count(text: str) -> int:
    """Laske tekstin sanat (välilyönneillä erotetut)."""
    return len(text.split())


def is_palindrome(text: str) -> bool:
    """Palauta True, jos teksti on sama etu- ja takaperin.

    Vain kirjaimilla ja numeroilla on merkitystä; kirjainkoko, välilyönnit ja
    välimerkit ohitetaan. Tyhjä teksti on palindromi.
    """
    chars = [c.casefold() for c in text if c.isalnum()]
    return chars == chars[::-1]
