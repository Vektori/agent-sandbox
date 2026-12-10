"""Pieniä tekstityökaluja agenttipilotin harjoitustehtäviä varten."""


def slugify(text: str) -> str:
    """Muuta teksti URL-ystävälliseksi tunnisteeksi: pienet kirjaimet, välit viivoiksi."""
    words = text.strip().lower().split()
    return "-".join(words)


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
