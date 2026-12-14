import io
import json
import os
import tarfile
from pathlib import Path

import pytest

from browser_profiles import favorites, transfer

CHROME = Path(".config/google-chrome")
BRAVE_SNAP = Path("snap/brave/current/.config/BraveSoftware/Brave-Browser")
FIREFOX_SNAP = Path("snap/firefox/common/.mozilla/firefox")

ALL_COMMANDS = {"google-chrome-stable", "/snap/bin/brave", "/snap/bin/firefox"}


def which_for(available):
    return lambda cmd: (cmd if cmd.startswith("/") else f"/usr/bin/{cmd}") if cmd in available else None


def write(path: Path, data, mode="w"):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        data = json.dumps(data)
    path.write_text(data, encoding="utf-8") if isinstance(data, str) else path.write_bytes(data)


def make_old_pc(home: Path) -> Path:
    """Chrome mit einem Google-Profil und einem ohne, Brave als Snap, Firefox als Snap."""
    chrome = home / CHROME
    write(chrome / "Local State", {
        "profile": {
            "info_cache": {
                "Default": {"name": "privat", "user_name": "ich@example.org", "gaia_id": "123",
                            "gaia_name": "Ich", "profile_highlight_color": -16738616},
                "Profile 2": {"name": "Kunde A", "user_name": ""},
            },
            "profiles_order": ["Profile 2", "Default"],
        },
        "browser": {"enabled_labs_experiments": []},
    })
    write(chrome / "Default" / "Bookmarks", "google-lesezeichen")
    write(chrome / "Default" / "Cache" / "data_1", b"x" * 1000)
    write(chrome / "Profile 2" / "Bookmarks", "kunde-lesezeichen")
    write(chrome / "Profile 2" / "Login Data", b"verschluesselt")
    write(chrome / "Profile 2" / "Code Cache" / "js" / "a", b"cache")
    write(chrome / "Profile 2" / "Service Worker" / "CacheStorage" / "b", b"cache")
    write(chrome / "First Run", "")

    brave = home / BRAVE_SNAP
    write(brave / "Local State", {"profile": {"info_cache": {"Default": {"name": "Personal"}}}})
    write(brave / "Default" / "Bookmarks", "brave-lesezeichen")

    ff = home / FIREFOX_SNAP
    write(ff / "profiles.ini",
          "[General]\nStartWithLastProfile=1\n\n"
          "[Profile0]\nName=default\nIsRelative=1\nPath=ab12.default\nDefault=1\n\n"
          "[Profile1]\nName=Kunde B\nIsRelative=1\nPath=Profiles/cd34.kunde\n")
    write(ff / "installs.ini", "[ABCDEF]\nDefault=ab12.default\nLocked=1\n")
    write(ff / "ab12.default" / "places.sqlite", b"orte")
    write(ff / "ab12.default" / "logins.json", "{}")
    write(ff / "ab12.default" / "cache2" / "entries" / "x", b"cache")
    write(ff / "Profiles" / "cd34.kunde" / "prefs.js", "user_pref();")
    os.symlink("/nirgendwo", ff / "ab12.default" / "lock-alt")  # Links gehen nicht mit

    favorites.save(["chrome:Profile 2", f"firefox:{ff / 'Profiles' / 'cd34.kunde'}", "brave:Default"],
                   home / ".config" / "budgie-profile-launcher" / "favorites.json")
    return home


def fake_keyring(app):
    return {"label": "Chrome Safe Storage", "attributes": {"application": app}, "secret": "geheim"} if app == "chrome" else None


def do_export(home, **kw):
    plan = transfer.plan_export(home=home, which=which_for(ALL_COMMANDS), **kw)
    buf = io.BytesIO()
    manifest = transfer.export_to(buf, plan, fake_keyring,
                                  favorites_path=home / ".config" / "budgie-profile-launcher" / "favorites.json")
    return plan, manifest, buf.getvalue()


def prepare_new_pc(home: Path):
    (home / "snap" / "brave" / "current").mkdir(parents=True)
    (home / "snap" / "firefox" / "common").mkdir(parents=True)
    return transfer.import_targets(home=home, which=which_for(ALL_COMMANDS))


def do_import(data, new_home, targets, written, **kw):
    return transfer.import_from(
        io.BytesIO(data), targets, lambda entry, stamp: written.append((entry, stamp)) or True,
        favorites_path=new_home / ".config" / "budgie-profile-launcher" / "favorites.json",
        stamp="20261213-120000", **kw,
    )


def test_plan_marks_google_profiles_empty(tmp_path):
    plan = transfer.plan_export(home=make_old_pc(tmp_path), which=which_for(ALL_COMMANDS))
    by_id = {b.id: b for b in plan.browsers}
    assert list(by_id) == ["chrome", "brave", "firefox"]
    assert {p.id: p.mode for p in by_id["chrome"].profiles} == {"Default": "empty", "Profile 2": "full"}
    assert [p.mode for p in by_id["brave"].profiles] == ["full"]
    assert [p.id for p in by_id["firefox"].profiles] == ["ab12.default", "Profiles/cd34.kunde"]
    assert plan.keyring_apps == ["chrome", "brave"]  # brave ohne Eintrag: fake_keyring liefert None


