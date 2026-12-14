"""Firefox-Profile aus profiles.ini lesen und neue Profile anlegen.

Firefox führt seine Profile in der Datei profiles.ini im Profilwurzel-
verzeichnis. Je nach Paket liegt dieses woanders (Snap, Flatpak, deb,
XDG). Profile des neuen Profilsystems ("Profile Groups") stehen
ebenfalls in profiles.ini, zusätzlich mit StoreID; Anzeigename und Farbe
kommen dann aus der SQLite-Datei "Profile Groups/<StoreID>.sqlite".
Gestartet wird mit --profile <Pfad>, wie Firefox es selbst tut.

Neue Profile entstehen mit "firefox -CreateProfile" im alten System.
Firefox trennt dessen Argument am ersten Leerzeichen in Name und Pfad,
daher legt das Applet Namen mit Leerzeichen unter einem Platzhalter an
und setzt danach in profiles.ini nur die Name-Zeile dieses Eintrags.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import secrets
import shutil
import sqlite3
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .model import Profile

Which = Callable[[str], "str | None"]

BROWSER_ID = "firefox"
BROWSER_NAME = "Firefox"
BROWSER_ICON = "firefox"


@dataclass(frozen=True)
class FirefoxInstall:
    """Eine Firefox-Installation: Profilwurzel und Startbefehl."""

    kind: str
    root: Path
    command: tuple[str, ...]


# Reihenfolge: Snap zuerst, weil /usr/bin/firefox unter Ubuntu nur den
# Snap startet, der Profile unter ~/.mozilla nicht lesen darf.
_CANDIDATES: tuple[tuple[str, str, tuple[tuple[str, ...], ...]], ...] = (
    ("snap", "snap/firefox/common/.mozilla/firefox", (("/snap/bin/firefox",),)),
    (
        "flatpak",
        ".var/app/org.mozilla.firefox/.mozilla/firefox",
        (("flatpak", "run", "org.mozilla.firefox"),),
    ),
    (
        "flatpak",
        ".var/app/org.mozilla.firefox/config/mozilla/firefox",
        (("flatpak", "run", "org.mozilla.firefox"),),
    ),
    ("xdg", ".config/mozilla/firefox", (("firefox",), ("firefox-esr",))),
    ("classic", ".mozilla/firefox", (("firefox",), ("firefox-esr",))),
)


def find_install(home: Path | None = None, which: Which = shutil.which) -> FirefoxInstall | None:
    """Die erste Installation, bei der profiles.ini und Startbefehl vorhanden sind."""
    home = home or Path.home()
    for kind, rel, commands in _CANDIDATES:
        root = home / rel
        if not (root / "profiles.ini").is_file():
            continue
        for command in commands:
            path = which(command[0])
            if path:
                return FirefoxInstall(kind=kind, root=root, command=(path, *command[1:]))
    return None


# Lesen


def _read_ini(root: Path) -> configparser.RawConfigParser | None:
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # Firefox unterscheidet Groß- und Kleinschreibung.
    try:
        parser.read_string((root / "profiles.ini").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, configparser.Error):
        return None
    return parser


def _section_index(name: str) -> int:
    digits = name[len("Profile"):]
    return int(digits) if digits.isdigit() else 1_000_000


def _profile_path(root: Path, section: configparser.SectionProxy) -> Path | None:
    raw = (section.get("Path") or "").strip()
    if not raw:
        return None
    return root / raw if section.get("IsRelative", "1").strip() == "1" else Path(raw)


def color_from_css(value: object) -> str | None:
    """CSS-Farbe aus der Profildatenbank ("rgb(1,2,3)" oder "#rrggbb") in #rrggbb."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    match = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,[^)]*)?\)", value)
    if match:
        parts = [int(x) for x in match.groups()]
        if all(0 <= x <= 255 for x in parts):
            return "#{:02x}{:02x}{:02x}".format(*parts)
        return None
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value.lower()
    return None


@dataclass(frozen=True)
class _GroupEntry:
    name: str
    color: str | None


