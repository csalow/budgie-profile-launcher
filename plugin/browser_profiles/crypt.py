"""Exportarchiv mit age verschlüsseln und entschlüsseln.

age fragt die Passphrase selbst im Terminal ab (über /dev/tty); sie steht
nie in der Befehlszeile, in einer Umgebungsvariable oder im Log. Ohne
Terminal bricht age ab, ein Export im Hintergrund ist daher nicht möglich.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import IO, Iterator


class CryptError(RuntimeError):
    """age fehlt oder ist gescheitert; die Meldung ist für Menschen."""


def _age() -> str:
    path = shutil.which("age")
    if not path:
        raise CryptError("age ist nicht installiert: sudo apt install age")
    return path


@contextlib.contextmanager
def encrypt_to(path: Path) -> Iterator[IO[bytes]]:
    """Schreibstrom, der verschlüsselt in path landet (Rechte 600).

    age schreibt zuerst in eine versteckte Datei daneben; erst bei Erfolg
    wird sie umbenannt, ein Abbruch hinterlässt keine halbe Datei.
    """
    age = _age()
    tmp = path.with_name(f".{path.name}.unfertig")
    old_umask = os.umask(0o077)
    try:
        proc = subprocess.Popen([age, "--passphrase", "--output", str(tmp)], stdin=subprocess.PIPE)
    finally:
        os.umask(old_umask)
    ok = False
    try:
        yield proc.stdin
        ok = True
    finally:
        with contextlib.suppress(BrokenPipeError):
            proc.stdin.close()
        code = proc.wait()
        if not ok or code != 0:
            tmp.unlink(missing_ok=True)
            if ok:
                raise CryptError(f"age ist mit Fehler {code} beendet; nichts geschrieben")
    os.chmod(tmp, 0o600)
    tmp.rename(path)


@contextlib.contextmanager
def decrypt_from(path: Path) -> Iterator[IO[bytes]]:
    """Lesestrom mit dem entschlüsselten Inhalt von path."""
    age = _age()
    if not path.is_file():
        raise CryptError(f"{path} gibt es nicht")
    proc = subprocess.Popen([age, "--decrypt", str(path)], stdout=subprocess.PIPE)
    try:
        yield proc.stdout
    finally:
        proc.stdout.close()
        code = proc.wait()
    if code not in (0, -13):  # -13: SIGPIPE, wenn nur das Manifest gelesen wurde
        raise CryptError("Entschlüsseln fehlgeschlagen (falsche Passphrase oder beschädigte Datei)")