def test_export_skips_caches_links_and_google_data(tmp_path):
    _, manifest, data = do_export(make_old_pc(tmp_path / "alt"))
    names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
    assert names[:3] == ["manifest.json", "keyring.json", "favorites.json"]
    assert "chrome/Profile 2/Bookmarks" in names
    assert "chrome/Default/Bookmarks" not in names  # Google-Profil leer
    assert "chrome/Default/Preferences" in names
    assert not any("Cache" in n or "cache2" in n or "lock-alt" in n for n in names)
    assert "firefox/Profiles/cd34.kunde/prefs.js" in names
    assert manifest["keyring"] == ["chrome"]


def test_round_trip_to_new_pc(tmp_path):
    old = make_old_pc(tmp_path / "alt")
    _, _, data = do_export(old)
    new = tmp_path / "neu"
    targets = prepare_new_pc(new)
    # Chrome wurde auf dem neuen PC schon einmal gestartet.
    write(new / CHROME / "Local State", {"profile": {"info_cache": {}}})
    written = []
    result = do_import(data, new, targets, written)

    assert set(result.imported) == {"chrome", "brave", "firefox"}
    assert result.backups[0] == new / ".config" / "google-chrome.vor-import-20261213-120000"
    assert (result.backups[0] / "Local State").is_file()

    chrome = new / CHROME
    state = json.loads((chrome / "Local State").read_text())
    assert state["profile"]["profiles_order"] == ["Profile 2", "Default"]
    leer = state["profile"]["info_cache"]["Default"]
    assert leer["name"] == "privat" and "user_name" not in leer and "gaia_id" not in leer
    assert (chrome / "Profile 2" / "Bookmarks").read_text() == "kunde-lesezeichen"
    assert json.loads((chrome / "Default" / "Preferences").read_text()) == {"profile": {"name": "privat"}}
    assert (new / BRAVE_SNAP / "Default" / "Bookmarks").read_text() == "brave-lesezeichen"

    ff = new / FIREFOX_SNAP
    assert (ff / "Profiles" / "cd34.kunde" / "prefs.js").is_file()
    assert "Path=Profiles/cd34.kunde" in (ff / "profiles.ini").read_text()

    assert [(e["app"], e["secret"]) for e, _ in written] == [("chrome", "geheim")]
    assert result.keyring == ["chrome"]
    favs = favorites.load(new / ".config" / "budgie-profile-launcher" / "favorites.json")
    assert favs == ["chrome:Profile 2", f"firefox:{ff / 'Profiles' / 'cd34.kunde'}", "brave:Default"]
    assert not list(new.rglob(".*.import-*"))  # keine Zwischenordner übrig
    mode = (chrome / "Profile 2" / "Login Data").stat().st_mode & 0o777
    assert mode == 0o600


def test_import_skips_missing_browsers(tmp_path):
    _, _, data = do_export(make_old_pc(tmp_path / "alt"))
    new = tmp_path / "neu"
    targets = transfer.import_targets(home=new, which=which_for({"google-chrome-stable", "/snap/bin/brave"}))
    assert set(targets) == {"chrome"}  # Brave-Snap noch nie gestartet, Firefox fehlt
    result = do_import(data, new, targets, [])
    assert set(result.imported) == {"chrome"}
    assert set(result.skipped) == {"brave", "firefox"}
    favs = favorites.load(new / ".config" / "budgie-profile-launcher" / "favorites.json")
    assert favs == ["chrome:Profile 2"]


def test_import_only_selected(tmp_path):
    _, _, data = do_export(make_old_pc(tmp_path / "alt"))
    new = tmp_path / "neu"
    written = []
    result = do_import(data, new, prepare_new_pc(new), written, only={"firefox"})
    assert set(result.imported) == {"firefox"}
    assert written == []  # Schlüssel gehört zu Chrome


def running_lock_chrome():
    return f"{os.uname().nodename}-{os.getpid()}"


def running_lock_firefox():
    return f"127.0.1.1:+{os.getpid()}"


def dead_pid():
    pid = 4_000_000  # über pid_max, gibt es nicht
    return pid


def test_lock_alive(tmp_path):
    cases = {
        "chrome-laeuft": (running_lock_chrome(), True),
        "chrome-tot": (f"{os.uname().nodename}-{dead_pid()}", False),
        "chrome-anderer-rechner": (f"anderer-pc-{os.getpid()}", False),
        "firefox-laeuft": (running_lock_firefox(), True),
        "firefox-tot": (f"127.0.1.1:+{dead_pid()}", False),
        "unbekannt": ("irgendwas", True),
    }
    for name, (target, alive) in cases.items():
        os.symlink(target, tmp_path / name)
        assert transfer.lock_alive(tmp_path / name) is alive, name
    assert transfer.lock_alive(tmp_path / "fehlt") is False


