"""Gefundene Profile im Terminal ausgeben, ohne Panel.

Aufruf aus dem Verzeichnis plugin/:
    python3 -m browser_profiles
    python3 -m browser_profiles --home /pfad/zu/testdaten
    python3 -m browser_profiles --create "Kunde A"   # Firefox-Profil anlegen
    python3 -m browser_profiles --export ~/profile.age          # Umzug: exportieren
    python3 -m browser_profiles --import ~/profile.age --list   # Inhalt zeigen
    python3 -m browser_profiles --import ~/profile.age          # importieren
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
from pathlib import Path

from . import discover_profiles, firefox, transfer


def main() -> int:
    parser = argparse.ArgumentParser(description="Browserprofile auflisten")
    parser.add_argument("--home", type=Path, default=None, help="anderes Home-Verzeichnis")
    parser.add_argument("--create", metavar="NAME", help="neues Firefox-Profil anlegen")
    parser.add_argument("--export", metavar="DATEI", type=Path, help="Profile verschlüsselt exportieren")
    parser.add_argument("--import", dest="import_", metavar="DATEI", type=Path, help="Export importieren")
    parser.add_argument("--list", action="store_true", help="mit --import: nur Inhalt zeigen")
    parser.add_argument("--browser", metavar="LISTE", help="nur diese Browser, z. B. chrome,firefox")
    parser.add_argument("--ja", action="store_true", help="ohne Rückfrage")
    parser.add_argument(
        "--mit-google-konten", action="store_true",
        help="mit --export: Chrome-Profile mit Google-Konto vollständig, sie bleiben angemeldet",
    )
    args = parser.parse_args()

    if args.create is not None:
        return create(args.home, args.create)
    if args.export is not None or args.import_ is not None:
        from .umzug import run

        return run(args)

    profiles = discover_profiles(home=args.home)
    if not profiles:
        print("Keine Profile gefunden.")
        return 1
    for p in profiles:
        account = f" <{p.account}>" if p.account else ""
        avatar = " [Bild]" if p.avatar_path else ""
        color = f" {p.color}" if p.color else ""
        print(f"{p.browser_name}: {p.name}{account}{avatar}{color}")
        print(f"    {shlex.join(p.argv)}")
    return 0


def create(home: Path | None, name: str) -> int:
    install = firefox.find_install(home)
    if install is None:
        print("Kein Firefox mit profiles.ini gefunden.")
        return 1
    try:
        plan = firefox.plan_create(install, name)
    except firefox.CreateError as exc:
        print(exc)
        return 1
    print(f"$ {shlex.join(plan.argv)}")
    # Der Exit-Code von -CreateProfile ist nicht verlässlich; maßgeblich ist profiles.ini.
    subprocess.run(plan.argv, check=False)
    if not firefox.finish_create(plan):
        print("Anlegen fehlgeschlagen.")
        return 1
    print(f"Angelegt: {plan.name} in {plan.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
