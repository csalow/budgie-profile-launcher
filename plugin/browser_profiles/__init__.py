"""Kern des Browser Profile Launchers: Profile finden, ohne GTK oder Budgie.

Der Kern ist ohne Desktop testbar (pytest auf dem Server) und wird vom
Budgie-Applet in budgie_profile_launcher.py nur angezeigt und gestartet.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from . import firefox
from .chromium import BRAVE, CHROME, read_profiles as _read_chromium
from .model import Profile

ENABLED_CHROMIUM_BROWSERS = (CHROME, BRAVE)


def discover_profiles(home: Path | None = None, which=shutil.which) -> list[Profile]:
    """Alle Profile aller aktivierten Browser, gruppiert nach Browser."""
    profiles: list[Profile] = []
    for browser in ENABLED_CHROMIUM_BROWSERS:
        profiles.extend(_read_chromium(browser, home=home, which=which))
    profiles.extend(firefox.read_profiles(home=home, which=which))
    return profiles


__all__ = ["Profile", "discover_profiles", "firefox"]