def test_stale_locks_do_not_block(tmp_path):
    old = make_old_pc(tmp_path)
    os.symlink(f"{os.uname().nodename}-{dead_pid()}", old / CHROME / "SingletonLock")
    os.symlink(f"127.0.1.1:+{dead_pid()}", old / FIREFOX_SNAP / "ab12.default" / "lock")
    plan = transfer.plan_export(home=old, which=which_for(ALL_COMMANDS))
    assert len(plan.browsers) == 3


def test_export_refuses_running_chrome(tmp_path):
    old = make_old_pc(tmp_path)
    os.symlink(running_lock_chrome(), old / CHROME / "SingletonLock")
    with pytest.raises(transfer.TransferError, match="Google Chrome läuft"):
        transfer.plan_export(home=old, which=which_for(ALL_COMMANDS))


def test_export_refuses_running_firefox(tmp_path):
    old = make_old_pc(tmp_path)
    os.symlink(running_lock_firefox(), old / FIREFOX_SNAP / "ab12.default" / "lock")
    with pytest.raises(transfer.TransferError, match="Firefox läuft"):
        transfer.plan_export(home=old, which=which_for(ALL_COMMANDS), browsers={"firefox"})


def test_import_refuses_running_target_and_changes_nothing(tmp_path):
    _, _, data = do_export(make_old_pc(tmp_path / "alt"))
    new = tmp_path / "neu"
    targets = prepare_new_pc(new)
    write(new / CHROME / "Local State", "{}")
    os.symlink(running_lock_chrome(), new / CHROME / "SingletonLock")
    with pytest.raises(transfer.TransferError, match="läuft auf diesem PC"):
        do_import(data, new, targets, [])
    assert (new / CHROME / "Local State").read_text() == "{}"
    assert not list(new.rglob(".*.import-*"))


def test_broken_archive_leaves_existing_config(tmp_path):
    _, _, data = do_export(make_old_pc(tmp_path / "alt"))
    new = tmp_path / "neu"
    targets = prepare_new_pc(new)
    write(new / CHROME / "Local State", "{}")
    with pytest.raises(tarfile.TarError):
        do_import(data[: len(data) // 2], new, targets, [])
    assert (new / CHROME / "Local State").read_text() == "{}"
    assert not list(new.rglob(".*.import-*"))
    assert not (new / ".config" / "google-chrome.vor-import-20261213-120000").exists()


def test_rejects_foreign_archive_and_path_tricks(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("../boese")
        tar.addfile(info, io.BytesIO(b""))
    with pytest.raises(transfer.TransferError):
        transfer.import_from(io.BytesIO(buf.getvalue()), {}, lambda e, s: None, stamp="x")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("irgendwas.txt")
        tar.addfile(info, io.BytesIO(b""))
    with pytest.raises(transfer.TransferError, match="Kein Export"):
        transfer.import_from(io.BytesIO(buf.getvalue()), {}, lambda e, s: None, stamp="x")


def test_read_manifest(tmp_path):
    _, manifest, data = do_export(make_old_pc(tmp_path))
    assert transfer.read_manifest(io.BytesIO(data)) == manifest


def test_human_size():
    assert transfer.human_size(6_227_702_579) == "5,8 GB"
    assert transfer.human_size(93_323_264) == "89 MB"
    assert transfer.human_size(2048) == "2 KB"


def test_umzug_keeps_favorites_under_home(tmp_path, monkeypatch):
    # Fehler vom 13.12.2026: Ein Testimport mit --home schrieb die echten Favoriten.
    from types import SimpleNamespace

    from browser_profiles import umzug

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "echtes-home" / ".config"))
    args = SimpleNamespace(home=tmp_path / "test")
    assert umzug._favorites_path(args) == tmp_path / "test" / ".config" / "budgie-profile-launcher" / "favorites.json"
    assert umzug._favorites_path(SimpleNamespace(home=None)) is None


def test_google_profiles_full_on_request(tmp_path):
    old = make_old_pc(tmp_path / "alt")
    plan, manifest, data = do_export(old, google_full=True)
    chrome = next(b for b in plan.browsers if b.id == "chrome")
    assert {p.id: p.mode for p in chrome.profiles} == {"Default": "full", "Profile 2": "full"}
    assert manifest["keyring"] == ["chrome"]
    names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
    assert "chrome/Default/Bookmarks" in names
    assert "chrome/Default/Preferences" not in names  # keine erzeugten, das Original fehlt hier

    new = tmp_path / "neu"
    result = do_import(data, new, prepare_new_pc(new), [])
    state = json.loads((new / CHROME / "Local State").read_text())
    google = state["profile"]["info_cache"]["Default"]
    assert google["user_name"] == "ich@example.org" and google["gaia_id"] == "123"  # bleibt angemeldet
    assert (new / CHROME / "Default" / "Bookmarks").read_text() == "google-lesezeichen"
    assert result.manifest["browsers"][0]["profiles"][1]["mode"] == "full"


def test_import_reports_empty_chrome_profiles(tmp_path):
    from browser_profiles import umzug

    _, manifest, _ = do_export(make_old_pc(tmp_path))
    assert umzug._empty_chrome_profiles(manifest) == 1
    _, manifest_full, _ = do_export(make_old_pc(tmp_path / "zwei"), google_full=True)
    assert umzug._empty_chrome_profiles(manifest_full) == 0
