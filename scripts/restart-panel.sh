#!/usr/bin/env bash
# budgie-panel neu starten, damit geänderter Applet-Code geladen wird.
# Funktioniert im Desktop-Terminal und per SSH, unter Wayland (26.04) und X11 (24.04),
# solange jemand am Desktop angemeldet ist.
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ]; then
    # Aufruf per SSH: Sitzung selbst suchen, zuerst Wayland, dann X11.
    for socket in "$XDG_RUNTIME_DIR"/wayland-[0-9]*; do
        case "$socket" in *.lock) continue ;; esac
        [ -S "$socket" ] && { export WAYLAND_DISPLAY="${socket##*/}"; break; }
    done
    if [ -z "${WAYLAND_DISPLAY:-}" ]; then
        for socket in /tmp/.X11-unix/X[0-9]*; do
            [ -S "$socket" ] && { export DISPLAY=":${socket##*/X}"; break; }
        done
        export XAUTHORITY="${XAUTHORITY:-$HOME/.Xauthority}"
    fi
fi
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ]; then
    echo "Keine Desktop-Sitzung gefunden. Ist jemand am Desktop angemeldet?" >&2
    exit 1
fi

log="${XDG_STATE_HOME:-$HOME/.local/state}/budgie-profile-launcher/panel.log"
mkdir -p "$(dirname "$log")"
nohup budgie-panel --replace >"$log" 2>&1 &
disown
echo "budgie-panel neu gestartet (WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-}, DISPLAY=${DISPLAY:-}), Log: $log"
