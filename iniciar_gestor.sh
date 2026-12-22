#!/bin/sh
# Arranca PassVault desde el código. La primera vez crea .venv e instala las librerías.
# Hace falta Python 3.10+ (Debian y Ubuntu: también python3-venv). Si el sistema ya trae
# PySide6 (Arch: pyside6), se usa ese y la ventana sigue el tema del escritorio.
set -eu
cd "$(dirname "$(readlink -f "$0")")"

LIBRERIAS="import cryptography, argon2, openpyxl, jeepney, PySide6.QtWidgets"
if ! .venv/bin/python -c "$LIBRERIAS" 2>/dev/null; then
    if python3 -c "import PySide6.QtWidgets" 2>/dev/null; then
        python3 -m venv --system-site-packages .venv
        grep -v '^PySide6' requirements.txt | .venv/bin/python -m pip install --disable-pip-version-check -r /dev/stdin
    else
        python3 -m venv .venv
        .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
    fi
fi
exec .venv/bin/python gestor_passwords.py "$@"
