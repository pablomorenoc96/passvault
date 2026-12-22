# PassVault

![PassVault Banner](assets/banner.png)

A lightweight, offline desktop password manager for Windows and Linux written in Python with a Qt (PySide6) window.

PassVault stores your credentials in a locally encrypted database using AES-256-GCM and Argon2id. It runs completely offline, with no network connections, no background telemetry, and no account subscriptions.

[🇪🇸 Documentación en Español](README.es.md)

---

## Motivation

I built PassVault as a personal project because I wanted a simple, reliable way to manage credentials on Windows without two common trade-offs:

1. **Cloud dependency:** Many modern password managers require creating a remote account and syncing data to external servers. If you just want a personal, local database that never leaves your machine, cloud-first tools are overkill.
2. **Heavy memory footprint:** Most desktop clients today are wrapped in Electron and consume 300–600 MB of RAM just to display a list of strings. PassVault is built with Python and Qt widgets, with no embedded browser; it opens in about a second and sits at 60 to 70 MB of RAM (measured on Linux, from source).

---

## Technical Overview

- **Encryption:** AES-256 in GCM mode (Galois/Counter Mode). Every save operation generates a fresh random 96-bit nonce and produces an authentication tag. Header metadata (version, salt, iterations) is bound into the cipher via Authenticated Additional Data (AAD) to prevent tampering.
- **Key Derivation:** Argon2id via `argon2-cffi` configured with 256 MiB memory cost, 4 iterations, and 4 parallel lanes. If the CFFI library is unavailable, it falls back to Python's standard `hashlib.scrypt`.
- **Atomic Writes:** Saves are written to a temporary file first, the existing file is rotated to `.bak`, and the file is atomically replaced to prevent corruption if power is cut mid-write.
- **Password Generator:** Uses Python's `secrets` module (operating system CSPRNG). Calculates Shannon entropy in bits and estimates brute-force crack times based on effective character sets.
- **Sort into categories:** Suggests a category for each account from its address and name, and lets you change many at once.
- **Tray and quick search:** Stays in the system tray and locks with the screen (Linux). `passvault --buscar` finds an account and copies its password with Enter.
- **Types for you (Linux):** From the quick search, `Alt + Enter` types the username and password into the program you were in, after the desktop asks for your permission. It never presses Enter.
- **Verification codes:** Shows the 6-digit codes (TOTP) of the accounts you add them to. Keeping them next to the password is convenient, but whoever opens the vault has both; leave the ones for your main email and bank on your phone.
- **Audit Tool:** Scans the local vault for reused passwords across accounts, weak credentials (<60 bits of entropy), and empty entries.
- **Localization:** Native English and Spanish interface with automatic Windows system locale detection and manual toggle in Settings.

For detailed cryptographic specifications, file format structure, and the complete threat model, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Honest Limitations (What PassVault is NOT)

To be clear about the project's scope:

- **No browser autofill extension:** You copy and paste credentials using keyboard shortcuts (`Ctrl+C`, `Ctrl+U`) or, on Linux, let PassVault type them. It cannot tell which site is open, so it does not protect you from a fake page. The clipboard automatically clears after 30 seconds. On Linux, copies carry the mark that Klipper and other history managers honor to skip them; a manager that ignores it will keep a copy.
- **No multi-device sync:** PassVault has zero networking code. If you need seamless synchronization across your phone and tablet, tools like Bitwarden or 1Password are much better choices.
- **No password recovery:** Your master password is never stored. Decryption succeeds only if the GCM tag verifies. If you lose your master password, the data cannot be decrypted.

---

## Installation & Usage

### Running from source (Recommended)

Requires Python 3.10 or newer:

```bash
git clone https://github.com/pablomorenoc96/passvault.git
cd passvault
pip install -r requirements.txt
python gestor_passwords.py
```

Or double-click `Iniciar Gestor.bat` on Windows. On Linux, `./iniciar_gestor.sh` creates the environment and installs the libraries the first time; it needs `python3-venv` on Debian and Ubuntu. If the system already has PySide6 (`pyside6` on Arch), that one is used and the window follows the desktop theme.

### Standalone Executable

If you don't have Python installed, precompiled binaries are available in the [Releases](https://github.com/pablomorenoc96/passvault/releases) tab.

On Linux, from 2.1.1 on (glibc 2.39 or later, such as Ubuntu 24.04):

```bash
tar -xzf PassVault-linux-x86_64.tar.gz && cd PassVault-linux-x86_64
install -Dm755 passvault ~/.local/bin/passvault
install -Dm644 passvault.desktop ~/.local/share/applications/passvault.desktop
install -Dm644 passvault.svg ~/.local/share/icons/hicolor/scalable/apps/passvault.svg
```

---

## Data Storage

| File | Location | Description |
|:---|:---|:---|
| Primary Vault | `%APPDATA%\GestorPasswords\vault.dat` | AES-256-GCM encrypted database |
| Backup | `%APPDATA%\GestorPasswords\vault.dat.bak` | Previous version rotated on save |
| Dated copies | `%APPDATA%\GestorPasswords\copias\` | The vault as it was before each day's first change (last 60) |
| Preferences | `%APPDATA%\GestorPasswords\preferencias.json` | Theme and UI settings |

On Linux, all three are in `~/.local/share/GestorPasswords/` (or `$XDG_DATA_HOME/GestorPasswords/`).

**Portable mode:** If a `vault.dat` file exists in the same folder as the script or executable (such as on a USB flash drive), PassVault will use that local database instead of the system one.

---

## Keyboard Shortcuts

- `Ctrl + N`: New entry
- `Ctrl + E`: Edit selected entry
- `Ctrl + C`: Copy password
- `Ctrl + U`: Copy username
- `Ctrl + T`: Copy verification code
- `Ctrl + F`: Search filter
- `Ctrl + G`: Password generator
- `Ctrl + L`: Lock vault immediately
- `Ctrl + Q`: Quit completely (closing the window leaves it in the tray)
- `Ctrl + Alt + K`: Quick search from any program (KDE, with `passvault.desktop` installed; elsewhere, bind `passvault --buscar`)
- `Del`: Delete entry

---

## Testing

The test suite covers key derivation, cipher authentication, AAD tampering detection, bad password rejection, and generator logic:

```bash
pip install pytest
pytest -v
```

Automated tests run on Windows and Ubuntu on every commit via GitHub Actions.

## Documentation & Changelog

- Technical Architecture & Threat Model: [ARCHITECTURE.md](ARCHITECTURE.md)
- Release History & Versioning: [CHANGELOG.md](CHANGELOG.md)
- Contributing Guidelines: [CONTRIBUTING.md](CONTRIBUTING.md)

---

## License

MIT License. See [LICENSE](LICENSE) for details.

The window uses [Qt](https://www.qt.io) through [PySide6](https://doc.qt.io/qtforpython-6/), under the [LGPL v3](https://www.gnu.org/licenses/lgpl-3.0.html). The published executables include unmodified copies of both. To use another Qt version, run PassVault from source or rebuild it with `gestor_passwords.spec`. Qt source code: [download.qt.io](https://download.qt.io/official_releases/).
