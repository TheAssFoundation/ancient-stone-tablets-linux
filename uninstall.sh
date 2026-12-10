#!/bin/sh
# Removes The Legend of Zelda: Ancient Stone Tablets.
# Saves are kept unless you pass --purge-saves.
set -e
INSTALL="$(dirname "$(readlink -f "$0")")"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/ancient-stone-tablets"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"

if [ ! -f "$INSTALL/launcher/ast_launcher.py" ] || [ ! -d "$INSTALL/game" ]; then
    echo "Refusing to remove $INSTALL: it does not look like an Ancient Stone Tablets install" >&2; exit 1
fi
if pgrep -x ast-engine >/dev/null 2>&1; then echo "The game is running - close it first." >&2; exit 1; fi

rm -f "$APPS/ancient-stone-tablets.desktop"
rm -f "$HOME/Desktop/ancient-stone-tablets.desktop"
for d in "$ICONS"/*/apps; do rm -f "$d/ancient-stone-tablets.png" "$d/ancient-stone-tablets.svg"; done
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 >/dev/null 2>&1 || true

if [ "$1" = "--purge-saves" ]; then
    rm -rf "$DATA"
    echo "Saves removed: $DATA"
else
    echo "Saves kept in: $DATA   (run with --purge-saves to delete them too)"
fi
rm -rf "$INSTALL"
echo "Game removed: $INSTALL"
