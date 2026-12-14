import json

import pytest

from browser_profiles import favorites
from browser_profiles.model import Profile


def make(browser_id, profile_id, name=None):
    return Profile(
        browser_id=browser_id,
        browser_name=browser_id.title(),
        browser_icon=browser_id,
        profile_id=profile_id,
        name=name or profile_id,
        account=None,
        avatar_path=None,
        color=None,
        argv=(f"/usr/bin/{browser_id}", profile_id),
    )


CHROME_A = make("chrome", "Default", "Privat")
CHROME_B = make("chrome", "Profile 1", "Arbeit")
BRAVE = make("brave", "Default", "Personal")
FIREFOX = make("firefox", "/home/x/.mozilla/firefox/ab.default", "default")
ALL = [CHROME_A, CHROME_B, BRAVE, FIREFOX]


@pytest.fixture
def path(tmp_path):
    return tmp_path / "cfg" / "favorites.json"


def test_key_separates_browsers():
    assert favorites.key(CHROME_A) == "chrome:Default"
    assert favorites.key(BRAVE) == "brave:Default"


def test_missing_file_means_no_favorites(path):
    assert favorites.load(path) == []


@pytest.mark.parametrize("content", ["", "{kaputt", "[]", '{"favorites": 3}', '{"favorites": [1, null]}'])
def test_broken_file_means_no_favorites(path, content):
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    assert favorites.load(path) == []


def test_toggle_pins_and_unpins(path):
    assert favorites.toggle(BRAVE, path) is True
    assert favorites.toggle(CHROME_B, path) is True
    assert favorites.load(path) == ["brave:Default", "chrome:Profile 1"]
    assert favorites.toggle(BRAVE, path) is False
    assert favorites.load(path) == ["chrome:Profile 1"]


def test_saved_file_is_readable_json(path):
    favorites.save(["firefox:/pfad/mit ümlaut"], path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"favorites": ["firefox:/pfad/mit ümlaut"]}
    assert [p.name for p in path.parent.iterdir()] == ["favorites.json"]


def test_load_drops_duplicates(path):
    favorites.save(["brave:Default", "brave:Default", "chrome:Default"], path)
    assert favorites.load(path) == ["brave:Default", "chrome:Default"]


def test_default_path_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert favorites.default_path() == tmp_path / "budgie-profile-launcher" / "favorites.json"


def test_arrange_puts_favorites_first_in_pin_order():
    result = favorites.arrange(ALL, ["firefox:/home/x/.mozilla/firefox/ab.default", "chrome:Profile 1"])
    assert [(fav, p.name) for fav, p in result] == [
        (True, "default"),
        (True, "Arbeit"),
        (False, "Privat"),
        (False, "Personal"),
    ]


def test_arrange_ignores_unknown_favorites():
    result = favorites.arrange(ALL, ["vivaldi:Default", "brave:Default"])
    assert [(fav, p.name) for fav, p in result][0] == (True, "Personal")
    assert sum(fav for fav, _ in result) == 1
    assert len(result) == len(ALL)


def test_arrange_without_favorites_keeps_order():
    assert [p for _, p in favorites.arrange(ALL, [])] == ALL
