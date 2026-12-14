"""Angepinnte Profile (Favoriten) speichern und für das Popover ordnen.

Gespeichert wird eine geordnete Liste von Schlüsseln "<browser_id>:<profile_id>"
in ~/.config/budgie-profile-launcher/favorites.json. Favoriten, deren Profil
gerade nicht gefunden wird (Browser deinstalliert, Profil gelöscht), bleiben
in der Datei und erscheinen wieder, sobald das Profil zurück ist.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .model import Profile


def default_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "budgie-profile-launcher" / "favorites.json"


def key(profile: Profile) -> str:
    return f"{profile.browser_id}:{profile.profile_id}"


def load(path: Path | None = None) -> list[str]:
    """Gespeicherte Favoriten in Anpinn-Reihenfolge; leer bei fehlender oder kaputter Datei."""
    path = path or default_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("favorites") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    seen: list[str] = []
    for item in items:
        if isinstance(item, str) and item not in seen:
            seen.append(item)
    return seen


def save(favorites: list[str], path: Path | None = None) -> None:
    """Favoriten atomar schreiben, damit ein Absturz keine halbe Datei hinterlässt."""
    path = path or default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"favorites": favorites}, ensure_ascii=False, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".favorites-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def toggle(profile: Profile, path: Path | None = None) -> bool:
    """Profil anpinnen oder lösen; True, wenn es danach angepinnt ist."""
    favorites = load(path)
    k = key(profile)
    if k in favorites:
        favorites.remove(k)
        pinned = False
    else:
        favorites.append(k)
        pinned = True
    save(favorites, path)
    return pinned


def arrange(profiles: list[Profile], favorites: list[str]) -> list[tuple[bool, Profile]]:
    """Favoriten zuerst (in Anpinn-Reihenfolge), danach die übrigen Profile unverändert.

    Ein angepinntes Profil erscheint nur oben, nicht noch einmal in seiner Browser-Gruppe.
    """
    by_key = {key(p): p for p in profiles}
    pinned = [by_key[k] for k in favorites if k in by_key]
    pinned_keys = {key(p) for p in pinned}
    rest = [p for p in profiles if key(p) not in pinned_keys]
    return [(True, p) for p in pinned] + [(False, p) for p in rest]
