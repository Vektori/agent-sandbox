"""Pieniä tekstityökaluja agenttipilotin harjoitustehtäviä varten."""


def slugify(text: str) -> str:
    """Muuta teksti URL-ystävälliseksi tunnisteeksi: pienet kirjaimet, välit viivoiksi."""
    words = text.strip().lower().split()
    return "-".join(words)


def word_count(text: str) -> int:
    """Laske tekstin sanat (välilyönneillä erotetut)."""
    return len(text.split())