def _read_group(root: Path, store_id: str) -> dict[Path, _GroupEntry]:
    """Profile einer Profilgruppe, nach aufgelöstem Pfad. Leer bei jedem Fehler."""
    if not re.fullmatch(r"[0-9A-Za-z]+", store_id):
        return {}
    db = root / "Profile Groups" / f"{store_id}.sqlite"
    if not db.is_file():
        return {}
    try:
        # Nur lesend: Firefox hält die Datei offen und schreibt im WAL-Modus.
        conn = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=0.5)
        try:
            rows = conn.execute("SELECT path, name, themeBg FROM Profiles").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    entries: dict[Path, _GroupEntry] = {}
    for path, name, theme_bg in rows:
        if not isinstance(path, str) or not isinstance(name, str) or not name.strip():
            continue
        resolved = (root / path).resolve()
        entries[resolved] = _GroupEntry(name=name.strip(), color=color_from_css(theme_bg))
    return entries


def _account(profile_dir: Path) -> str | None:
    """E-Mail des Mozilla-Kontos, wenn das Profil angemeldet ist."""
    try:
        data = json.loads((profile_dir / "signedInUser.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    account = data.get("accountData") if isinstance(data, dict) else None
    email = account.get("email") if isinstance(account, dict) else None
    return email.strip() or None if isinstance(email, str) else None


def read_profiles(home: Path | None = None, which: Which = shutil.which) -> list[Profile]:
    """Alle Firefox-Profile in der Reihenfolge von profiles.ini.

    Gibt eine leere Liste zurück, wenn Firefox oder profiles.ini fehlen
    oder nicht lesbar sind. Fehler werden nie nach oben gereicht.
    """
    install = find_install(home, which)
    if install is None:
        return []
    return _profiles_of(install)


def _profiles_of(install: FirefoxInstall) -> list[Profile]:
    ini = _read_ini(install.root)
    if ini is None:
        return []

    sections = sorted(
        (s for s in ini.sections() if s.startswith("Profile")), key=_section_index
    )
    groups: dict[str, dict[Path, _GroupEntry]] = {}
    profiles: list[Profile] = []
    seen: set[Path] = set()
    for section_name in sections:
        section = ini[section_name]
        path = _profile_path(install.root, section)
        if path is None or not path.is_dir():
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)

        name = (section.get("Name") or "").strip() or path.name
        color = None
        store_id = (section.get("StoreID") or "").strip()
        if store_id:
            if store_id not in groups:
                groups[store_id] = _read_group(install.root, store_id)
            entry = groups[store_id].get(resolved)
            if entry is not None:
                name, color = entry.name, entry.color

        profiles.append(
            Profile(
                browser_id=BROWSER_ID,
                browser_name=BROWSER_NAME,
                browser_icon=BROWSER_ICON,
                profile_id=str(path),
                name=name,
                account=_account(path),
                avatar_path=None,
                color=color,
                argv=(*install.command, "--profile", str(path)),
            )
        )
    return profiles


# Anlegen


class CreateError(ValueError):
    """Ein Profil kann so nicht angelegt werden; die Meldung ist für Menschen."""


@dataclass(frozen=True)
class CreatePlan:
    """Was zum Anlegen eines Profils nötig ist.

    argv legt das Profil unter create_name an. Weicht create_name vom
    gewünschten Namen ab, setzt finish_create den Namen danach um.
    """

    install: FirefoxInstall
    name: str
    create_name: str
    path: Path
    argv: tuple[str, ...]


_SALT_CHARS = string.ascii_lowercase + string.digits


def _salt() -> str:
    return "".join(secrets.choice(_SALT_CHARS) for _ in range(8))


def _dir_name(name: str) -> str:
    cleaned = re.sub(r"[^\w.-]+", "-", name, flags=re.UNICODE).strip("-.")
    return cleaned[:40] or "profil"


def plan_create(install: FirefoxInstall, name: str) -> CreatePlan:
    """Prüft den Namen und bereitet "firefox -CreateProfile" vor.

    Wirft CreateError, wenn der Name leer, ungültig oder schon vergeben ist.
    """
    name = name.strip()
    if not name:
        raise CreateError("Bitte einen Namen eingeben.")
    if len(name) > 100:
        raise CreateError("Der Name ist zu lang.")
    if any(ch in name for ch in "\r\n\x00[]") or not name.isprintable():
        raise CreateError("Der Name enthält ungültige Zeichen.")
    existing = {p.name.casefold() for p in _profiles_of(install)}
    ini = _read_ini(install.root)
    if ini is not None:
        existing |= {
            (ini[s].get("Name") or "").strip().casefold()
            for s in ini.sections()
            if s.startswith("Profile")
        }
    if name.casefold() in existing:
        raise CreateError(f"Ein Profil „{name}“ gibt es schon.")

    salt = _salt()
    path = install.root / f"{salt}.{_dir_name(name)}"
    # Firefox trennt am ersten Leerzeichen: davor Name, danach Pfad.
    create_name = name if " " not in name else f"neu-{salt}"
    # --headless: ohne Display und ohne Fenster; Firefox trägt den Pfad
    # dann relativ in profiles.ini ein und beendet sich sofort.
    argv = (*install.command, "--headless", "-CreateProfile", f"{create_name} {path}")
    return CreatePlan(install=install, name=name, create_name=create_name, path=path, argv=argv)


def finish_create(plan: CreatePlan) -> bool:
    """Nach erfolgreichem -CreateProfile: Profil prüfen und ggf. umbenennen.

    Gibt True zurück, wenn das Profil mit dem gewünschten Namen in
    profiles.ini steht.
    """
    ini_path = plan.install.root / "profiles.ini"
    try:
        text = ini_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    new_text, found_name = rename_in_ini(
        text, plan.install.root, plan.path, plan.create_name, plan.name
    )
    if found_name is None:
        return False
    if new_text == text:
        return found_name == plan.name
    tmp = ini_path.with_name(f".profiles.ini.{os.getpid()}.tmp")
    try:
        tmp.write_text(new_text, encoding="utf-8")
        os.replace(tmp, ini_path)
    except OSError:
        tmp.unlink(missing_ok=True)
        return False
    return True


def rename_in_ini(
    text: str, root: Path, path: Path, old: str, new: str
) -> tuple[str, str | None]:
    """Setzt Name=old auf Name=new im Profilabschnitt mit diesem Pfad.

    Alle anderen Zeilen bleiben unverändert. Gibt den neuen Text und den
    vorgefundenen Namen des Abschnitts zurück (None, wenn keiner passt).
    """
    target = path.resolve()
    lines = text.splitlines(keepends=True)

    blocks: list[tuple[int, int]] = []  # (Kopfzeile, Ende exklusiv)
    start = None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("["):
            if start is not None:
                blocks.append((start, i))
            start = i
    if start is not None:
        blocks.append((start, len(lines)))

    for head, end in blocks:
        header = lines[head].strip()
        if not (header.startswith("[Profile") and header.endswith("]")):
            continue
        keys: dict[str, tuple[int, str]] = {}
        for i in range(head + 1, end):
            key, sep, value = lines[i].partition("=")
            if sep:
                keys.setdefault(key.strip(), (i, value.strip()))
        raw_path = keys.get("Path", (0, ""))[1]
        if not raw_path:
            continue
        relative = keys.get("IsRelative", (0, "1"))[1] == "1"
        candidate = (root / raw_path) if relative else Path(raw_path)
        if candidate.resolve() != target:
            continue
        if "Name" not in keys:
            return text, None
        index, current = keys["Name"]
        if current != old:
            return text, current
        ending = "\n" if lines[index].endswith("\n") else ""
        if lines[index].endswith("\r\n"):
            ending = "\r\n"
        lines[index] = f"Name={new}{ending}"
        return "".join(lines), new
    return text, None
