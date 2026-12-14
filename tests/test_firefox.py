import json
import sqlite3
from pathlib import Path

import pytest

from browser_profiles import discover_profiles, firefox
from browser_profiles.firefox import (
    CreateError,
    color_from_css,
    finish_create,
    find_install,
    plan_create,
    read_profiles,
    rename_in_ini,
)

SNAP_ROOT = Path("snap/firefox/common/.mozilla/firefox")


def fake_which(available):
    return lambda cmd: (cmd if cmd.startswith("/") else f"/usr/bin/{cmd}") if cmd in available else None


@pytest.fixture
def which():
    return fake_which({"/snap/bin/firefox", "firefox"})


def write_firefox(home: Path, ini: str, dirs=(), rel=SNAP_ROOT) -> Path:
    root = home / rel
    root.mkdir(parents=True)
    (root / "profiles.ini").write_text(ini, encoding="utf-8")
    for d in dirs:
        (root / d).mkdir()
    return root


BASIC_INI = """\
[Profile1]
Name=Arbeit
IsRelative=1
Path=b2.arbeit

[Profile0]
Name=default
IsRelative=1
Path=a1.default
Default=1

[General]
StartWithLastProfile=1
Version=2

[Install4F96D1932A9F858E]
Default=a1.default
Locked=1
"""


def test_reads_profiles_in_ini_order(tmp_path, which):
    root = write_firefox(tmp_path, BASIC_INI, dirs=("a1.default", "b2.arbeit"))
    profiles = read_profiles(home=tmp_path, which=which)
    assert [p.name for p in profiles] == ["default", "Arbeit"]
    assert profiles[0].browser_name == "Firefox"
    assert profiles[0].argv == ("/snap/bin/firefox", "--profile", str(root / "a1.default"))
    assert profiles[0].account is None


def test_skips_missing_dirs_and_duplicates(tmp_path, which):
    root = write_firefox(
        tmp_path,
        BASIC_INI + "\n[Profile2]\nName=Doppelt\nIsRelative=0\nPath={abs}\n",
        dirs=("a1.default",),
    )
    ini = (root / "profiles.ini").read_text().replace("{abs}", str(root / "a1.default"))
    (root / "profiles.ini").write_text(ini)
    assert [p.name for p in read_profiles(home=tmp_path, which=which)] == ["default"]


def test_absolute_path(tmp_path, which):
    elsewhere = tmp_path / "irgendwo" / "profil"
    elsewhere.mkdir(parents=True)
    write_firefox(tmp_path, f"[Profile0]\nName=Extern\nIsRelative=0\nPath={elsewhere}\n")
    profiles = read_profiles(home=tmp_path, which=which)
    assert profiles[0].argv[-1] == str(elsewhere)


def test_account_from_signed_in_user(tmp_path, which):
    root = write_firefox(tmp_path, BASIC_INI, dirs=("a1.default", "b2.arbeit"))
    (root / "b2.arbeit" / "signedInUser.json").write_text(
        json.dumps({"version": 1, "accountData": {"email": "anna@example.org"}})
    )
    (root / "a1.default" / "signedInUser.json").write_text("{kaputt")
    by_name = {p.name: p for p in read_profiles(home=tmp_path, which=which)}
    assert by_name["Arbeit"].account == "anna@example.org"
    assert by_name["default"].account is None


def write_group(root: Path, store_id: str, rows):
    groups = root / "Profile Groups"
    groups.mkdir()
    conn = sqlite3.connect(groups / f"{store_id}.sqlite")
    conn.execute(
        'CREATE TABLE "Profiles" (id INTEGER NOT NULL, path TEXT NOT NULL UNIQUE, name TEXT NOT NULL,'
        " avatar TEXT NOT NULL, themeId TEXT NOT NULL, themeFg TEXT NOT NULL, themeBg TEXT NOT NULL,"
        " PRIMARY KEY(id))"
    )
    conn.executemany(
        "INSERT INTO Profiles VALUES (NULL, ?, ?, 'star', 'default', 'rgb(0,0,0)', ?)", rows
    )
    conn.commit()
    conn.close()


def test_profile_groups_override_name_and_color(tmp_path, which):
    root = write_firefox(
        tmp_path,
        "[Profile0]\nName=Original profile\nIsRelative=1\nPath=a1.default\nStoreID=21c533c4\nShowSelector=0\n"
        "[Profile1]\nName=k9.Kunde A\nIsRelative=1\nPath=k9.Kunde A\nStoreID=21c533c4\nShowSelector=0\n",
        dirs=("a1.default", "k9.Kunde A"),
    )
    write_group(
        root,
        "21c533c4",
        [("a1.default", "Privat", "rgb(0,150,200)"), ("k9.Kunde A", "Kunde A", "kaputt")],
    )
    profiles = read_profiles(home=tmp_path, which=which)
    assert [(p.name, p.color) for p in profiles] == [("Privat", "#0096c8"), ("Kunde A", None)]


def test_broken_group_db_falls_back_to_ini(tmp_path, which):
    root = write_firefox(
        tmp_path,
        "[Profile0]\nName=default\nIsRelative=1\nPath=a1.default\nStoreID=abc\n",
        dirs=("a1.default",),
    )
    (root / "Profile Groups").mkdir()
    (root / "Profile Groups" / "abc.sqlite").write_bytes(b"keine Datenbank")
    assert [p.name for p in read_profiles(home=tmp_path, which=which)] == ["default"]


