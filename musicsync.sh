#!/bin/sh
# Usage : sh musicsync.sh connexion|verifier|apercu|ajouter|auto [options]
SRC="$(cd "$(dirname "$0")" && pwd)"
exec "${MUSICSYNC_HOME:-$HOME/.musicsync}/venv/bin/python" "$SRC/musicsync.py" "$@"
