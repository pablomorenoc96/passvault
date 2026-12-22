# Changelog

All notable changes to **PassVault** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [3.3.0] - 2026-12-22

### Added
- **Typing for you (Linux):** With the cursor in the username field of any program, open the quick search and press `Alt + Enter`: PassVault types the username, Tab and the password without touching the clipboard. `Alt + Shift + Enter` types only the password. It uses the desktop portal, so the desktop asks for permission the first time after each start; the permission is kept in memory only.
- It never presses Enter, waits until every key is released, and stops if a PassVault window gets the focus or the vault locks. Wayland does not say which program has the focus: check where the cursor is.

### Changed
- New dependency on Linux only: `jeepney` (pure Python), to talk to the local D-Bus.

---

## [3.2.0] - 2026-12-22

### Added
- **Verification codes (TOTP):** Paste the key or the `otpauth://` link a site gives you and PassVault shows the 6-digit code with its countdown. `Ctrl + T` copies it, or `Ctrl + Enter` in the quick search. It follows RFC 6238 with the standard library only: 6 to 8 digits, any period, SHA-1, SHA-256 and SHA-512.
- **Language menu:** "Idioma / Language" in the menu bar switches between Spanish and English with one click.
- The key is included when exporting to CSV, Excel and KeePassXC, and read back when importing.

### Changed
- Changing or removing the key of an account asks for confirmation.
- Importing an account that already exists fills in its key if it had none.

### Fixed
- Password advice and vault error messages were always in Spanish; they now follow the chosen language.

### Upgrade note
- Versions 2.2 to 3.1 keep the codes when they save the vault, but do not show them. **Versions 2.1 and older delete them.** Update every computer that opens the same vault before adding the first code.

---

## [3.1.0] - 2026-12-22

### Added
- **Tray icon:** Closing the window keeps PassVault in the system tray, where a green dot shows that the vault is open. It can be turned off in Settings. `Ctrl + Q` or "Quit" in the menu closes it completely.
- **Quick search:** `passvault --buscar` opens a small window: type, press Enter and the password is copied (Shift+Enter copies the username). On KDE the installed `passvault.desktop` assigns it to `Ctrl + Alt + K`; other desktops can bind that command themselves.
- **Start with the session:** Optional, off by default. PassVault opens in the tray, locked.
- **Lock with the screen:** On Linux the vault locks when the screen does and before the machine sleeps.

### Changed
- **Locking now closes the vault:** The decrypted accounts are dropped and read again from disk with the master password. Before, locking only hid the windows. A form left open keeps what was typed in it.
- Memory use goes from about 50 MB to 60-70 MB.
- Cancelling the unlock window leaves PassVault locked in the tray instead of quitting.
- Opening PassVault twice brings back the running copy, so two copies can no longer overwrite each other's changes.

---

## [3.0.0] - 2026-12-22

The window was rewritten in Qt (PySide6). The vault format did not change: 2.2 vaults open as they are.

### Added
- The theme can follow the desktop, which is now the default. Dark and light can still be forced.
- Menus, dialogs and messages that were only in Spanish are now translated to English.
- Hovering a truncated site, username or review detail shows the full text.
- The release workflow checks that the Windows executable opens (`--comprobar`).

### Changed
- `PySide6-Essentials` replaces Tk as a dependency. Memory use goes from about 25 MB to about 50 MB.
- Bulk import shows its example as a hint instead of as text that could be imported by mistake.
- File dialogs are hidden when the vault locks, and nothing is exported while it is locked.

### Removed
- The Tk interface.

---

## [2.2.0] - 2026-12-22

### Added
- **Sort into categories:** A window suggests a category for each account from its address and name, lets you change many at once and saves only when you confirm. It never reads passwords and works offline.
- **Dated backups:** Before the first change of each day the vault is copied to `copias/`, keeping the last 60. The `.bak` file only held the previous version.

### Fixed
- **Newer vaults:** Fields written by a later version are kept when saving, and a vault with a newer format number is refused instead of being opened or treated as damaged.

---

## [2.1.1] - 2026-12-21

### Fixed
- **Linux binary crash:** The 2.1.0 executable bundled an old `libXft` and crashed on start where a color emoji font is installed. It is now built on Ubuntu 24.04 and needs glibc 2.39 or later. Windows and running from source were not affected.

### Added
- The release workflow opens the Linux executable before publishing it.

---

## [2.1.0] - 2026-12-21

