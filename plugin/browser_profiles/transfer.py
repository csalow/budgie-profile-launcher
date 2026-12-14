"""Browserprofile exportieren und auf einem anderen PC importieren (Stufe 5).

Ein Export ist ein tar-Strom, den der Aufrufer verschlüsselt (age, siehe
crypt.py). Der Strom beginnt mit manifest.json, danach folgen keyring.json
(Schlüssel aus dem GNOME-Schlüsselbund), favorites.json und die Dateien je
Browser unter "<browser_id>/". Geheimnisse liegen nie unverschlüsselt auf der
Platte: keyring.json wird im Speicher erzeugt und beim Import im Speicher
gelesen.

Regeln (docs/projekt.md, Plan Stufe 5):
- Chrome-Profile mit Google-Konto werden leer angelegt (Name, Farbe,
  Reihenfolge) und auf dem neuen PC per Synchronisation gefüllt; mit
  google_full=True (--mit-google-konten) gehen sie vollständig mit und
  bleiben angemeldet.
- Brave und Firefox gehen vollständig mit.
- Caches werden ausgelassen, Sperrdateien und symbolische Links ebenso.
- Laufende Browser verhindern Export und Import.
- Der Import ersetzt eine vorhandene Konfiguration, die vorher als
  "<Ordner>.vor-import-<Zeit>" beiseitegelegt wird.
"""

from __future__ import annotations

import configparser
import io
import json
import os
import shutil
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, Callable, Iterator

from . import favorites as favorites_mod
from . import firefox
from .chromium import BRAVE, CHROME, ChromiumBrowser

FORMAT = 1
Which = Callable[[str], "str | None"]

# Verzeichnisse, die Browser selbst neu aufbauen; in jeder Tiefe ausgelassen.
SKIP_DIRS = frozenset({
    "Cache", "Code Cache", "GPUCache", "CacheStorage", "ScriptCache", "GrShaderCache",
    "GraphiteDawnCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
    "ShaderCache", "component_crx_cache", "Crash Reports", "Crashpad",
    "cache2", "startupCache", "crashes", "minidumps", "OfflineCache", "shader-cache",
})
SKIP_FILES = frozenset({"SingletonLock", "SingletonCookie", "SingletonSocket", "lock", ".parentlock"})

# Felder eines leer angelegten Chrome-Profils in "Local State"; Kontodaten fallen weg.
EMPTY_PROFILE_FIELDS = (
    "name", "avatar_icon", "is_using_default_avatar", "profile_highlight_color",
    "default_avatar_fill_color", "default_avatar_stroke_color", "profile_color_seed",
)

KEYRING_APPS = {"chrome": "Chrome Safe Storage", "brave": "Brave Safe Storage"}


class TransferError(RuntimeError):
    """Export oder Import ist so nicht möglich; die Meldung ist für Menschen."""


# Plan


@dataclass
class ProfilePlan:
    id: str  # Chromium: Verzeichnisname; Firefox: Pfad im Archiv
    name: str
    mode: str  # "full" oder "empty"
    source: Path | None = None


@dataclass
class BrowserPlan:
    id: str
    name: str
    kind: str
    root: Path
    profiles: list[ProfilePlan] = field(default_factory=list)
    size: int = 0


@dataclass
class ExportPlan:
    browsers: list[BrowserPlan]
    keyring_apps: list[str]

    @property
    def size(self) -> int:
        return sum(b.size for b in self.browsers)


def _walk_files(base: Path) -> Iterator[Path]:
    """Alle regulären Dateien unter base, ohne Caches, Sperrdateien und Links."""
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d))
        )
        for name in sorted(filenames):
            if name in SKIP_FILES:
                continue
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                continue
            yield path


