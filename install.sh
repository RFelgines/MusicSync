#!/bin/sh
# Installe MusicSync sous Linux ou macOS (Python 3.10+ et Chrome ou Chromium requis).
set -eu
python3 -c "import sys; sys.exit(sys.version_info < (3, 10))" || { echo "Python 3.10 ou plus récent est nécessaire."; exit 1; }
HOME_DIR="${MUSICSYNC_HOME:-$HOME/.musicsync}"
SRC="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$HOME_DIR"
chmod 700 "$HOME_DIR"
python3 -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/pip" install -q -r "$SRC/requirements.txt"
echo "Installé. Commande suivante : sh $SRC/musicsync.sh connexion"
