"""Budgie-Applet: Browserprofile im Panel auflisten und starten.

Läuft unter Ubuntu Budgie 24.04 (Budgie 10.9, X11, libpeas 1, Budgie 1.0)
und 26.04 (Budgie 10.10, Wayland, libpeas 2, Budgie 3.0). Die Profilsuche
liegt im Paket browser_profiles und kennt weder GTK noch Budgie.
"""

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")

# Neueste Budgie-Schnittstelle zuerst; welche es gibt, hängt von der Budgie-Version ab.
for _budgie_api in ("3.0", "2.0", "1.0"):
    try:
        gi.require_version("Budgie", _budgie_api)
        break
    except ValueError:
        continue
else:
    raise ImportError("Keine passende Budgie-Schnittstelle (3.0, 2.0 oder 1.0) gefunden")

from gi.repository import Budgie, Gdk, GdkPixbuf, GLib, GObject, Gtk, Pango, PangoCairo  # noqa: E402

from browser_profiles import discover_profiles, favorites, firefox, links  # noqa: E402
from browser_profiles.model import brightness, is_dark  # noqa: E402
from browser_profiles.windows import close_question  # noqa: E402
from window_control import WindowControl  # noqa: E402

ICON_NAME = "web-browser-symbolic"
AVATAR_SIZE = 32
POPOVER_WIDTH = 340
POPOVER_MAX_HEIGHT = 460

# Manche Icon-Themes (z. B. TelaBudgie unter 24.04) zeichnen auch starred-symbolic
# nur als Umriss; die Akzentfarbe macht Favoriten in jedem Theme erkennbar.
CSS = b"""
.bpl-favorite-star { color: @theme_selected_bg_color; }
"""
_css_installed = False


def _install_css():
    global _css_installed
    if _css_installed:
        return
    screen = Gdk.Screen.get_default()
    if screen is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    _css_installed = True


class BudgieProfileLauncher(GObject.GObject, Budgie.Plugin):
    """Einstiegspunkt für den Budgie-Plugin-Manager."""

    __gtype_name__ = "BudgieProfileLauncherApplet"

    def __init__(self):
        GObject.Object.__init__(self)

    def do_get_panel_widget(self, uuid):
        return ProfileLauncherApplet(uuid)


class ProfileRow(Gtk.ListBoxRow):
    def __init__(self, profile, favorite=False, on_toggle_favorite=None):
        super().__init__()
        self.profile = profile
        self.favorite = favorite

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(6)
        box.set_margin_end(6)

        box.pack_start(self._avatar(profile), False, False, 0)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        texts.set_valign(Gtk.Align.CENTER)
        name = Gtk.Label(label=profile.name, xalign=0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        texts.pack_start(name, False, False, 0)
        # In der Gruppe Favoriten fehlt die Browser-Überschrift, daher steht der Browser hier.
        details = [profile.browser_name] if favorite else []
        if profile.account:
            details.append(profile.account)
        if details:
            account = Gtk.Label(label=" · ".join(details), xalign=0)
            account.set_ellipsize(Pango.EllipsizeMode.END)
            account.get_style_context().add_class("dim-label")
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_scale_new(0.85))
            account.set_attributes(attrs)
            texts.pack_start(account, False, False, 0)
        box.pack_start(texts, True, True, 0)

        star = Gtk.Button.new_from_icon_name(
            "starred-symbolic" if favorite else "non-starred-symbolic", Gtk.IconSize.MENU
        )
        star.set_relief(Gtk.ReliefStyle.NONE)
        star.set_valign(Gtk.Align.CENTER)
        star.set_can_focus(False)
        star.set_tooltip_text("Favorit lösen" if favorite else "Als Favorit anpinnen")
        if favorite:
            star.get_style_context().add_class("bpl-favorite-star")
        else:
            star.set_opacity(0.45)
        if on_toggle_favorite is not None:
            star.connect("clicked", lambda *_: on_toggle_favorite(profile))
        box.pack_end(star, False, False, 0)

        self.add(box)
        self.set_tooltip_text(" ".join(profile.argv))

    @staticmethod
    def _avatar(profile):
        if profile.avatar_path is not None:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(profile.avatar_path), AVATAR_SIZE, AVATAR_SIZE, True
                )
                return Gtk.Image.new_from_pixbuf(pixbuf)
            except GLib.Error:
                pass
        return ColorDot(profile.color, profile.name)


