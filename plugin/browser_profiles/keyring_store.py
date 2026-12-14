"""Schlüssel von Chrome und Brave im GNOME-Schlüsselbund lesen und schreiben.

Chrome und Brave verschlüsseln unter Linux Passwörter und Cookies mit einem
Schlüssel, den sie im Schlüsselbund unter dem Attribut application=chrome
bzw. application=brave ablegen ("Chrome Safe Storage"). Ohne ihn sind diese
Daten auf einem anderen PC unlesbar.

Der Schlüssel wird nur im Speicher gehalten und nie ausgegeben. Libsecret
wird erst beim Aufruf geladen, damit der Kern ohne sie testbar bleibt.
"""

from __future__ import annotations


def _secret():
    import gi

    gi.require_version("Secret", "1")
    from gi.repository import Secret

    return Secret


def _schema(Secret, name="org.freedesktop.Secret.Generic"):
    return Secret.Schema.new(
        name, Secret.SchemaFlags.DONT_MATCH_NAME, {"application": Secret.SchemaAttributeType.STRING}
    )


def _items(Secret, app):
    service = Secret.Service.get_sync(Secret.ServiceFlags.LOAD_COLLECTIONS, None)
    return service.search_sync(
        _schema(Secret), {"application": app},
        Secret.SearchFlags.ALL | Secret.SearchFlags.UNLOCK | Secret.SearchFlags.LOAD_SECRETS, None,
    )


def available(app: str) -> bool:
    """True, wenn der Schlüsselbund einen Eintrag für app hat."""
    try:
        return bool(_items(_secret(), app))
    except Exception:  # noqa: BLE001  Kein Schlüsselbund ist kein Fehler.
        return False


def read(app: str) -> dict | None:
    """Label, Attribute und Schlüssel des Eintrags, oder None."""
    Secret = _secret()
    items = _items(Secret, app)
    if not items:
        return None
    item = items[0]
    value = item.get_secret()
    if value is None:
        return None
    return {"label": item.get_label(), "attributes": dict(item.get_attributes()), "secret": value.get_text()}


def write(entry: dict, stamp: str) -> bool:
    """Eintrag auf diesem PC anlegen.

    Hat der Browser hier schon einen eigenen Schlüssel angelegt (weil er
    einmal gestartet wurde), wird dieser nicht gelöscht, sondern unter
    application=<app>-vor-import-<Zeit> umbenannt: Er gehört zur gesicherten
    alten Konfiguration.
    """
    Secret = _secret()
    app = entry["app"]
    for old in _items(Secret, app):
        attrs = dict(old.get_attributes())
        attrs["application"] = f"{app}-vor-import-{stamp}"
        old.set_attributes_sync(None, attrs, None)
        old.set_label_sync(f"{old.get_label()} (vor Import {stamp})", None)
    # Chrome und Brave suchen nur nach application; weitere Attribute lehnt das Schema ab.
    attributes = {"application": app}
    schema_name = entry["attributes"].get("xdg:schema") or "org.freedesktop.Secret.Generic"
    ok = Secret.password_store_sync(
        _schema(Secret, schema_name), attributes, Secret.COLLECTION_DEFAULT,
        entry.get("label") or f"{app.title()} Safe Storage", entry["secret"], None,
    )
    if not ok:
        raise RuntimeError(f"Schlüssel für {app} nicht gespeichert")
    return True
