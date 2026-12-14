"""Fenster einem Browser zuordnen, ohne GTK und ohne Fensterbibliothek.

Das Applet liest die offenen Fenster unter Wayland über libxfce4windowing,
unter X11 über libwnck. Beide liefern Klassenbezeichner (Wayland: app_id,
X11: WM_CLASS), die je nach Paket anders lauten. Einzelne Profile lassen
sich daran nicht erkennen, nur der Browser: Die Gruppenschaltflächen wirken
deshalb immer auf alle Fenster eines Browsers.
"""

from __future__ import annotations

from typing import Iterable

# Kleingeschrieben; verglichen wird ohne Rücksicht auf Groß- und Kleinschreibung.
WINDOW_CLASSES: dict[str, tuple[str, ...]] = {
    "chrome": ("google-chrome", "com.google.chrome"),
    "brave": ("brave-browser", "brave", "com.brave.browser"),
    "firefox": ("firefox", "firefox_firefox", "firefox-esr", "org.mozilla.firefox"),
}

_LOOKUP = {cls: browser for browser, classes in WINDOW_CLASSES.items() for cls in classes}


def browser_for_classes(class_ids: Iterable[str | None]) -> str | None:
    """Browser-ID zu den Klassenbezeichnern eines Fensters, oder None."""
    for cls in class_ids:
        if not cls:
            continue
        browser = _LOOKUP.get(cls.strip().lower())
        if browser:
            return browser
    return None


def count_by_browser(windows: Iterable[Iterable[str | None]]) -> dict[str, int]:
    """Anzahl offener Fenster je Browser-ID, aus den Klassenbezeichnern aller Fenster."""
    counts: dict[str, int] = {}
    for class_ids in windows:
        browser = browser_for_classes(class_ids)
        if browser:
            counts[browser] = counts.get(browser, 0) + 1
    return counts


def close_question(browser_name: str, count: int) -> str:
    """Text der Rückfrage vor dem Schließen."""
    if count == 1:
        return f"Das Fenster von {browser_name} schließen?"
    return f"Alle {count} Fenster von {browser_name} schließen?"