class ColorDot(Gtk.DrawingArea):
    """Farbiger Kreis mit Initiale, wenn das Profil kein Bild hat."""

    def __init__(self, color, name):
        super().__init__()
        self.set_size_request(AVATAR_SIZE, AVATAR_SIZE)
        self.set_valign(Gtk.Align.CENTER)
        rgba = Gdk.RGBA()
        if not (color and rgba.parse(color)):
            rgba.parse("#0096c8")
        self.rgba = rgba
        self.hex = "#{:02x}{:02x}{:02x}".format(
            *(round(c * 255) for c in (rgba.red, rgba.green, rgba.blue))
        )
        self.initial = (name[:1] or "?").upper()
        self.connect("draw", self._on_draw)

    def _on_draw(self, widget, cr):
        size = AVATAR_SIZE
        cr.arc(size / 2, size / 2, size / 2, 0, 2 * 3.14159265)
        cr.set_source_rgba(self.rgba.red, self.rgba.green, self.rgba.blue, 1.0)
        cr.fill()
        if is_dark(self.hex):
            # Heller Rand, damit fast schwarze Profilfarben auf dem dunklen Popover sichtbar bleiben.
            cr.set_line_width(1.5)
            cr.arc(size / 2, size / 2, size / 2 - 0.75, 0, 2 * 3.14159265)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.55)
            cr.stroke()
        shade = 0.0 if brightness(self.hex) > 0.6 else 1.0
        cr.set_source_rgb(shade, shade, shade)
        layout = widget.create_pango_layout(self.initial)
        layout.set_font_description(Pango.FontDescription.from_string("Sans Bold 13"))
        width, height = layout.get_pixel_size()
        cr.move_to((size - width) / 2, (size - height) / 2)
        PangoCairo.show_layout(cr, layout)
        return False