### Security
- **Clipboard history:** On Linux, copied values carry the `x-kde-passwordManagerHint` mark, so Klipper and other managers that honor it do not store them. Before, every copied password stayed in the history on disk.
- **File permissions:** The vault, its backup and exported files are created as `0600`. Saving used to reset them to the system default, often readable by other users.
- **Auto-lock after suspend:** The inactivity clock now counts the time the computer was asleep, and resuming locks the vault.
- **Open forms on lock:** Dialogs are hidden while the vault is locked and come back after unlocking.
- **Master password change:** The backup is also re-encrypted, so it no longer opens with the old password.

### Fixed
- **Backup recovery:** A vault with damaged encrypted data was reported as a wrong password and the backup was never tried. Vault files now include a SHA-256 checksum that tells both cases apart. Version 2.0 files still open and gain the checksum on the next save.
- **Backup overwritten:** Recovering from the backup no longer replaces the good copy with the damaged file, which is set aside as `vault.dat.danada-<date>`. If only the backup exists, it is opened instead of offering a new vault.
- **Failed saves:** If the disk write fails, the accounts in memory go back to what is on disk and the error is shown.
- **Pasted text import:** Passwords containing the separator were cut without warning. They can now be quoted, and ambiguous lines are skipped and listed.
- **Invisible dialogs on KDE:** New account, edit, settings and the other dialogs opened one pixel wide under KWin. They also grow to fit the installed font.
- **CSV import:** Firefox and Zen files get the site name from the URL, and spaces at the ends of a password are kept.

### Added
- **Linux support:** Data in `~/.local/share/GestorPasswords` (or `$XDG_DATA_HOME`), window icon, available fonts, language from `LANG`, `iniciar_gestor.sh`, `passvault.desktop` and a Linux binary in each release.
- **Export for KeePassXC:** CSV with its column names and unmodified passwords.

### Changed
- New flat padlock icon, also as SVG.

---

## [2.0.0] - 2026-09-02

### Added
- **Full Bilingual Localization:** Complete English and Spanish interface with automatic Windows system locale detection and a runtime language switch in Settings.
- **Formula Injection Mitigation:** Protection against CSV/Excel Formula Injection (CWE-1236) by neutralizing active cell prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`) during export and restoring original values on import.
- **Constant-Time Master Password Verification:** Implemented `secrets.compare_digest` in `verificar_maestra` to eliminate timing side-channel attacks.
- **Comprehensive Edge-Case Test Suite:** Added `tests/test_edge_cases.py` covering Unicode credentials, emojis, very long passwords (10,000+ characters), truncated payload error handling, and formula sanitization. Total automated test count increased to 29 tests.
- **Architectural Documentation:** Added `ARCHITECTURE.md` documenting the threat model, cryptographic specifications (Argon2id, AES-256-GCM, AAD), binary file structure, and atomic write durability.
- **Automated CI/CD Workflows:** Configured GitHub Actions matrix testing across Windows and Linux on Python 3.10 through 3.13, and automated binary compilation on tag release.
- **Pixel-Perfect Banner & Visuals:** Uniform 32px pill badges, regular typography, and exact coordinate alignment for project branding.
- **Word-Based Mnemonic Generator:** Added support for generating memorable yet cryptographically secure passwords from a base word or phrase with probabilistic leet mutations, case variation, and CSPRNG suffix tokens.
- **Automated Backup Recovery:** Implemented automatic disaster recovery from `.bak` backup files if primary vault suffers power loss or unexpected file corruption.
- **Universal Unicode NFC Canonical Normalization:** Enforced NFC normalization on master passwords across Argon2id and scrypt KDFs to ensure cross-platform accent and emoji compatibility.
- **Audit Dialog Localization:** Complete bilingual localization for Security Audit dialog with real-time translation for tables, badges, and health metrics.
- **Pytest Fixture Architecture:** Added `tests/conftest.py` with reusable test fixtures and coverage, expanding test suite to 34 automated unit tests.

### Changed
- Refactored project name and binary artifact to **PassVault**.
- Reorganized codebase into clean modular package structure under `gestorpass/`.
- Streamlined documentation to adopt an authentic, honest open-source tone, clearly specifying project scope and limitations.

---

## [1.0.0] - 2026-08-15

### Added
- Initial release of the desktop password manager.
- Local AES-256-GCM authenticated encryption.
- Argon2id key derivation with 256 MiB memory cost and scrypt fallback.
- CSPRNG password generator with Shannon entropy calculation.
- Vault audit tool for weak and reused passwords.
- Desktop UI built on native Python Tkinter.
