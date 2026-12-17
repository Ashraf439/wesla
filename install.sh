#!/usr/bin/env sh
# WESLA installer for Linux and macOS:
#   curl -fsSL https://raw.githubusercontent.com/Ashraf439/wesla/main/install.sh | sh
# Installs Ollama if missing (its official script), makes WESLA's Python environment in ~/.local/share/wesla,
# installs WESLA from GitHub and adds the `wesla` command to ~/.local/bin. Data goes to ~/.wesla.
set -e
SOURCE="${WESLA_SOURCE:-https://github.com/Ashraf439/wesla/archive/refs/heads/main.zip}"
APP="${XDG_DATA_HOME:-$HOME/.local/share}/wesla"
BIN="$HOME/.local/bin"

say() { printf '  %s\n' "$1"; }
PY=""
for c in python3.12 python3.13 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(not (3,11) <= sys.version_info[:2] <= (3,13))'; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  say "WESLA needs Python 3.11 to 3.13. Install it (e.g. sudo apt install python3.12 python3.12-venv, or brew install python@3.12) and run this again."
  exit 1
fi
say "Using $($PY --version)"

if ! command -v ollama >/dev/null 2>&1; then
  say "Installing Ollama (runs the AI models)..."
  curl -fsSL https://ollama.com/install.sh | sh || say "Couldn't install Ollama: get it from https://ollama.com/download"
fi

mkdir -p "$APP" "$BIN"
[ -x "$APP/venv/bin/python" ] || "$PY" -m venv "$APP/venv"
"$APP/venv/bin/python" -m pip install --quiet --upgrade pip uv
say "Installing WESLA and its libraries (about 1.5 GB the first time)..."
"$APP/venv/bin/uv" pip install --python "$APP/venv/bin/python" --upgrade "$SOURCE"
ln -sf "$APP/venv/bin/wesla" "$BIN/wesla"
case ":$PATH:" in *":$BIN:"*) ;; *) say "Add $BIN to your PATH (e.g. in ~/.bashrc: export PATH=\"\$HOME/.local/bin:\$PATH\")";; esac
printf '\n'
"$APP/venv/bin/wesla" scan || true
printf '\n'
say "WESLA is installed. Run: wesla"
say "The WESLA page opens in your browser. Its Setup page ticks the models above; you choose what to download."