class ProfileLauncherApplet(Budgie.Applet):
    def __init__(self, uuid):
        Budgie.Applet.__init__(self)
        _install_css()
        self.uuid = uuid
        self.manager = None
        self.firefox_install = None
        self.creating = False
        self.link_url = None
        self.window_control = WindowControl.create()
        self.window_counts = {}
        self.pending_close = None

        self.button_box = Gtk.EventBox()
        self.button_box.add(Gtk.Image.new_from_icon_name(ICON_NAME, Gtk.IconSize.MENU))
        self.button_box.set_tooltip_text("Browserprofile")
        self.button_box.connect("button-press-event", self._on_button_press)
        self.add(self.button_box)

        self.popover = Budgie.Popover.new(self.button_box)
        self.popover.set_size_request(POPOVER_WIDTH, -1)
        self.popover.add(self._build_content())
        self.popover.get_child().show_all()

        self.show_all()

    # Aufbau

    def _build_content(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.set_margin_top(8)
        outer.set_margin_bottom(8)
        outer.set_margin_start(8)
        outer.set_margin_end(8)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Profil suchen")
        self.search.connect("search-changed", lambda *_: self.listbox.invalidate_filter())
        self.search.connect("activate", self._on_search_activate)
        outer.pack_start(self.search, False, False, 0)

        outer.pack_start(self._build_link_bar(), False, False, 0)
        outer.pack_start(self._build_confirm_bar(), False, False, 0)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(True)
        self.listbox.set_filter_func(self._filter_row)
        self.listbox.set_header_func(self._header_row)
        self.listbox.connect("row-activated", self._on_row_activated)

        self.placeholder = Gtk.Label(label="Keine Profile gefunden")
        self.placeholder.get_style_context().add_class("dim-label")
        self.placeholder.set_margin_top(12)
        self.placeholder.set_margin_bottom(12)
        self.placeholder.show()
        self.listbox.set_placeholder(self.placeholder)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(POPOVER_MAX_HEIGHT)
        scroller.add(self.listbox)
        outer.pack_start(scroller, True, True, 0)

        outer.pack_start(self._build_create_area(), False, False, 0)
        return outer

    def _build_link_bar(self):
        """Hinweiszeile, wenn die Zwischenablage einen Link enthält, mit Schalter."""
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.set_margin_start(6)
        bar.set_margin_end(6)
        icon = Gtk.Image.new_from_icon_name("insert-link-symbolic", Gtk.IconSize.MENU)
        bar.pack_start(icon, False, False, 0)
        self.link_label = Gtk.Label(xalign=0)
        self.link_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        bar.pack_start(self.link_label, True, True, 0)
        self.link_switch = Gtk.Switch()
        self.link_switch.set_valign(Gtk.Align.CENTER)
        self.link_switch.set_can_focus(False)
        self.link_switch.set_tooltip_text("Aus: Profil ohne Link starten")
        bar.pack_end(self.link_switch, False, False, 0)
        bar.show_all()
        bar.set_no_show_all(True)
        bar.hide()
        self.link_bar = bar
        return bar

    def _build_confirm_bar(self):
        """Rückfrage vor dem Schließen aller Fenster eines Browsers."""
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.set_margin_start(6)
        bar.set_margin_end(6)
        self.confirm_label = Gtk.Label(xalign=0)
        self.confirm_label.set_line_wrap(True)
        self.confirm_label.set_max_width_chars(26)
        bar.pack_start(self.confirm_label, True, True, 0)
        cancel = Gtk.Button.new_with_label("Abbrechen")
        cancel.connect("clicked", lambda *_: self._hide_confirm())
        bar.pack_end(cancel, False, False, 0)
        ok = Gtk.Button.new_with_label("Schließen")
        ok.get_style_context().add_class("destructive-action")
        ok.connect("clicked", lambda *_: self._on_confirm_close())
        bar.pack_end(ok, False, False, 0)
        bar.show_all()
        bar.set_no_show_all(True)
        bar.hide()
        self.confirm_bar = bar
        return bar

    def _hide_confirm(self):
        self.pending_close = None
        self.confirm_bar.hide()

    # Fenster

    def _refresh_window_counts(self):
        self.window_counts = self.window_control.counts() if self.window_control else {}
        self.listbox.invalidate_headers()
        return GLib.SOURCE_REMOVE

    def _window_buttons(self, profile):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        name = profile.browser_name
        for icon, tooltip, handler in (
            ("window-minimize-symbolic", f"Alle Fenster von {name} minimieren", self._on_minimize),
            ("window-restore-symbolic", f"Alle Fenster von {name} wiederherstellen", self._on_restore),
            ("window-close-symbolic", f"Fenster von {name} schließen …", self._on_ask_close),
        ):
            button = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_can_focus(False)
            button.set_tooltip_text(tooltip)
            button.connect("clicked", lambda _b, h=handler: h(profile))
            box.pack_start(button, False, False, 0)
        return box

    def _on_minimize(self, profile):
        self._hide_confirm()
        self.window_control.minimize(profile.browser_id)

    def _on_restore(self, profile):
        self._hide_confirm()
        self.window_control.restore(profile.browser_id)

    def _on_ask_close(self, profile):
        count = self.window_counts.get(profile.browser_id, 0)
        if not count:
            return
        self.pending_close = profile
        self.confirm_label.set_text(close_question(profile.browser_name, count))
        self.confirm_bar.show()

    def _on_confirm_close(self):
        profile = self.pending_close
        self._hide_confirm()
        if profile is None:
            return
        self.window_control.close(profile.browser_id)
        # Browser schließen ihre Fenster mit Verzögerung; danach Schaltflächen anpassen.
        GLib.timeout_add(1200, self._refresh_window_counts)

    def _check_clipboard(self):
        self.link_url = None
        self.link_bar.hide()
        try:
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.request_text(self._on_clipboard_text)
        except Exception as exc:  # Das Panel darf nie abstürzen.
            print(f"budgie-profile-launcher: Zwischenablage nicht lesbar: {exc}")

    def _on_clipboard_text(self, clipboard, text):
        url = links.extract_url(text)
        self.link_url = url
        if url is None:
            self.link_bar.hide()
            return
        self.link_label.set_markup(
            f"Link öffnen: <b>{GLib.markup_escape_text(links.label(url))}</b>"
        )
        self.link_label.set_tooltip_text(url)
        self.link_switch.set_active(True)
        self.link_bar.show()

    def _build_create_area(self):
        """Knopf "Neues Firefox-Profil" und das aufklappbare Eingabefeld."""
        area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        area.pack_start(Gtk.Separator(), False, False, 2)

        self.create_button = Gtk.Button.new_with_label("Neues Firefox-Profil …")
        self.create_button.set_relief(Gtk.ReliefStyle.NONE)
        self.create_button.get_child().set_xalign(0)
        self.create_button.connect("clicked", lambda *_: self._show_create_form())
        area.pack_start(self.create_button, False, False, 0)

        self.create_form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.create_entry = Gtk.Entry()
        self.create_entry.set_placeholder_text("Name des Firefox-Profils")
        self.create_entry.connect("activate", lambda *_: self._on_create())
        self.create_entry.connect("key-press-event", self._on_create_key)
        row.pack_start(self.create_entry, True, True, 0)
        self.create_ok = Gtk.Button.new_with_label("Anlegen")
        self.create_ok.get_style_context().add_class("suggested-action")
        self.create_ok.connect("clicked", lambda *_: self._on_create())
        row.pack_start(self.create_ok, False, False, 0)
        self.create_form.pack_start(row, False, False, 0)

        self.create_status = Gtk.Label(xalign=0)
        self.create_status.set_line_wrap(True)
        self.create_status.set_max_width_chars(40)
        self.create_form.pack_start(self.create_status, False, False, 0)
        self.create_form.set_no_show_all(True)
        area.pack_start(self.create_form, False, False, 0)

        self.create_area = area
        self.create_area.set_no_show_all(True)
        return area

    def _reload(self):
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        try:
            profiles = discover_profiles()
        except Exception as exc:  # Das Panel darf nie abstürzen.
            print(f"budgie-profile-launcher: Fehler beim Lesen der Profile: {exc}")
            profiles = []
        try:
            pinned = favorites.load()
        except Exception as exc:  # Das Panel darf nie abstürzen.
            print(f"budgie-profile-launcher: Favoriten nicht lesbar: {exc}")
            pinned = []
        for favorite, profile in favorites.arrange(profiles, pinned):
            self.listbox.add(ProfileRow(profile, favorite, self._on_toggle_favorite))
        self.listbox.show_all()

    def _on_toggle_favorite(self, profile):
        try:
            favorites.toggle(profile)
        except Exception as exc:  # Das Panel darf nie abstürzen.
            print(f"budgie-profile-launcher: Favorit nicht gespeichert: {exc}")
            return
        # Erst nach dem Klick neu aufbauen, nicht im Signal des Knopfs, der dabei verschwindet.
        GLib.idle_add(self._reload_keep_search)

    def _reload_keep_search(self):
        self._reload()
        self.listbox.invalidate_filter()
        return GLib.SOURCE_REMOVE

    def _update_create_area(self):
        try:
            self.firefox_install = firefox.find_install()
        except Exception as exc:  # Das Panel darf nie abstürzen.
            print(f"budgie-profile-launcher: Firefox nicht ermittelbar: {exc}")
            self.firefox_install = None
        if self.firefox_install is None:
            self.create_area.hide()
            return
        self.create_area.show()
        for child in self.create_area.get_children():
            if child is not self.create_form:
                child.show_all()
        self._hide_create_form()

    # Firefox-Profil anlegen

    def _show_create_form(self):
        self.create_button.hide()
        self.create_entry.set_text("")
        self._set_create_status("")
        self._set_create_busy(False)
        self.create_form.show()
        for child in self.create_form.get_children():
            child.show_all()
        self.create_status.set_visible(bool(self.create_status.get_text()))
        self.create_entry.grab_focus()

    def _hide_create_form(self):
        self.create_form.hide()
        self.create_button.show()

    def _set_create_status(self, text, error=False):
        self.create_status.set_text(text)
        context = self.create_status.get_style_context()
        if error:
            context.add_class("error")
            context.remove_class("dim-label")
        else:
            context.remove_class("error")
            context.add_class("dim-label")
        self.create_status.set_visible(bool(text))

    def _set_create_busy(self, busy):
        self.create_entry.set_sensitive(not busy)
        self.create_ok.set_sensitive(not busy)

    def _on_create_key(self, widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self._hide_create_form()
            self.search.grab_focus()
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    def _on_create(self):
        if self.firefox_install is None or self.creating:
            return
        try:
            plan = firefox.plan_create(self.firefox_install, self.create_entry.get_text())
        except firefox.CreateError as exc:
            self._set_create_status(str(exc), error=True)
            return
        try:
            pid, *_ = GLib.spawn_async(
                list(plan.argv),
                flags=GLib.SpawnFlags.DO_NOT_REAP_CHILD
                | GLib.SpawnFlags.STDOUT_TO_DEV_NULL
                | GLib.SpawnFlags.STDERR_TO_DEV_NULL,
            )
        except GLib.Error as exc:
            print(f"budgie-profile-launcher: Anlegen fehlgeschlagen: {exc.message}")
            self._set_create_status("Firefox ließ sich nicht starten.", error=True)
            return
        self.creating = True
        self._set_create_busy(True)
        self._set_create_status("Wird angelegt …")
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, self._on_create_done, plan)

    def _on_create_done(self, pid, status, plan):
        GLib.spawn_close_pid(pid)
        self.creating = False
        self._set_create_busy(False)
        # Der Exit-Code von -CreateProfile ist nicht verlässlich; maßgeblich ist profiles.ini.
        try:
            ok = firefox.finish_create(plan)
        except Exception as exc:  # Das Panel darf nie abstürzen.
            print(f"budgie-profile-launcher: Nacharbeit fehlgeschlagen: {exc}")
            ok = False
        if not ok:
            self._set_create_status("Firefox hat das Profil nicht angelegt.", error=True)
            return
        self._hide_create_form()
        self._reload()
        # Das neue Profil steht dann oben, Enter startet es.
        self.search.set_text(plan.name)
        self.search.grab_focus()

    # Liste

    def _filter_row(self, row):
        return row.profile.matches(self.search.get_text())

    @staticmethod
    def _group(row):
        return "favoriten" if row.favorite else row.profile.browser_id

    def _header_row(self, row, before):
        if before is not None and self._group(before) == self._group(row):
            row.set_header(None)
            return
        title = "Favoriten" if row.favorite else row.profile.browser_name
        label = Gtk.Label(xalign=0)
        label.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        header.pack_start(label, True, True, 0)
        # Schaltflächen nur für Browser-Gruppen mit offenen Fenstern, nicht für Favoriten.
        if not row.favorite and self.window_counts.get(row.profile.browser_id):
            header.pack_end(self._window_buttons(row.profile), False, False, 0)
        header.set_margin_top(6 if before is not None else 0)
        header.set_margin_start(6)
        header.set_margin_bottom(2)
        header.show_all()
        row.set_header(header)

    def _first_visible_row(self):
        for row in self.listbox.get_children():
            if self._filter_row(row):
                return row
        return None

    # Ereignisse

    def _on_button_press(self, widget, event):
        if event.button != 1:
            return Gdk.EVENT_PROPAGATE
        if self.popover.get_visible():
            self.popover.hide()
        elif self.manager is not None:
            self.search.set_text("")
            self._hide_confirm()
            self.window_counts = self.window_control.counts() if self.window_control else {}
            self._reload()
            self._update_create_area()
            self.manager.show_popover(self.button_box)
            self.search.grab_focus()
            # Unter Wayland liefert die Zwischenablage erst, wenn das Popover den Fokus hat.
            self._check_clipboard()
        return Gdk.EVENT_STOP

    def _on_search_activate(self, entry):
        row = self._first_visible_row()
        if row is not None:
            self._launch(row.profile)

    def _on_row_activated(self, listbox, row):
        self._launch(row.profile)

    def _launch(self, profile):
        self.popover.hide()
        argv = profile.argv
        if self.link_url and self.link_switch.get_active():
            argv = links.argv_with_url(profile, self.link_url)
        try:
            GLib.spawn_async(
                list(argv),
                flags=GLib.SpawnFlags.SEARCH_PATH
                | GLib.SpawnFlags.STDOUT_TO_DEV_NULL
                | GLib.SpawnFlags.STDERR_TO_DEV_NULL,
            )
        except GLib.Error as exc:
            print(f"budgie-profile-launcher: Start fehlgeschlagen: {exc.message}")

    # Budgie

    def do_update_popovers(self, manager):
        self.manager = manager
        manager.register_popover(self.button_box, self.popover)

    def do_supports_settings(self):
        return False
