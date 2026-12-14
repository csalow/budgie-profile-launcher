"""Link aus der Zwischenablage erkennen und in einem Profil öffnen.

Als Link gilt nur eine einzelne http- oder https-Adresse mit Host, ohne
Leerzeichen. Alles andere (Text, Pfade, javascript:, file:) wird ignoriert,
damit ein Klick nie etwas Unerwartetes an den Browser übergibt.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from .model import Profile

MAX_LENGTH = 4096


def extract_url(text: str | None) -> str | None:
    """Die URL aus dem Zwischenablagetext, oder None, wenn es keine ist."""
    if not text:
        return None
    candidate = text.strip()
    if not candidate or len(candidate) > MAX_LENGTH:
        return None
    if any(ch.isspace() for ch in candidate):
        return None
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    return candidate


def label(url: str, limit: int = 48) -> str:
    """Kurzform für die Hinweiszeile: Host und Pfad ohne Schema."""
    parts = urlsplit(url)
    text = (parts.netloc + parts.path).rstrip("/")
    if parts.query:
        text += "?" + parts.query
    return text if len(text) <= limit else text[: limit - 1] + "…"


def argv_with_url(profile: Profile, url: str) -> tuple[str, ...]:
    """Startbefehl des Profils mit der URL als letztem Argument.

    Chrome, Brave und Firefox öffnen die URL im angegebenen Profil, auch wenn
    dieses schon läuft: Dann übernimmt das laufende Fenster den Link.
    """
    if extract_url(url) != url:
        raise ValueError("keine gültige http- oder https-URL")
    return (*profile.argv, url)
