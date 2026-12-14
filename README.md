# budgie-profile-launcher

A Budgie panel applet that lists the profiles of Google Chrome, Brave and Firefox and starts them with one click. It replaces the Browser Profile Launcher that is no longer available in Ubuntu Budgie 26.04.

It runs on both current Ubuntu Budgie releases:

| | Ubuntu Budgie 24.04 | Ubuntu Budgie 26.04 |
|---|---|---|
| Budgie Desktop | 10.9, X11 | 10.10, Wayland (labwc) |
| Plugin system | libpeas 1, `Loader=python3` | libpeas 2, `Loader=python` |
| Budgie API | `Budgie 1.0` | `Budgie 3.0` |

The applet picks the Budgie API itself; `scripts/install-dev.sh` writes the matching plugin file.

The user interface and the code comments are in German.

## Features

- **Chrome and Brave:** all profiles from `Local State`, in the browser's own order, with name, Google account and account picture, otherwise a coloured circle with the initial in the profile colour. Brave is found as deb, Snap or Flatpak.
- **Firefox:** all profiles from `profiles.ini`, including the new profile system (Profile Groups) with display name and colour, and the Mozilla account per profile. Snap, Flatpak, `~/.config/mozilla/firefox` and `~/.mozilla/firefox` are supported. New Firefox profiles can be created from the applet.
- **Search:** typing filters by name, account and browser; Enter starts the first match.
- **Favourites:** the star in each row pins a profile to the "Favoriten" group at the top. Stored in `~/.config/budgie-profile-launcher/favorites.json`.
- **Link from the clipboard:** if the clipboard holds an http or https link when the popover opens, a click on a profile opens the link in that profile. A switch turns this off. Other content is ignored.
- **Windows per browser:** next to each browser group, three buttons minimise, restore or close all windows of that browser (closing asks first). Uses libxfce4windowing on Wayland and libwnck on X11.
- **Moving to a new PC:** export all profiles into one age-encrypted archive and import them on another PC, see below.

## Requirements

- Ubuntu Budgie 24.04 or 26.04 (Budgie Desktop 10.9 or 10.10)
- Python 3.11 or newer, GTK 3 via PyGObject (preinstalled on Ubuntu Budgie)
- Window buttons: `gir1.2-wnck-3.0` (24.04) or `gir1.2-libxfce4windowing-0.0` (26.04)
- Export and import: `age` and `gir1.2-secret-1`

## Installation

```bash
git clone https://github.com/csalow/budgie-profile-launcher.git ~/budgie-profile-launcher
cd ~/budgie-profile-launcher
bash scripts/install-dev.sh     # writes the plugin file, links plugin/ into ~/.local/share/budgie-desktop/plugins
bash scripts/restart-panel.sh   # restarts budgie-panel
```

Then add **Browser Profile Launcher** in Budgie Desktop Settings under *Panel → Applets → +*.

To update: `git pull`, then run both scripts again. If `install-dev.sh` cannot detect the Budgie version, set the loader by hand: `BUDGIE_PLUGIN_LOADER=python3` (24.04) or `python` (26.04).

Errors of the applet are written to `~/.local/state/budgie-profile-launcher/panel.log`.

## Command line

```bash
cd plugin
python3 -m browser_profiles                       # list all profiles found
python3 -m browser_profiles --create "Work"       # create a Firefox profile
```

## Moving to a new PC

Install `age` on both PCs, use the same browser versions on both and close all browsers (the close button in the applet does this).

On the old PC:

```bash
cd plugin
python3 -m browser_profiles --export ~/profiles.age
```

age asks for a passphrase. Copy the archive to the new PC, install Chrome, Brave and Firefox there and start and close each once. Then:

```bash
python3 -m browser_profiles --import ~/profiles.age --list   # show the contents
python3 -m browser_profiles --import ~/profiles.age          # import
```

- Chrome profiles with a Google account arrive empty by default (name, colour, order); sign in and turn on sync. With `--export … --mit-google-konten` they are exported completely and stay signed in.
- Brave, Firefox and Chrome profiles without an account are exported completely, with bookmarks, extensions, history, passwords and logins.
- The "Chrome Safe Storage" key from the GNOME keyring travels encrypted in the archive; without it, passwords and cookies would be unreadable on the new PC.
- Existing configuration on the new PC is not overwritten but kept as `<folder>.vor-import-<time>`. An existing keyring entry is renamed, not deleted.
- Caches and components the browser downloads by itself are not exported. Single browsers only: `--browser chrome,firefox`. Dry run into another directory: `--import … --home /tmp/test`.

## Layout

```
plugin/
├── BudgieProfileLauncher.plugin.in template; install-dev.sh sets the loader per Budgie version
├── budgie_profile_launcher.py      applet: panel icon, popover, launching
├── window_control.py               minimise, restore, close windows (libxfce4windowing or libwnck)
└── browser_profiles/               core without GTK and Budgie, testable anywhere
scripts/
├── install-dev.sh                  write the plugin file, link plugin/ into the Budgie plugin directory
└── restart-panel.sh                restart budgie-panel, also over SSH, on Wayland and X11
tests/                              pytest for the core
```

## Development

```bash
python3 -m pytest
```

The core in `plugin/browser_profiles/` knows neither GTK nor Budgie; new logic belongs there and gets tests in `tests/`. The applet layer stays thin so that a later port to Budgie 11 only touches that layer.

## License

GPL-2.0-or-later, see `LICENSE`.
