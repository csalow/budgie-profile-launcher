#!/usr/bin/env bash
# Applet aus dem Arbeitsklon für Budgie einrichten (Ubuntu Budgie 24.04 und 26.04).
#
# 1. erkennt, ob budgie-panel libpeas 1 (24.04) oder libpeas 2 (26.04) nutzt,
# 2. erzeugt daraus plugin/BudgieProfileLauncher.plugin mit dem passenden Loader,
# 3. verlinkt plugin/ ins Budgie-Pluginverzeichnis.
#
# Nach jedem git pull erneut ausführen ist unschädlich; danach restart-panel.sh.
# Loader von Hand festlegen: BUDGIE_PLUGIN_LOADER=python3 bash scripts/install-dev.sh
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
plugin_dir="$repo_dir/plugin"
target_root="${XDG_DATA_HOME:-$HOME/.local/share}/budgie-desktop/plugins"
target="$target_root/budgie-profile-launcher"

detect_loader() {
    local panel libs
    panel="$(command -v budgie-panel || true)"
    if [ -z "$panel" ]; then
        echo "budgie-panel nicht gefunden. Läuft hier Ubuntu Budgie?" >&2
        return 1
    fi
    libs="$(ldd "$panel" 2>/dev/null || true)"
    if grep -q 'libpeas-2' <<<"$libs"; then
        echo python
    elif grep -q 'libpeas-1\.0' <<<"$libs"; then
        echo python3
    else
        echo "Konnte die libpeas-Version von $panel nicht erkennen. Bitte BUDGIE_PLUGIN_LOADER=python (26.04) oder python3 (24.04) setzen." >&2
        return 1
    fi
}

loader="${BUDGIE_PLUGIN_LOADER:-$(detect_loader)}"
case "$loader" in
    python|python3) ;;
    *) echo "Unbekannter Loader: $loader (erlaubt: python, python3)" >&2; exit 1 ;;
esac

sed "s/@LOADER@/$loader/" "$plugin_dir/BudgieProfileLauncher.plugin.in" >"$plugin_dir/BudgieProfileLauncher.plugin"
echo "Plugin-Datei erzeugt: Loader=$loader"

mkdir -p "$target_root"
if [ -L "$target" ] || [ ! -e "$target" ]; then
    ln -sfn "$plugin_dir" "$target"
    echo "Verlinkt: $target -> $plugin_dir"
else
    echo "Abbruch: $target existiert und ist kein Link." >&2
    exit 1
fi
