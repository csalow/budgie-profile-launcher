import json
from pathlib import Path

import pytest

from browser_profiles import discover_profiles
from browser_profiles.chromium import BRAVE, CHROME, color_from_skia, display_name, read_profiles


def fake_which(available):
    return lambda cmd: f"/usr/bin/{cmd}" if cmd in available else None


def write_chrome(home: Path, info_cache: dict, order=None, make_dirs=True):
    config = home / ".config" / "google-chrome"
    config.mkdir(parents=True)
    profile = {"info_cache": info_cache}
    if order is not None:
        profile["profiles_order"] = order
    (config / "Local State").write_text(json.dumps({"profile": profile}), encoding="utf-8")
    if make_dirs:
        for name in info_cache:
            (config / name).mkdir()
    return config


@pytest.fixture
def which():
    return fake_which({"google-chrome-stable"})


def test_reads_profiles_in_chrome_order(tmp_path, which):
    write_chrome(
        tmp_path,
        {
            "Default": {"name": "Privat", "user_name": "christian@example.org"},
            "Profile 1": {"name": "Arbeit", "user_name": "anna@example.org"},
            "Profile 3": {"name": "Kunde A"},
        },
        order=["Profile 1", "Default", "Profile 3"],
    )
    profiles = read_profiles(CHROME, home=tmp_path, which=which)
    assert [p.name for p in profiles] == ["Arbeit", "Privat", "Kunde A"]
    assert profiles[0].account == "anna@example.org"
    assert profiles[2].account is None
    assert profiles[0].argv == ("/usr/bin/google-chrome-stable", "--profile-directory=Profile 1")


def test_without_order_sorts_by_name(tmp_path, which):
    write_chrome(tmp_path, {"Profile 2": {"name": "zeta"}, "Profile 1": {"name": "Alpha"}})
    assert [p.name for p in read_profiles(CHROME, home=tmp_path, which=which)] == ["Alpha", "zeta"]


def test_skips_missing_dirs_and_hidden_profiles(tmp_path, which):
    config = write_chrome(
        tmp_path,
        {
            "Default": {"name": "Da"},
            "Profile 5": {"name": "Gelöscht"},
            "Profile 6": {"name": "Gast", "is_ephemeral": True},
            "Profile 7": {"name": "Versteckt", "is_omitted_from_profile_list": True},
        },
        make_dirs=False,
    )
    for name in ("Default", "Profile 6", "Profile 7"):
        (config / name).mkdir()
    assert [p.name for p in read_profiles(CHROME, home=tmp_path, which=which)] == ["Da"]


def test_avatar_only_when_file_exists(tmp_path, which):
    config = write_chrome(
        tmp_path,
        {
            "Default": {"name": "Mit Bild", "gaia_picture_file_name": "Google Profile Picture.png"},
            "Profile 1": {"name": "Ohne Bild", "gaia_picture_file_name": "fehlt.png"},
        },
    )
    (config / "Default" / "Google Profile Picture.png").write_bytes(b"png")
    by_name = {p.name: p for p in read_profiles(CHROME, home=tmp_path, which=which)}
    assert by_name["Mit Bild"].avatar_path == config / "Default" / "Google Profile Picture.png"
    assert by_name["Ohne Bild"].avatar_path is None


def test_avatar_prefers_account_image(tmp_path, which):
    config = write_chrome(
        tmp_path,
        {
            "Profile 1": {
                "name": "Arbeit", "gaia_id": "111", "gaia_picture_file_name": "Google Profile Picture.png",
            },
            "Profile 2": {
                "name": "ohne Kontobild", "gaia_id": "222", "gaia_picture_file_name": "Google Profile Picture.png",
            },
            "Profile 3": {"name": "fremde ID", "gaia_id": "../../x"},
        },
    )
    for name in ("Profile 1", "Profile 2"):
        (config / name / "Google Profile Picture.png").write_bytes(b"alt")
    images = config / "Profile 1" / "Accounts" / "Avatar Images"
    images.mkdir(parents=True)
    (images / "111").write_bytes(b"logo")
    by_name = {p.name: p for p in read_profiles(CHROME, home=tmp_path, which=which)}
    assert by_name["Arbeit"].avatar_path == images / "111"
    assert by_name["ohne Kontobild"].avatar_path == config / "Profile 2" / "Google Profile Picture.png"
    assert by_name["fremde ID"].avatar_path is None


def test_no_chrome_installed(tmp_path):
    write_chrome(tmp_path, {"Default": {"name": "x"}})
    assert read_profiles(CHROME, home=tmp_path, which=fake_which(set())) == []


