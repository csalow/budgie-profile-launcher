"""Profile von Chromium-basierten Browsern aus der Datei "Local State" lesen.

Chrome, Chromium, Brave, Vivaldi und Edge führen ihre Profile gleich:
im Konfigurationsverzeichnis liegt die JSON-Datei "Local State", deren
Abschnitt profile.info_cache je Profilverzeichnis (z. B. "Default",
"Profile 1") Name, Konto und Darstellung enthält. Gestartet wird mit
--profile-directory=<Verzeichnisname>.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .model import Profile

Which = Callable[[str], "str | None"]


@dataclass(frozen=True)
class ChromiumInstall:
    """Eine Paketvariante: Konfigurationsverzeichnis und mögliche Startbefehle.

    Verzeichnis und Befehl gehören zusammen: Der Snap von Brave liest nur
    seine Konfiguration unter ~/snap, das deb-Paket nur ~/.config.
    """

    kind: str
    config_dir: str
    commands: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class ChromiumBrowser:
    id: str
    name: str
    icon: str
    installs: tuple[ChromiumInstall, ...]

    def find_install(self, home: Path, which: Which = shutil.which) -> tuple[Path, tuple[str, ...]] | None:
        """Die erste Paketvariante mit "Local State" und vorhandenem Startbefehl."""
        for install in self.installs:
            config_dir = home / install.config_dir
            if not (config_dir / "Local State").is_file():
                continue
            for command in install.commands:
                path = which(command[0])
                if path:
                    return config_dir, (path, *command[1:])
        return None


CHROME = ChromiumBrowser(
    id="chrome",
    name="Google Chrome",
    icon="google-chrome",
    installs=(
        ChromiumInstall(
            "deb", ".config/google-chrome", (("google-chrome-stable",), ("google-chrome",))
        ),
    ),
)

BRAVE = ChromiumBrowser(
    id="brave",
    name="Brave",
    icon="brave-browser",
    installs=(
        ChromiumInstall(
            "deb",
            ".config/BraveSoftware/Brave-Browser",
            (("brave-browser",), ("brave-browser-stable",)),
        ),
        ChromiumInstall(
            "snap",
            "snap/brave/current/.config/BraveSoftware/Brave-Browser",
            (("/snap/bin/brave",),),
        ),
        ChromiumInstall(
            "flatpak",
            ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser",
            (("flatpak", "run", "com.brave.Browser"),),
        ),
    ),
)


def color_from_skia(value: object) -> str | None:
    """Skia-Farbwert (vorzeichenbehaftetes ARGB-Int) in #rrggbb umwandeln."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return "#{:06x}".format(value & 0xFFFFFF)


def display_name(dir_name: str, info: dict) -> str:
    """Den Namen bestimmen, den Chrome selbst für das Profil anzeigt."""
    name = (info.get("name") or "").strip()
    if info.get("is_using_default_name"):
        gaia = (info.get("gaia_given_name") or info.get("gaia_name") or "").strip()
        if gaia:
            return gaia
    return name or dir_name


def _avatar_path(profile_dir: Path, info: dict) -> Path | None:
    """Das Bild des Google-Kontos, das zum Profil gehört.

    Bevorzugt wird das Bild, das Chrome unter der Google-ID des Kontos in
    "Accounts/Avatar Images" ablegt. "Google Profile Picture.png" kann ein
    veralteter Rest sein und das Bild eines anderen Kontos zeigen.
    """
    gaia_id = str(info.get("gaia_id") or "")
    if gaia_id.isdigit():
        account_image = profile_dir / "Accounts" / "Avatar Images" / gaia_id
        if account_image.is_file():
            return account_image
    file_name = info.get("gaia_picture_file_name")
    if not file_name:
        return None
    candidate = profile_dir / file_name
    return candidate if candidate.is_file() else None


def read_profiles(
    browser: ChromiumBrowser,
    home: Path | None = None,
    which: Which = shutil.which,
) -> list[Profile]:
    """Alle Profile eines Chromium-Browsers, in dessen eigener Reihenfolge.

    Gibt eine leere Liste zurück, wenn Browser oder Konfiguration fehlen
    oder "Local State" nicht lesbar ist. Fehler werden nie nach oben
    gereicht, damit das Panel-Applet stabil bleibt.
    """
    home = home or Path.home()
    found = browser.find_install(home, which)
    if found is None:
        return []
    config_dir, command = found

    try:
        data = json.loads((config_dir / "Local State").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []

    section = data.get("profile") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        return []
    cache = section.get("info_cache")
    if not isinstance(cache, dict):
        return []
    order = section.get("profiles_order")
    order = [p for p in order if isinstance(p, str)] if isinstance(order, list) else []

    profiles: list[Profile] = []
    for dir_name, info in cache.items():
        if not isinstance(info, dict):
            continue
        if info.get("is_ephemeral") or info.get("is_omitted_from_profile_list"):
            continue
        profile_dir = config_dir / dir_name
        if not profile_dir.is_dir():
            continue
        profiles.append(
            Profile(
                browser_id=browser.id,
                browser_name=browser.name,
                browser_icon=browser.icon,
                profile_id=dir_name,
                name=display_name(dir_name, info),
                account=(info.get("user_name") or "").strip() or None,
                avatar_path=_avatar_path(profile_dir, info),
                color=color_from_skia(info.get("profile_highlight_color")),
                argv=(*command, f"--profile-directory={dir_name}"),
            )
        )

    position = {name: i for i, name in enumerate(order)}
    profiles.sort(key=lambda p: (position.get(p.profile_id, len(position)), p.name.casefold()))
    return profiles
