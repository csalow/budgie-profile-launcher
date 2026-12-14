"""Befehle --export und --import: Rückfragen, Ausgabe, Fehlermeldungen.

Die eigentliche Arbeit machen transfer.py (Archiv), crypt.py (age) und
keyring_store.py (Schlüsselbund).
"""

from __future__ import annotations

import tarfile
from pathlib import Path

from . import crypt, keyring_store, transfer

MODE_TEXT = {"full": "vollständig", "empty": "leer, per Google-Konto synchronisieren"}


def _empty_chrome_profiles(manifest: dict) -> int:
    return sum(
        1 for b in manifest.get("browsers", []) if b["id"] == "chrome"
        for p in b.get("profiles", []) if p["mode"] == "empty"
    )


def _confirm(question: str, yes: bool) -> bool:
    if yes:
        return True
    try:
        return input(f"{question} [j/N] ").strip().lower() in ("j", "ja", "y", "yes")
    except EOFError:
        return False


def _browsers(arg: str | None) -> set[str] | None:
    if not arg:
        return None
    chosen = {b.strip() for b in arg.split(",") if b.strip()}
    unknown = chosen - {"chrome", "brave", "firefox"}
    if unknown:
        raise transfer.TransferError(f"Unbekannter Browser: {', '.join(sorted(unknown))} (chrome, brave, firefox)")
    return chosen


def _print_manifest(manifest: dict) -> None:
    print(f"Export vom {manifest.get('created', '?')}")
    for b in manifest.get("browsers", []):
        print(f"  {b['name']} ({b['kind']}, {transfer.human_size(b.get('size', 0))})")
        for p in b.get("profiles", []):
            print(f"    {p['name']}: {MODE_TEXT.get(p['mode'], p['mode'])}")
    keyring = manifest.get("keyring") or []
    print(f"  Schlüsselbund: {', '.join(keyring) if keyring else 'keine Einträge'}")
    print(f"  Favoriten: {manifest.get('favorites', 0)}")


def _favorites_path(args) -> Path | None:
    """Mit --home gehören auch die Favoriten dorthin, nie in das echte Home."""
    if args.home is None:
        return None
    return args.home.expanduser() / ".config" / "budgie-profile-launcher" / "favorites.json"


def export(args) -> int:
    target: Path = args.export.expanduser()
    if target.exists():
        raise transfer.TransferError(f"{target} gibt es schon; bitte anderen Namen wählen")
    plan = transfer.plan_export(
        home=args.home, browsers=_browsers(args.browser), keyring_available=keyring_store.available,
        google_full=args.mit_google_konten,
    )
    if not plan.browsers:
        print("Keine Browserprofile gefunden.")
        return 1
    print("Exportiert wird:")
    for b in plan.browsers:
        print(f"  {b.name} ({b.kind}, {b.root}, {transfer.human_size(b.size)})")
        for p in b.profiles:
            print(f"    {p.name}: {MODE_TEXT[p.mode]}")
    print(f"  Schlüsselbund: {', '.join(plan.keyring_apps) or 'keine Einträge'}")
    chrome_full = any(b.id == "chrome" and any(p.mode == "full" for p in b.profiles) for b in plan.browsers)
    if chrome_full and "chrome" not in plan.keyring_apps:
        print("Achtung: Kein Chrome-Schlüssel im Schlüsselbund gefunden. Passwörter und Anmeldungen")
        print("der Chrome-Profile werden auf dem neuen PC nicht lesbar sein.")
    if args.mit_google_konten:
        print("Google-Konten: Die Profile bleiben angemeldet; Google kann bei einzelnen Konten auf dem")
        print("neuen PC einmal nach Passwort oder Handy fragen.")
    print(f"Ziel: {target} (verschlüsselt mit age, Größe vor Kompression etwa {transfer.human_size(plan.size)})")
    if not _confirm("Exportieren?", args.ja):
        print("Abgebrochen.")
        return 1
    print("age fragt jetzt zweimal nach der Passphrase.")
    print("Nur Enter: age erzeugt selbst eine Passphrase und zeigt sie einmal an. Unbedingt notieren,")
    print("ohne sie lässt sich das Archiv nicht mehr öffnen. Abbrechen mit Strg+C.")
    with crypt.encrypt_to(target) as stream:
        transfer.export_to(stream, plan, keyring_store.read, favorites_path=_favorites_path(args))
    print(f"Fertig: {target}")
    return 0


def import_(args) -> int:
    source: Path = args.import_.expanduser()
    if args.list:
        with crypt.decrypt_from(source) as stream:
            _print_manifest(transfer.read_manifest(stream))
        return 0
    targets = transfer.import_targets(home=args.home)
    print("Zielordner auf diesem PC:")
    for t in targets.values():
        note = " (vorhanden, wird gesichert und ersetzt)" if t.root.exists() else ""
        print(f"  {t.browser_id}: {t.root}{note}")
    if not targets:
        print("  keine: Chrome, Brave oder Firefox installieren und einmal starten.")
        return 1
    if not _confirm("Importieren?", args.ja):
        print("Abgebrochen.")
        return 1
    write_keyring = keyring_store.write
    if args.home is not None and args.home.expanduser().resolve() != Path.home().resolve():
        # Der Schlüsselbund gehört zum echten Home; ein Testimport darf ihn nicht ändern.
        print("Hinweis: --home ist ein anderes Verzeichnis, der Schlüsselbund bleibt unverändert.")
        write_keyring = lambda entry, stamp: False  # noqa: E731
    print("age fragt jetzt nach der Passphrase.")
    with crypt.decrypt_from(source) as stream:
        result = transfer.import_from(
            stream, targets, write_keyring, favorites_path=_favorites_path(args),
            only=_browsers(args.browser),
        )
    for bid, root in result.imported.items():
        print(f"Importiert: {bid} nach {root}")
    for bid, why in result.skipped.items():
        print(f"Übersprungen: {bid} ({why})")
    for backup in result.backups:
        print(f"Gesichert: {backup}")
    if result.keyring:
        print(f"Schlüsselbund: {', '.join(result.keyring)} übernommen")
    empty = _empty_chrome_profiles(result.manifest)
    if "chrome" in result.imported and empty:
        print(f"{empty} Chrome-Profile mit Google-Konto sind leer: im Profil anmelden und Synchronisation einschalten.")
    elif "chrome" in result.imported:
        print("Chrome-Profile mit Google-Konto sollten angemeldet sein; Google fragt eventuell einmal nach.")
    return 0


def run(args) -> int:
    try:
        return export(args) if args.export is not None else import_(args)
    except (transfer.TransferError, crypt.CryptError) as exc:
        print(f"Fehler: {exc}")
    except tarfile.TarError:
        print("Fehler: Archiv nicht lesbar (falsche Passphrase oder beschädigte Datei)")
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
    return 1
