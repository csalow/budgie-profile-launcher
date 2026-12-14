"""Fenster eines Browsers minimieren, wiederherstellen und schließen.

Zwei Wege, je nachdem, was das System mitbringt:

- libxfce4windowing (Ubuntu Budgie 26.04): unter Wayland über das Protokoll
  wlr-foreign-toplevel von labwc, unter X11 über libwnck. Die Budgie-Taskleiste
  nutzt dieselbe Bibliothek.
- libwnck (Ubuntu Budgie 24.04, nur X11).

Welche Fenster zu welchem Browser gehören, entscheidet der Kern
(browser_profiles.windows). Fehler einzelner Fenster werden geschluckt
und gezählt; das Panel darf nie abstürzen.
"""

import gi

from browser_profiles.windows import browser_for_classes, count_by_browser

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402


def _timestamp():
    return Gtk.get_current_event_time() or 0


class _XfwBackend:
    name = "libxfce4windowing"

    def __init__(self):
        gi.require_version("Libxfce4windowing", "0.0")
        from gi.repository import Libxfce4windowing

        self._xfw = Libxfce4windowing
        self._screen = Libxfce4windowing.Screen.get_default()
        if self._screen is None:
            raise RuntimeError("kein Bildschirm")

    def windows(self):
        normal = self._xfw.WindowType.NORMAL
        for window in self._screen.get_windows() or []:
            if window.get_window_type() != normal or window.is_skip_tasklist():
                continue
            yield window, list(window.get_class_ids() or [])

    def minimize(self, window):
        window.set_minimized(True)

    def restore(self, window):
        window.set_minimized(False)

    def close(self, window):
        window.close(_timestamp())


class _WnckBackend:
    name = "libwnck"

    def __init__(self):
        gi.require_version("Wnck", "3.0")
        from gi.repository import Wnck

        self._wnck = Wnck
        self._screen = Wnck.Screen.get_default()
        if self._screen is None:  # z. B. unter Wayland
            raise RuntimeError("kein X11-Bildschirm")

    def windows(self):
        self._screen.force_update()
        normal = self._wnck.WindowType.NORMAL
        for window in self._screen.get_windows() or []:
            if window.get_window_type() != normal or window.is_skip_tasklist():
                continue
            yield window, [window.get_class_group_name(), window.get_class_instance_name()]

    def minimize(self, window):
        window.minimize()

    def restore(self, window):
        window.unminimize(_timestamp())

    def close(self, window):
        window.close(_timestamp())


class WindowControl:
    """Steuert die Fenster je Browser; None aus create(), wenn nichts verfügbar ist."""

    def __init__(self, backend):
        self._backend = backend

    @classmethod
    def create(cls):
        for backend in (_XfwBackend, _WnckBackend):
            try:
                return cls(backend())
            except (ValueError, ImportError, RuntimeError, GLib.Error) as exc:
                print(f"budgie-profile-launcher: {backend.name} nicht nutzbar: {exc}")
        return None

    @property
    def backend_name(self):
        return self._backend.name

    def _windows_of(self, browser_id):
        try:
            return [w for w, classes in self._backend.windows() if browser_for_classes(classes) == browser_id]
        except Exception as exc:  # noqa: BLE001
            print(f"budgie-profile-launcher: Fenster nicht lesbar: {exc}")
            return []

    def counts(self):
        """Anzahl offener Fenster je Browser-ID."""
        try:
            return count_by_browser(classes for _, classes in self._backend.windows())
        except Exception as exc:  # noqa: BLE001
            print(f"budgie-profile-launcher: Fenster nicht lesbar: {exc}")
            return {}

    def _apply(self, browser_id, action):
        failed = 0
        for window in self._windows_of(browser_id):
            try:
                action(window)
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print(f"budgie-profile-launcher: Fensteraktion fehlgeschlagen: {exc}")
        return failed

    def minimize(self, browser_id):
        return self._apply(browser_id, self._backend.minimize)

    def restore(self, browser_id):
        return self._apply(browser_id, self._backend.restore)

    def close(self, browser_id):
        return self._apply(browser_id, self._backend.close)