@pytest.mark.parametrize("content", ["", "[kaputt", "Name=ohne Abschnitt\n", "\xff"])
def test_broken_ini(tmp_path, which, content):
    write_firefox(tmp_path, content)
    assert read_profiles(home=tmp_path, which=which) == []


def test_install_selection(tmp_path):
    write_firefox(tmp_path, BASIC_INI, rel=Path(".mozilla/firefox"))
    assert find_install(tmp_path, fake_which(set())) is None
    install = find_install(tmp_path, fake_which({"firefox"}))
    assert install.kind == "classic"
    assert install.command == ("/usr/bin/firefox",)

    write_firefox(tmp_path, BASIC_INI)
    assert find_install(tmp_path, fake_which({"/snap/bin/firefox", "firefox"})).kind == "snap"
    # Snap-Verzeichnis ohne Snap: weiter zum klassischen Firefox.
    assert find_install(tmp_path, fake_which({"firefox"})).kind == "classic"


def test_flatpak_command(tmp_path):
    write_firefox(tmp_path, BASIC_INI, rel=Path(".var/app/org.mozilla.firefox/.mozilla/firefox"))
    install = find_install(tmp_path, fake_which({"flatpak"}))
    assert install.command == ("/usr/bin/flatpak", "run", "org.mozilla.firefox")


def test_color_from_css():
    assert color_from_css("rgb(0,150,200)") == "#0096c8"
    assert color_from_css("rgba(0, 150, 200, 0.5)") == "#0096c8"
    assert color_from_css("#0096C8") == "#0096c8"
    assert color_from_css("rgb(300,0,0)") is None
    assert color_from_css(None) is None


def test_firefox_after_chrome_in_discovery(tmp_path, which):
    write_firefox(tmp_path, BASIC_INI, dirs=("a1.default",))
    profiles = discover_profiles(home=tmp_path, which=which)
    assert [p.browser_id for p in profiles] == ["firefox"]
    assert profiles[0].matches("firefox default")


# Anlegen


@pytest.fixture
def install(tmp_path, which):
    write_firefox(tmp_path, BASIC_INI, dirs=("a1.default", "b2.arbeit"))
    return find_install(tmp_path, which)


def test_plan_without_spaces_uses_name_directly(install):
    plan = plan_create(install, "  Kunde_B ")
    assert plan.name == plan.create_name == "Kunde_B"
    assert plan.path.parent == install.root
    assert plan.path.name.endswith(".Kunde_B")
    assert plan.argv == ("/snap/bin/firefox", "--headless", "-CreateProfile", f"Kunde_B {plan.path}")


def test_plan_with_spaces_uses_placeholder(install):
    plan = plan_create(install, "Kunde A / Test")
    assert " " not in plan.create_name
    assert " " not in plan.path.name
    assert plan.argv[-1].split(" ", 1) == [plan.create_name, str(plan.path)]


@pytest.mark.parametrize("name", ["", "   ", "a\nb", "[x]", "x" * 101, "ARBEIT", "default"])
def test_plan_rejects(install, name):
    with pytest.raises(CreateError):
        plan_create(install, name)


def simulate_create_profile(plan, relative=True):
    """Was firefox -CreateProfile "<name> <pfad>" in profiles.ini schreibt.

    Firefox 154 trägt einen Pfad unter der Profilwurzel relativ ein, auch
    wenn er absolut übergeben wurde.
    """
    plan.path.mkdir()
    ini = plan.install.root / "profiles.ini"
    path = plan.path.name if relative else plan.path
    ini.write_text(
        ini.read_text()
        + f"\n[Profile2]\nName={plan.create_name}\nIsRelative={int(relative)}\nPath={path}\n\n"
    )


@pytest.mark.parametrize("relative", [True, False])
def test_finish_create_renames_placeholder(install, which, tmp_path, relative):
    plan = plan_create(install, "Kunde A")
    simulate_create_profile(plan, relative=relative)
    before = (install.root / "profiles.ini").read_text()
    assert finish_create(plan)
    after = (install.root / "profiles.ini").read_text()
    assert after == before.replace(f"Name={plan.create_name}\n", "Name=Kunde A\n")
    assert "Kunde A" in [p.name for p in read_profiles(home=tmp_path, which=which)]


def test_finish_create_without_rename(install):
    plan = plan_create(install, "KundeB")
    simulate_create_profile(plan)
    before = (install.root / "profiles.ini").read_text()
    assert finish_create(plan)
    assert (install.root / "profiles.ini").read_text() == before


def test_finish_create_fails_when_firefox_did_nothing(install):
    assert not finish_create(plan_create(install, "Kunde A"))


def test_rename_touches_only_matching_section(tmp_path):
    root = tmp_path
    text = (
        "[Profile0]\r\nName=tmp\r\nIsRelative=1\r\nPath=x.other\r\n"
        "[Profile1]\r\nName=tmp\r\nIsRelative=1\r\nPath=y.neu\r\n"
    )
    new, found = rename_in_ini(text, root, root / "y.neu", "tmp", "Neu Name")
    assert found == "Neu Name"
    assert new == text.replace("Name=tmp\r\nIsRelative=1\r\nPath=y.neu", "Name=Neu Name\r\nIsRelative=1\r\nPath=y.neu")


def test_rename_refuses_foreign_name(tmp_path):
    text = "[Profile0]\nName=Fremd\nIsRelative=1\nPath=y.neu\n"
    assert rename_in_ini(text, tmp_path, tmp_path / "y.neu", "tmp", "Neu") == (text, "Fremd")