def _dir_size(base: Path) -> int:
    total = 0
    for path in _walk_files(base):
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_alive(link: Path) -> bool:
    """True, wenn eine Sperre zu einem laufenden Browser gehört.

    Chrome und Brave schreiben "SingletonLock -> <Rechner>-<PID>", Firefox
    "lock -> <IP>:+<PID>". Nach einem Absturz bleibt der Link stehen; der
    Browser prüft dann selbst, ob der Prozess noch lebt, und das tun wir auch.
    Unbekannte Formate gelten vorsichtshalber als belegt.
    """
    if not os.path.lexists(link):
        return False
    try:
        target = os.readlink(link)
    except OSError:
        return True
    if ":+" in target:
        pid_text = target.rsplit(":+", 1)[1]
    else:
        host, _, pid_text = target.rpartition("-")
        if host and host != os.uname().nodename:
            return False  # Sperre eines anderen Rechners, hier bedeutungslos
    if not pid_text.isdigit():
        return True
    return _pid_alive(int(pid_text))


def _chromium_running(config_dir: Path) -> bool:
    return lock_alive(config_dir / "SingletonLock")


def _firefox_running(profile_dir: Path) -> bool:
    return lock_alive(profile_dir / "lock")


def _has_google_account(info: dict) -> bool:
    return bool((info.get("gaia_id") or "").strip() or (info.get("user_name") or "").strip())


