#!/bin/sh
# Arranca PassVault desde el código. La primera vez crea .venv e instala las librerías.
# Hace falta Python 3.10+ con Tk (Arch: tk; Debian y Ubuntu: python3-tk y python3-venv).
set -eu
cd "$(dirname "$(readlink -f "$0")")"

if ! python3 -c "import tkinter" 2>/dev/null; then
    echo "Falta Tk para Python: instala el paquete tk (Arch) o python3-tk (Debian, Ubuntu)." >&2
    exit 1
fi
if ! .venv/bin/python -c "import cryptography, argon2, openpyxl" 2>/dev/null; then
    python3 -m venv .venv
    .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
fi
exec .venv/bin/python gestor_passwords.py "$@"