def test_no_config(tmp_path, which):
    assert read_profiles(CHROME, home=tmp_path, which=which) == []


@pytest.mark.parametrize("content", ["", "{kaputt", "[]", '{"profile": 3}', '{"profile": {"info_cache": []}}'])
def test_broken_local_state(tmp_path, which, content):
    config = tmp_path / ".config" / "google-chrome"
    config.mkdir(parents=True)
    (config / "Local State").write_text(content, encoding="utf-8")
    assert read_profiles(CHROME, home=tmp_path, which=which) == []


def test_display_name_prefers_google_name_for_default_names():
    assert display_name("Default", {"name": "Person 1", "is_using_default_name": True, "gaia_given_name": "Christian"}) == "Christian"
    assert display_name("Default", {"name": "Arbeit", "is_using_default_name": False, "gaia_given_name": "Christian"}) == "Arbeit"
    assert display_name("Profile 4", {}) == "Profile 4"


def test_color_from_skia():
    assert color_from_skia(-16738616) == "#0096c8"
    assert color_from_skia(None) is None
    assert color_from_skia(True) is None


def test_search_matches_name_account_and_browser(tmp_path, which):
    write_chrome(tmp_path, {"Default": {"name": "Arbeit", "user_name": "anna@example.org"}})
    profile = discover_profiles(home=tmp_path, which=which)[0]
    assert profile.matches("")
    assert profile.matches("ARBEIT")
    assert profile.matches("anna chrome")
    assert not profile.matches("brave")


# Brave


def write_local_state(config: Path, info_cache: dict):
    config.mkdir(parents=True)
    (config / "Local State").write_text(
        json.dumps({"profile": {"info_cache": info_cache}}), encoding="utf-8"
    )
    for name in info_cache:
        (config / name).mkdir()


BRAVE_DEB = Path(".config/BraveSoftware/Brave-Browser")
BRAVE_SNAP = Path("snap/brave/current/.config/BraveSoftware/Brave-Browser")
BRAVE_FLATPAK = Path(".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser")


def test_brave_deb(tmp_path):
    write_local_state(tmp_path / BRAVE_DEB, {"Default": {"name": "Privat"}})
    profiles = read_profiles(BRAVE, home=tmp_path, which=fake_which({"brave-browser"}))
    assert [(p.browser_id, p.browser_name, p.name) for p in profiles] == [("brave", "Brave", "Privat")]
    assert profiles[0].argv == ("/usr/bin/brave-browser", "--profile-directory=Default")
    assert profiles[0].browser_icon == "brave-browser"


def test_brave_snap(tmp_path):
    write_local_state(tmp_path / BRAVE_SNAP, {"Profile 1": {"name": "Snap"}})
    which = lambda cmd: cmd if cmd == "/snap/bin/brave" else None
    profiles = read_profiles(BRAVE, home=tmp_path, which=which)
    assert profiles[0].argv == ("/snap/bin/brave", "--profile-directory=Profile 1")


def test_brave_flatpak(tmp_path):
    write_local_state(tmp_path / BRAVE_FLATPAK, {"Default": {"name": "Flatpak"}})
    profiles = read_profiles(BRAVE, home=tmp_path, which=fake_which({"flatpak"}))
    assert profiles[0].argv == (
        "/usr/bin/flatpak", "run", "com.brave.Browser", "--profile-directory=Default",
    )


def test_brave_config_without_matching_command(tmp_path):
    # Reste einer deb-Konfiguration, installiert ist nur der Snap ohne eigene Profile.
    write_local_state(tmp_path / BRAVE_DEB, {"Default": {"name": "Alt"}})
    which = lambda cmd: cmd if cmd == "/snap/bin/brave" else None
    assert read_profiles(BRAVE, home=tmp_path, which=which) == []


def test_brave_dir_without_local_state_is_ignored(tmp_path):
    # So auf einem Testrechner: Claude Code legt NativeMessagingHosts an, Brave fehlt.
    (tmp_path / BRAVE_DEB / "NativeMessagingHosts").mkdir(parents=True)
    assert read_profiles(BRAVE, home=tmp_path, which=fake_which({"brave-browser"})) == []


def test_discover_lists_chrome_before_brave(tmp_path):
    write_chrome(tmp_path, {"Default": {"name": "Chrome-Profil"}})
    write_local_state(tmp_path / BRAVE_DEB, {"Default": {"name": "Brave-Profil"}})
    which = fake_which({"google-chrome-stable", "brave-browser"})
    profiles = discover_profiles(home=tmp_path, which=which)
    assert [p.browser_id for p in profiles] == ["chrome", "brave"]
    assert [p for p in profiles if p.matches("brave")] == [profiles[1]]