def _read_local_state(config_dir: Path) -> dict:
    try:
        data = json.loads((config_dir / "Local State").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TransferError(f"{config_dir / 'Local State'} nicht lesbar: {exc}") from exc
    if not isinstance(data, dict):
        raise TransferError(f"{config_dir / 'Local State'} hat ein unbekanntes Format")
    return data


def _plan_chromium(
    browser: ChromiumBrowser, home: Path, which: Which, google_full: bool = False
) -> BrowserPlan | None:
    for install in browser.installs:
        config_dir = home / install.config_dir
        if (config_dir / "Local State").is_file():
            break
    else:
        return None
    if _chromium_running(config_dir):
        raise TransferError(f"{browser.name} läuft noch. Bitte alle Fenster schließen (Applet: Schließen-Symbol).")
    data = _read_local_state(config_dir)
    cache = (data.get("profile") or {}).get("info_cache") or {}
    plan = BrowserPlan(id=browser.id, name=browser.name, kind=install.kind, root=config_dir)
    plan.size = (config_dir / "Local State").stat().st_size
    for dir_name, info in cache.items():
        if not isinstance(info, dict) or not (config_dir / dir_name).is_dir():
            continue
        name = (info.get("name") or dir_name).strip()
        # Nur Chrome synchronisiert über das Google-Konto (Entscheidung 13.12.2026).
        google = browser.id == "chrome" and _has_google_account(info)
        mode = "empty" if google and not google_full else "full"
        plan.profiles.append(ProfilePlan(id=dir_name, name=name, mode=mode, source=config_dir / dir_name))
        if mode == "full":
            plan.size += _dir_size(config_dir / dir_name)
    return plan


def _plan_firefox(home: Path, which: Which) -> BrowserPlan | None:
    install = firefox.find_install(home, which)
    if install is None:
        return None
    plan = BrowserPlan(id="firefox", name="Firefox", kind=install.kind, root=install.root)
    used: set[str] = set()
    for profile in firefox._profiles_of(install):
        path = Path(profile.profile_id)
        if _firefox_running(path):
            raise TransferError("Firefox läuft noch. Bitte alle Fenster schließen (Applet: Schließen-Symbol).")
        try:
            rel = path.relative_to(install.root).as_posix()
        except ValueError:
            rel = f"extern/{path.name}"
        while rel in used:
            rel += "-2"
        used.add(rel)
        plan.profiles.append(ProfilePlan(id=rel, name=profile.name, mode="full", source=path))
        plan.size += _dir_size(path)
    return plan


def plan_export(
    home: Path | None = None,
    which: Which = shutil.which,
    browsers: set[str] | None = None,
    keyring_available: Callable[[str], bool] = lambda app: True,
    google_full: bool = False,
) -> ExportPlan:
    """Was exportiert würde. Wirft TransferError, wenn ein Browser noch läuft."""
    home = home or Path.home()
    plans: list[BrowserPlan] = []
    for browser in (CHROME, BRAVE):
        if browsers is None or browser.id in browsers:
            plan = _plan_chromium(browser, home, which, google_full)
            if plan:
                plans.append(plan)
    if browsers is None or "firefox" in browsers:
        plan = _plan_firefox(home, which)
        if plan:
            plans.append(plan)
    apps = [
        b.id for b in plans
        if b.id in KEYRING_APPS and any(p.mode == "full" for p in b.profiles) and keyring_available(b.id)
    ]
    return ExportPlan(browsers=plans, keyring_apps=apps)


# Export


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = int(time.time())
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


def _add_tree(tar: tarfile.TarFile, base: Path, arc_base: str) -> None:
    for path in _walk_files(base):
        rel = path.relative_to(base).as_posix()
        try:
            tar.add(str(path), arcname=f"{arc_base}/{rel}", recursive=False)
        except OSError as exc:
            # Einzelne unlesbare Dateien sind kein Grund, den Umzug abzubrechen.
            print(f"Übersprungen: {path} ({exc})")


def _empty_local_state_entry(info: dict) -> dict:
    entry = {k: info[k] for k in EMPTY_PROFILE_FIELDS if k in info}
    entry["is_using_default_name"] = False
    return entry


def _export_chromium(tar: tarfile.TarFile, plan: BrowserPlan) -> None:
    data = _read_local_state(plan.root)
    profile = data.setdefault("profile", {})
    cache = profile.get("info_cache") or {}
    planned = {p.id: p for p in plan.profiles}
    new_cache = {}
    for dir_name, info in cache.items():
        p = planned.get(dir_name)
        if p is None:
            continue
        new_cache[dir_name] = info if p.mode == "full" else _empty_local_state_entry(info)
    profile["info_cache"] = new_cache
    order = profile.get("profiles_order")
    if isinstance(order, list):
        profile["profiles_order"] = [d for d in order if d in new_cache]
    _add_bytes(tar, f"{plan.id}/Local State", json.dumps(data, ensure_ascii=False).encode())
    if (plan.root / "First Run").is_file():
        _add_bytes(tar, f"{plan.id}/First Run", b"")
    for p in plan.profiles:
        if p.mode == "full":
            _add_tree(tar, p.source, f"{plan.id}/{p.id}")
        else:
            prefs = {"profile": {"name": p.name}}
            _add_bytes(tar, f"{plan.id}/{p.id}/Preferences", json.dumps(prefs, ensure_ascii=False).encode())


def _ini_text(parser: configparser.RawConfigParser) -> bytes:
    out = io.StringIO()
    parser.write(out, space_around_delimiters=False)
    return out.getvalue().encode()


def _export_firefox(tar: tarfile.TarFile, plan: BrowserPlan) -> None:
    ini = firefox._read_ini(plan.root)
    if ini is None:
        raise TransferError(f"{plan.root / 'profiles.ini'} nicht lesbar")
    by_source = {p.source.resolve(): p for p in plan.profiles}
    for section in ini.sections():
        if not section.startswith("Profile"):
            continue
        path = firefox._profile_path(plan.root, ini[section])
        p = by_source.get(path.resolve()) if path else None
        if p is None:
            ini.remove_section(section)
            continue
        ini[section]["Path"] = p.id
        ini[section]["IsRelative"] = "1"
    _add_bytes(tar, "firefox/profiles.ini", _ini_text(ini))
    if (plan.root / "installs.ini").is_file():
        tar.add(str(plan.root / "installs.ini"), arcname="firefox/installs.ini", recursive=False)
    if (plan.root / "Profile Groups").is_dir():
        _add_tree(tar, plan.root / "Profile Groups", "firefox/Profile Groups")
    for p in plan.profiles:
        _add_tree(tar, p.source, f"firefox/{p.id}")


def _portable_favorites(plan: ExportPlan, items: list[str]) -> list[dict]:
    """Favoriten ohne absolute Firefox-Pfade, damit sie auf dem neuen PC passen."""
    firefox_plan = next((b for b in plan.browsers if b.id == "firefox"), None)
    by_path = {str(p.source): p.id for p in firefox_plan.profiles} if firefox_plan else {}
    result = []
    for key in items:
        browser, _, profile_id = key.partition(":")
        if browser == "firefox":
            if profile_id in by_path:
                result.append({"browser": "firefox", "rel": by_path[profile_id]})
        else:
            result.append({"key": key})
    return result


def export_to(
    stream: IO[bytes],
    plan: ExportPlan,
    read_keyring: Callable[[str], dict | None],
    favorites_path: Path | None = None,
) -> dict:
    """Schreibt den Export als tar-Strom und gibt das Manifest zurück."""
    keyring = []
    for app in plan.keyring_apps:
        item = read_keyring(app)
        if item:
            keyring.append({"app": app, **item})
    favs = _portable_favorites(plan, favorites_mod.load(favorites_path))
    manifest = {
        "format": FORMAT,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "browsers": [
            {
                "id": b.id,
                "name": b.name,
                "kind": b.kind,
                "size": b.size,
                "profiles": [{"id": p.id, "name": p.name, "mode": p.mode} for p in b.profiles],
            }
            for b in plan.browsers
        ],
        "keyring": [k["app"] for k in keyring],
        "favorites": len(favs),
    }
    with tarfile.open(fileobj=stream, mode="w|") as tar:
        _add_bytes(tar, "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode())
        if keyring:
            _add_bytes(tar, "keyring.json", json.dumps(keyring).encode())
        _add_bytes(tar, "favorites.json", json.dumps(favs, ensure_ascii=False).encode())
        for b in plan.browsers:
            if b.id == "firefox":
                _export_firefox(tar, b)
            else:
                _export_chromium(tar, b)
    return manifest


# Import


@dataclass
class ImportTarget:
    browser_id: str
    kind: str
    root: Path


def _snap_ready(home: Path, rel: str) -> bool:
    """Snap-Ordner legt snapd beim ersten Start an; selbst angelegt wäre er falsch."""
    parts = PurePosixPath(rel).parts
    if not parts or parts[0] != "snap":
        return True
    return (home / "snap" / parts[1]).is_dir()


def import_targets(home: Path | None = None, which: Which = shutil.which) -> dict[str, ImportTarget]:
    """Zielordner je Browser auf diesem PC, nach installierter Paketvariante."""
    home = home or Path.home()
    targets: dict[str, ImportTarget] = {}
    for browser in (CHROME, BRAVE):
        for install in browser.installs:
            if any(which(c[0]) for c in install.commands) and _snap_ready(home, install.config_dir):
                targets[browser.id] = ImportTarget(browser.id, install.kind, home / install.config_dir)
                break
    for kind, rel, commands in firefox._CANDIDATES:
        if any(which(c[0]) for c in commands) and _snap_ready(home, rel):
            targets["firefox"] = ImportTarget("firefox", kind, home / rel)
            break
    return targets


def _safe_member_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise TransferError(f"Ungültiger Pfad im Archiv: {name}")
    return path


def read_manifest(stream: IO[bytes]) -> dict:
    """Nur das Manifest lesen (erstes Element des Archivs)."""
    with tarfile.open(fileobj=stream, mode="r|") as tar:
        member = tar.next()
        if member is None or member.name != "manifest.json":
            raise TransferError("Kein Export des Browser Profile Launchers")
        return json.loads(tar.extractfile(member).read())


def _running_at_target(browser_id: str, root: Path) -> bool:
    if not root.exists():
        return False
    if browser_id == "firefox":
        return any(_firefox_running(p) for p in root.iterdir() if p.is_dir())
    return _chromium_running(root)


@dataclass
class ImportResult:
    imported: dict[str, Path] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    backups: list[Path] = field(default_factory=list)
    keyring: list[str] = field(default_factory=list)
    manifest: dict = field(default_factory=dict)


def import_from(
    stream: IO[bytes],
    targets: dict[str, ImportTarget],
    write_keyring: Callable[[dict, str], bool],
    favorites_path: Path | None = None,
    only: set[str] | None = None,
    stamp: str | None = None,
) -> ImportResult:
    """Liest den Export, legt ihn in Zwischenordner und tauscht erst am Ende aus.

    Bricht der Strom ab (falsche Passphrase, beschädigte Datei), bleibt die
    vorhandene Konfiguration unberührt; die Zwischenordner werden entfernt.
    """
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    result = ImportResult()
    staging: dict[str, Path] = {}
    keyring: list[dict] = []
    favs: list[dict] = []
    manifest: dict | None = None
    try:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                path = _safe_member_path(member.name)
                if manifest is None:
                    if member.name != "manifest.json":
                        raise TransferError("Kein Export des Browser Profile Launchers")
                    manifest = json.loads(tar.extractfile(member).read())
                    if manifest.get("format") != FORMAT:
                        raise TransferError(f"Unbekanntes Exportformat {manifest.get('format')}")
                    for b in manifest.get("browsers", []):
                        bid = b["id"]
                        if only is not None and bid not in only:
                            result.skipped[bid] = "nicht ausgewählt"
                        elif bid not in targets:
                            result.skipped[bid] = "auf diesem PC nicht installiert oder noch nie gestartet"
                        elif _running_at_target(bid, targets[bid].root):
                            raise TransferError(f"{b['name']} läuft auf diesem PC. Bitte erst schließen.")
                        else:
                            root = targets[bid].root
                            stage = root.parent / f".{root.name}.import-{stamp}"
                            stage.mkdir(parents=True, exist_ok=False)
                            staging[bid] = stage
                    continue
                if member.name == "keyring.json":
                    keyring = json.loads(tar.extractfile(member).read())  # nur im Speicher
                    continue
                if member.name == "favorites.json":
                    favs = json.loads(tar.extractfile(member).read())
                    continue
                if not member.isfile():
                    continue
                bid, rest = path.parts[0], PurePosixPath(*path.parts[1:])
                if bid not in staging or not rest.parts:
                    continue
                dest = staging[bid].joinpath(*rest.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(dest, member.mode & 0o700 or 0o600)
                os.utime(dest, (member.mtime, member.mtime))
        if manifest is None:
            raise TransferError("Leeres Archiv")
        result.manifest = manifest
    except BaseException:
        for stage in staging.values():
            shutil.rmtree(stage, ignore_errors=True)
        raise

    # Austauschen: erst jetzt wird Vorhandenes beiseitegelegt.
    for bid, stage in staging.items():
        root = targets[bid].root
        if root.exists() or root.is_symlink():
            backup = root.parent / f"{root.name}.vor-import-{stamp}"
            root.rename(backup)
            result.backups.append(backup)
        stage.rename(root)
        result.imported[bid] = root

    for item in keyring:
        if item.get("app") in result.imported and write_keyring(item, stamp):
            result.keyring.append(item["app"])

    _import_favorites(favs, result, targets, favorites_path, stamp)
    return result


def _import_favorites(favs, result, targets, favorites_path, stamp) -> None:
    if not favs:
        return
    keys = []
    for item in favs:
        if "key" in item and item["key"].partition(":")[0] in result.imported:
            keys.append(item["key"])
        elif item.get("browser") == "firefox" and "firefox" in result.imported:
            keys.append(f"firefox:{targets['firefox'].root / item['rel']}")
    if not keys:
        return
    path = favorites_path or favorites_mod.default_path()
    if path.exists():
        backup = path.with_name(f"{path.name}.vor-import-{stamp}")
        path.rename(backup)
        result.backups.append(backup)
    favorites_mod.save(keys, path)


def human_size(size: int) -> str:
    """Größe für Menschen, z. B. "5,8 GB" oder "89 MB"."""
    if size >= 1024**3:
        return f"{size / 1024**3:.1f} GB".replace(".", ",")
    if size >= 1024**2:
        return f"{size / 1024**2:.0f} MB"
    return f"{max(size, 0) / 1024:.0f} KB"
