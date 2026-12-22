"""Punto de entrada del Gestor de Contrasenas.

Ejecutar con:  python gestor_passwords.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Permite ejecutar el script desde cualquier carpeta.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gestorpass.qt.app import main  # noqa: E402

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # pragma: no cover - last safety net of the window
        import traceback

        traceback.print_exc()
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox

            app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "PassVault", f"Error inesperado / Unexpected error:\n\n{exc}")
        except Exception:
            pass
        sys.exit(1)
