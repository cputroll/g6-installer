# Install and play

Choose an install folder, then **Download**. **Update** checks both components. **Settings → Runtime** toggles between **CNF** and **LARP v1.2.0 (official)** (requires NVIDIA RTX; supports adaptive triggers). The choice saves to `%LOCALAPPDATA%\GTA VI CNF\launcher.json` immediately and **Play** uses the saved runtime; if the selected runtime is missing, it opens that runtime's setup flow without touching the game. Fresh installs default to LARP v1.2.0 on RTX 30-series GPUs and CNF otherwise. Select **Settings → Runtime** again at any time (when the game is not running) to switch back to CNF.

```powershell
python src\Get-HeyListen.py --cli --install-game "C:\Games\GTA VI CNF" --runtime cnf --no-pause
python src\Get-HeyListen.py --cli --runtime-only --runtime cnf --no-pause
python src\Get-HeyListen.py --cli --no-pause
```

Play launches the saved runtime (`runtimes\cnf\bin\larp.exe run <install>\Game\game_scarlett_master.exe --execute` for CNF, or `runtimes\larp-1.2.0\` for LARP v1.2.0). Launcher settings are stored in `%LOCALAPPDATA%\GTA VI CNF\launcher.json`.

### NVIDIA LARP v1.2.0: frame generation

On a fresh install, G6 checks for Windows 10/11 x64, Direct3D 12, active hardware-accelerated GPU scheduling (HAGS), an NVIDIA R580+ driver (CUDA 13+) and the supported offline single-player title. If a check fails, frame generation stays off; see **Settings → Frame generation guide** for the reason. Do not use unofficial proxy DLLs with online or anti-cheat-protected games.

- **RTX 30-series (SM 8.6):** G6 verifies the pinned SM86 v0.4.3 ZIP size and SHA-256 before extracting. The add-on lives only under `<install>\runtimes\larp-1.2.0\bin\`: `winmm.dll`, `dlssg_sm86.ini`, and `dlssg_sm86\`. G6 does not replace NVIDIA's bundled DLLs. The add-on and settings become visible together when the staged runtime is renamed into place.
- **RTX 50-series:** uses LARP's bundled native DLSS frame generator; no SM86 download, proxy, or configuration files. Both enabled paths set `[picture] frame_generation = 2x` and `frame_generator = dlss` in `data\7952987A\settings.ini` under the runtime. DLSS Performance upscaling stays selected.
- **Other GPUs:** frame generation stays off. Use F10 only if a supported frame generator is listed. AMD systems use CNF, not this NVIDIA LARP build. G6 never changes an existing settings INI on update or reuse.

**Undo:** turn frame generation off in F10. To remove the SM86 add-on, close LARP, move the three add-on items above and the runtime's `.g6-sm86.json` receipt into a backup folder. Leave `bin\dlss\`, the Xbox `Game\` folder, and saves alone. Move the items back to restore the add-on.
