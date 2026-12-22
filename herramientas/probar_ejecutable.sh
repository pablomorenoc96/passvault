#!/bin/bash
# Abre el ejecutable y falla si se cierra solo o no muestra la ventana de acceso.
# Usa una carpeta de datos temporal.   Uso: probar_ejecutable.sh dist/PassVault
set -euo pipefail
datos=$(mktemp -d)
XDG_DATA_HOME="$datos" "$1" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; rm -rf "$datos"' EXIT

for _ in $(seq 20); do
    sleep 1
    kill -0 "$pid" || { echo "El programa se cerró solo." >&2; exit 1; }
    if xdotool search --onlyvisible --name '^PassVault$' >/dev/null 2>&1; then
        sleep 2   # un fallo al dibujar llega justo después
        kill -0 "$pid" || { echo "El programa se cerró al dibujar." >&2; exit 1; }
        echo "La ventana de acceso abre bien."
        exit 0
    fi
done
echo "La ventana de acceso no apareció." >&2
exit 1
