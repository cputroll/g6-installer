# g6-installer

An open-source Windows desktop installer, updater, and launcher for installing, verifying, configuring, and launching games distributed from a chunked release store.

## Features

- **Chunked, hash-verified delivery:** Downloads and reconstructs game payloads from SHA-256-manifested bundles and chunks, supporting incremental delta updates and atomic file replacement.
- **Independent payload and runtime channels:** Manages base game files in `Game/` separately from compatibility runtimes in `runtimes/<name>/`, allowing runtime switching or updates without reinstalling game data.
- **Desktop GUI and CLI:** Provides an SDL2 graphical interface (`src/launcher.py`) alongside a scriptable command-line worker (`src/Get-HeyListen.py --cli`).
- **Runtime configuration:** Reads and patches native runtime INI configuration files safely without overwriting existing user customizations.
- **Self-update packaging:** Verifies semantic release versions and SHA-256 checksums before swapping launcher binaries (`package-release.py`).

## Repository Layout

- `src/` — Launcher GUI, CLI worker, chunked channel/manifest verification, runtime adapters, settings management, and unit tests.
- `docs/` — Installation, channel packaging, and runtime settings reference documentation.
- `g6-installer.spec` — PyInstaller build specification for the Windows executable.
- `package-release.py` — Release archive packager and `SHA256SUMS.txt` generator.
- `publish-game-revision.py` — Chunked revision publisher targeting a GitHub release store.

## Usage & Documentation

See:

- [docs/INSTALL.md](docs/INSTALL.md) — Installation, CLI flags, runtime selection, and GPU frame-generation checks.
- [docs/GAME-UPDATES.md](docs/GAME-UPDATES.md) — Independent v2 game and runtime channel packaging.
- [docs/RUNTIME-SETTINGS-INVENTORY.md](docs/RUNTIME-SETTINGS-INVENTORY.md) — Supported runtime configuration options and config file mapping.

## Building & Testing

Requires Python 3.11+ on Windows.

```powershell
# Run unit tests
python -m unittest discover -s src -p "test_*.py"

# Build the Windows executable (requires PyInstaller, curl_cffi, pysdl2/SDL2 DLLs, and local assets)
pyinstaller --clean --noconfirm g6-installer.spec

# Package release archive and SHA-256 checksum
python package-release.py
```

## License

Licensed under the [MIT License](LICENSE). Copyright (c) 2026 cputroll.
