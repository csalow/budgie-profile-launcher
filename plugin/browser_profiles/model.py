"""Datenmodell für Browserprofile, unabhängig von GTK und Budgie."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# Unter diesem Helligkeitswert verschwindet ein Kreis auf einem dunklen Popover
# (Chrome und Brave liefern z. B. #1f1f23); das Applet zieht dann einen hellen Rand.
DARK_LIMIT = 0.25


@dataclass(frozen=True)
class Profile:
    """Ein startbares Browserprofil."""

    browser_id: str
    browser_name: str
    browser_icon: str
    profile_id: str
    name: str
    account: str | None
    avatar_path: Path | None
    color: str | None
    argv: tuple[str, ...]

    def matches(self, query: str) -> bool:
        """True, wenn der Suchbegriff in Name, Konto oder Browser vorkommt."""
        needle = query.strip().casefold()
        if not needle:
            return True
        haystack = " ".join(
            part for part in (self.name, self.account or "", self.browser_name) if part
        ).casefold()
        return all(word in haystack for word in needle.split())


def brightness(color: str) -> float | None:
    """Wahrgenommene Helligkeit einer Farbe #rrggbb zwischen 0 und 1."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color or ""):
        return None
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b


def is_dark(color: str) -> bool:
    """True, wenn ein Kreis in dieser Farbe einen hellen Rand braucht."""
    value = brightness(color)
    return value is not None and value < DARK_LIMIT
