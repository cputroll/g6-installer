# Runtime Settings Inventory (LARP v1.2.0 & CNF)

Pinned sources: `gamingwithhomie/larp` **v1.2.0** (`05e5f00`: `larp-game/src/settings.rs`, `larp-hle/src/settings*.rs`, `apps/larp/src/run.rs`, `docs/environment-variables.md`, `docs/controls-and-input.md`, `docs/faq.md`) and local **CNF** (`C:\Games\GTA VI CNF\runtimes\cnf`, commit `67a25de`: `options.ini`, `bindings.ini`, `bin\options.ps1`, `bin\libraries.ps1`, `bin\launch.ps1`, `README.txt`).

## G6 Settings integration

The SDL Settings groups mirror the inventory below. `src/runtime_options.py` lists the choices for each runtime; `src/runtime_settings.py` edits the native INIs. Opening a group reads the installed runtime's values. Changing a row patches only the chosen key (a profile or performance preset explicitly changes its associated keys). Env-only choices and launch switches are per runtime in `launcher.json`. CNF updates seed `options.ini` and `bindings.ini` only when absent. Shader heap is driver-managed/read-only here; the 81 untested title keys remain in F10. No optional libraries are installed or driver settings changed by the panel.

Both G6 entry points pass this configuration to `src/larp_runtime.py`. It launches the executable directly, retaining the pinned binary, path and NVIDIA readiness checks. An explicit LARP console choice stays in `menu_style.ini`: tagged `run.rs` reads it when `--console` is absent, so F10 can change it too. Without any saved choice G6 retains its historical Series S fallback. CNF uses `--console`. Explicit LARP picture frame-rate selections take precedence over the stock `options.ini` launch cap. Child-only env settings cannot be erased by `launch.ps1`, and unrelated `LARP_*` variables from the parent are not inherited.

## Launcher Delta & Launch-Path Caveats (before this panel)
- **Settings UI today (`src/launcher.py:1687-1690`)**: **0 editable runtime options.** Only launcher controls (`Change install folder`, `Runtime: LARP/CNF`, read-only `Frame generation guide`, `Desktop shortcut`, `Check for updates automatically/now`, `View log`). Note: `src/game_settings.py` is legacy `hookshot_options.ini` (unused by GTA VI).
- **Fresh-install writes only (`src/larp_upstream.py:27-30,154-174`, `src/larp_sm86.py:107-155`)**: Written once with `open('x')` on LARP install (never edited later): `settings.ini` (`resolution`, `upscaler=dlss`, `upscaler_mode=performance`, `frame_generation=off` or `2x`+`frame_generator=dlss` on RTX 50 / RTX 30 SM86) and `menu_style.ini` (`display_mode=borderless`). `src/larp_nvidia.py` checks `nv-profile` read-only.
- **Critical LARP launch caveat (`larp-1.2.0/bin/launch.ps1`)**: `src/larp_runtime.py` invokes hash-pinned `launch.ps1 -SeriesS`, which **clears all `LARP_*` env vars**, then hardcodes `LARP_FRAME_RATE` (from `options.ini`), `LARP_DS_TRIGGERS=1`, `LARP_PROMPTS=auto`, `LARP_TRAINER=1`, and passes `--console series-s` (locking those 4 rows in F10 and blocking all env-only options). Exposing env-only or overridden options requires launching `bin\larp.exe` directly or editing `options.ini`.
- **Critical CNF launch caveat (`src/larp_runtime.py:53`)**: Launches `cnf\bin\larp.exe run <game> --execute` directly, bypassing `cnf\bin\launch.ps1` (so CNF `options.ini`, `bindings.ini`, `LARP_DLSS_PATH`, `LARP_FSR_PATH`, `LARP_OWNED`, `LARP_CACHE_DIR`/`LARP_DATA_DIR` are currently skipped).
- **Config files**: `settings.ini` = `data\7952987A\settings.ini`; `menu_style.ini` = `data\7952987A\menu_style.ini` (LARP only); `controls.ini` = LARP root/`data\7952987A\`; `options.ini` = runtime root; `bindings.ini` = CNF root. Tags: **[Safe]** ready for launcher UI; **[Exp]** experimental/risky (mark clearly or gate behind Advanced).

## 1. Display & Output (12)
| Option | Runtime | Where it lives | Supported values | Default | Already in launcher | Notes & exposure |
|---|---|---|---|---|---|---|
| Console profile | Both | `menu_style.ini` `console` / CLI `--console` (CNF: `series-x/s.cmd`) | `series-x`, `series-s` | `series-x` | Hardcoded `-SeriesS` on LARP | **[Safe]** Restart; `--console` locks F10 row. SX=4K/6236MB, SS=1080p/3977MB. |
| Display mode | LARP | `menu_style.ini` `display_mode` / `LARP_DISPLAY_MODE` | `windowed`, `borderless` | `windowed` | Fresh-only (`borderless`) | **[Safe]** Live (`Alt+Enter`); `fullscreen` aliases `borderless`. |
| Resolution | Both | `settings.ini` `[picture]` `resolution` / `LARP_RESOLUTION` (CNF: `options.ini`, not in F10) | `default`, `3840x2160`, `2560x1440`, `1920x1080`, `1664x936`, `1280x720`; LARP+1.0.2.1 adds `3440x1440`, `5120x1440` | `default` (title) | Fresh-only (primary 16:9) | **[Safe]** 16:9 (restart); **[Exp]** ultrawide (`3440x1440`/`5120x1440`, 1.0.2.1 only). |
| Frame-rate cap | Both | `settings.ini` `frame_rate` / `options.ini` `frame_rate` -> `LARP_FRAME_RATE` | `default`, `30`, `40`, `60` (env: `1..1000`) | `60` (`options.ini`) / `30` (title) | No | **[Safe]** Live via `settings.ini`, but `options.ini` `LARP_FRAME_RATE` overrides & locks F10. |
| Sync interval | Both | `settings.ini` `[picture]` `sync_interval` | `default`, `1`, `2`, `3`, `4` | `default` (title) | No | **[Safe]** Frame reset; only caps FPS if `frame_rate` is `0`. |
| Gamma | Both | `settings.ini` `[picture]` `gamma` | `default`, `0..30` (15 = 2.4) | `default` (15) | No | **[Safe]** Live. |
| Exposure (EV) | LARP | `settings.ini` `[picture]` `exposure` / `LARP_EXPOSURE` | `default`, `-2.0`..`+2.0` (13 steps) | `0.0` | No | **[Safe]** Live brightness offset. |
| Stretch to window | LARP | `menu_style.ini` `stretch` / `LARP_STRETCH` | `0` (off), `1` (on) | `0` | No | **[Safe]** Next start; removes 16:9 letter/pillarbox bars. |
| HDR10 output | LARP | Env-only: `LARP_HDR` | `0`, `1` | `0` | No | **[Safe]** Needs Windows HDR on; blocked by `launch.ps1` env wipe. |
| HDR peak nits | LARP | Env-only: `LARP_HDR_MAX_NITS` | `200..10000` | EDID | No | **[Safe]** Only with `LARP_HDR=1`. |
| HDR paper white | LARP | Env-only: `LARP_HDR_PAPER_WHITE` | `80..500` | `150` | No | **[Safe]** SDR UI nits with `LARP_HDR=1`. |
| Dark title bar | LARP | Env-only: `LARP_DARK_TITLE` | `auto`, `1`, `0` | `auto` | No | **[Safe]** Win 10/11 window chrome. |

## 2. Upscaling & Picture Detail (9)
| Option | Runtime | Where it lives | Supported values | Default | Already in launcher | Notes & exposure |
|---|---|---|---|---|---|---|
| Upscaler | Both | `settings.ini` `[picture]` `upscaler` / `LARP_UPSCALER` | `default`, `off`, `dlss`, `fsr`; LARP adds `dittosr` | DLSS else FSR | Fresh-only (`dlss`) | **[Safe]** Frame reset. `dittosr` requires external `bin\dittosr\`; CNF needs `configure.cmd` DLLs. |
| Upscaler mode | Both | `settings.ini` `upscaler_mode` / `LARP_UPSCALER_SCALE` (`0.33..1.0`) | `default`, `native`, `ultra quality`, `quality`, `balanced`, `performance`, `ultra performance` | `performance` | Fresh-only (`performance`) | **[Safe]** Frame reset; env takes float only, not preset names. |
| Upscaler sharpening | Both | `settings.ini` `upscaler_sharpening` / `LARP_SHARPENING` | `default`, `off`, `0.1`..`1` (0.1 step) | `off` | No | **[Safe]** Live (NIS on DLSS, RCAS on FSR, none on `off`). |
| Render scale (title) | Both | `settings.ini` `[picture]` `scaling_mode` | `default`, `1/1`, `1/2`, `2/3`, `3/4`, `4/5`, `5/6`, `7/8`, `9/10`, `11/12`, `14/15`, `29/30` | `default` (`2/3`) | No | **[Safe]** Frame reset; ignored while DLSS/FSR/DittoSR active. |
| Title TAA | Both | `settings.ini` `[picture]` `taa` | `default`, `0`, `1`, `2` | `1` (`0` w/ upscaler) | No | **[Safe]** Frame reset; auto-bypassed to `0` under DLSS/FSR/DittoSR. |
| Texture detail | Both | `settings.ini` `texture_detail` / `LARP_TEXTURE_DETAIL` | `default`, `full`, `1 level down`, `2 levels down` | `full` | No | **[Safe]** Live; each step cuts nearest texture VRAM ~75% (8 GB GPUs). |
| Performance preset | LARP | Menu-only macro (`graphics_preset` in `extra.rs`, backup in `menu_style.ini`) | `performance` / `restore` | — | No | **[Safe]** Sets `upscaler_mode=ultra performance` + `texture_detail=2 levels down`. |
| Keep game TAA | LARP | Env-only: `LARP_KEEP_GAME_TAA` | `0`, `1` | `0` | No | **[Exp]** Keeps title TAA on under DLSS/FSR/DittoSR (double temporal AA). |
| FSR exposure hooks | LARP | Env-only: `LARP_FSR_AUTO_EXPOSURE`, `LARP_FSR_PRE_EXPOSURE` | `0`/off; float `>0` | FSR default | No | **[Exp]** AMD FSR-only; ignored by DLSS/DittoSR. |

## 3. Frame Generation, Latency & Motion Blur (9)
| Option | Runtime | Where it lives | Supported values | Default | Already in launcher | Notes & exposure |
|---|---|---|---|---|---|---|
| Frame generation | Both | `settings.ini` `frame_generation` / `LARP_FRAME_GENERATION` | `default`, `off`, `2x`, `3x`, `4x`, `5x`, `6x` | `off` | Fresh-only (`off` / RTX 50 & 30 SM86 `2x`) + read-only guide | **[Safe]** Live; needs DLSS/FSR/DittoSR upscaling. FSR/DittoSR max `2x`; `3x`–`6x` needs RTX 50/MVFG/MFG unlocker. |
| Frame generator | Both | `settings.ini` `frame_generator` / `LARP_FRAME_GENERATOR` | `default`, `dlss`, `fsr`; LARP adds `mvfg`, `ditto` | DLSS else FSR | Fresh-only (`dlss` when FG on) | **[Safe]** Live; `mvfg` works on any GPU up to 6x; explicit env disables fallback on failure. |
| FG backend | LARP | `menu_style.ini` `fg_backend` / `LARP_FG_BACKEND` | `ngx`, `streamline` | `ngx` | No | **[Safe]** Next start; `streamline` needs `bin\streamline\` DLLs (also `LARP_SL_BUFFERS=2..8`, `LARP_STREAMLINE_VERIFY=0`). |
| MFG Unlocker | LARP | `menu_style.ini` `mfg_unlocker` / `LARP_MFG_UNLOCKER` (+ `_DLL`) | `0`, `1` | `0` | No | **[Exp]** Next start; RTX 40/50 2x–6x. On RTX 20/30 external DLL can break DLSS SR (`0xBAD00004`). |
| NVIDIA Reflex | Both | `settings.ini` `[picture]` `reflex` / `LARP_REFLEX` | `default`, `off`, `on`, `boost` | `on` | No | **[Safe]** Live; NVIDIA cards only. |
| Motion blur | Both | `settings.ini` `[picture]` `motion_blur` | `default`, `off`, `on` | `default` (title) | No | **[Safe]** Frame reset. |
| Motion blur limit | Both | `settings.ini` `[picture]` `motion_blur_limit` | `default`, `4`, `8`, `12`, `16`, `24`, `32` | `default` (`16`) | No | **[Safe]** Live. |
| Motion blur scale | Both | `settings.ini` `[picture]` `motion_blur_scale` | `default`, `0.25`, `0.5`, `0.75`, `1`, `1.5`, `2` | `default` (`1`) | No | **[Safe]** Live. |
| FG HUDLess / pacing / Reflex sleep | LARP | Env-only: `LARP_FG_HUDLESS`, `LARP_FG_PACE_MADE`, `LARP_REFLEX_SLEEP` | `0`, `1` | `1` / `1` / `1` | No | **[Exp]** Troubleshooting toggles; `LARP_REFLEX_SLEEP=0` untested on native Windows. |

## 4. Audio & DualSense Haptics (3 — no F10 audio menu exists in either runtime)
| Option | Runtime | Where it lives | Supported values | Default | Already in launcher | Notes & exposure |
|---|---|---|---|---|---|---|
| Lock audio heap | LARP | Env-only: `LARP_AUDIO_LOCK` | `0`, `1` | `0` | No | **[Safe]** VirtualLocks up to 1 GiB APU/XMA heap to prevent late-session audio crackle/drops. |
| DualSense USB haptics | LARP | Env-only: `LARP_DS_HAPTICS` | `0`/`off`, `1`/`on` | auto (USB PS5) | No | **[Safe]** Routes `PadHaptics` to DualSense ch 3–4 actuators (speaker muted); 1.0.2.1. |
| Haptics gain (dB) | LARP | Env-only: `LARP_HAPTICS_GAIN_DB` | float dB | `8.0` | No | **[Safe]** Gain for USB DualSense actuator stream. |

## 5. Input, Camera & Controls (16)
| Option | Runtime | Where it lives | Supported values | Default | Already in launcher | Notes & exposure |
|---|---|---|---|---|---|---|
| Input mode | LARP | `menu_style.ini` `controls` / `LARP_CONTROLS` (CNF: `bindings.ini` presence) | `auto`, `mnk`, `pad` | `auto` | No | **[Safe]** Next start; CNF enables MnK whenever `bindings.ini` exists. |
| Button prompts | LARP | `menu_style.ini` `prompts` / `LARP_PROMPTS` | `auto`, `xbox`, `playstation`, `keys` | `auto` | No | **[Safe]** Next start; `launch.ps1` hardcodes `auto` (locks F10). |
| PS5 adaptive triggers | LARP | `menu_style.ini` `ds_triggers` / `LARP_DS_TRIGGERS` | `auto`, `1`, `0` (env: `2`/`3` test) | `auto` | No | **[Safe]** Next start; `launch.ps1` hardcodes `1` (locks F10); 1.0.2.1. |
| DualSense lightbar & rumble style | LARP | Env-only: `LARP_DS_LIGHTBAR`, `LARP_DS_TRIGGER_RUMBLE` | `#RRGGBB`/`off`/`red`/`amber`/`magenta`/`white`; `wall` | dynamic; `0x26` vib | No | **[Safe]** Optional PS5 pad overrides. |
| Controls profile | LARP | `controls.ini` `profile` (classic F10 Controls tab) | `modern`, `classic`, `custom` | `modern` | No | **[Safe]** Classic PC remaps onto title's Default pad scheme. |
| Mouse sensitivity | Both | LARP: `controls.ini` `sensitivity` / `LARP_MOUSE_SENS`; CNF: `bindings.ini` `Sensitivity` | LARP `0.25..3` (classic `0.2..5`); CNF float | LARP `1.0`; CNF `0.135` | No | **[Safe]** Next start (live in classic F10). |
| Invert mouse Y | Both | LARP: `controls.ini` `invert_y` / `LARP_MOUSE_INVERT_Y`; CNF: `bindings.ini` `InvertY` | `0`, `1` | `0` | No | **[Safe]** Next start (live in classic F10). |
| Invert scroll wheel | LARP | `controls.ini` `wheel_invert` / `LARP_WHEEL_SCROLL_INVERT` | `0`, `1` | `0` | No | **[Safe]** Reverses weapon/radio wheel scroll. |
| First-person view | LARP | `settings.ini` `[picture]` `first_person` / `LARP_FIRST_PERSON` (`F7`) | `default`, `off`, `on` | `off` | No | **[Exp]** Live; hidden title view, build 1.0.2.1 only. |
| Vehicle auto-center | LARP | `controls.ini` `vehicle_auto_center` / `LARP_VEHICLE_AUTO_CENTER` | `1` (on), `auto` (1.5s), `0` (off) | `1` | No | **[Safe]** Build 1.0.2.1; next start. |
| Keyboard driving | LARP | `controls.ini` `keyboard_driving` / `LARP_KEYBOARD_DRIVING` | `0`, `1` | `0` | No | **[Safe]** Build 1.0.2.1; W/S gas/brake, Shift/Ctrl lean; next start. |
| Direct mouse camera | Both | LARP env-only: `LARP_MOUSE_CAMERA` (+ `_SENS`); CNF: `bindings.ini` `NativeAim`, `AimSensitivity` | `direct`/`stick`; rad/count (`0.00005..0.05`) | `direct` / `0.0015` | No | **[Safe]** 1:1 camera without stick accel; `stick` restores emulated R-stick. |
| Map/menu mouse | Both | LARP env-only: `LARP_MAP_MOUSE`; CNF: `bindings.ini` `MenuMouse` | `0`, `1` | `1` | No | **[Safe]** Cursor on world map/menus. |
| MnK extras (ADS/walk/melee/drag/vehicle) | LARP | `controls.ini` + `LARP_ADS_SENS`, `LARP_WALK_KEY`/`_SCALE`, `LARP_LMB_MELEE`, `LARP_STICK_DRAG_RANGE` | `0.1..2.0`; key/`0.1..0.95`; `0`/`1`; `50..5000`; `horn`/`radio_wheel`/`headlights` | `1.0`, off/`0.4`, `0`, `400` | No | **[Safe]** Not in F10 new-look rows; build 1.0.2.1 for ADS/melee. |
| Pilot-seat flight controls | LARP | `controls.ini` `flight_*`, `flight_mouse` / `LARP_FLIGHT_MOUSE` | Keys; `0`/`1` | unbound / `0` | No | **[Exp]** Docs: "Not yet verified in game"; 1.0.2.1 only. |
| Key bindings & sprint mode | Both | LARP: `controls.ini` (live rebind in classic F10); CNF: `bindings.ini` (`SprintMode`) | Key/Mouse1-5; CNF `SprintMode`=`click|hold|tap|holda` | Modern PC / CNF defaults | No | **[Safe]** Full action rebind table. |

## 6. HUD, Overlay, Memory, Language & Other (18 + 81 Untested)
| Option | Runtime | Where it lives | Supported values | Default | Already in launcher | Notes & exposure |
|---|---|---|---|---|---|---|
| UI language | LARP | `settings.ini` `[picture]` `language` / `LARP_LANGUAGE` / `--lang` | `default` (`auto`), `en`, `de`, `fr`, `pl`, `tr`, `zh-CN`, `zh-TW`, `es`, `pt-BR` | `auto` | No | **[Safe]** Live; affects F10 menu, overlay, advisor. |
| Ultrawide HUD placement | LARP | `settings.ini` `[picture]` `hud_placement` / `LARP_HUD_PLACEMENT` | `default`, `centered`, `screen edges` | `centered` | No | **[Exp]** Experimental ultrawide radar placement (F10 Display -> Other). |
| Ultrawide HUD scale | LARP | `settings.ini` `[picture]` `hud_scale` / `LARP_HUD_SCALE` | `default`, `50%`, `75%`, `100%`, `125%`, `150%` | `100%` | No | **[Exp]** Experimental bottom-left radar scale (F10 Display -> Other). |
| Perf overlay (start/live) | Both | `menu_style.ini` `perf_overlay` / `LARP_PERF_OVERLAY` (live `panel_shown` / `F9`) | `0` (off), `mini` (small), `1` (medium) | `0` | No | **[Safe]** `panel_shown` is F10 live-only; `perf_overlay` persists startup state. |
| Perf panel appearance (5) | LARP | `menu_style.ini` + `LARP_PANEL_CORNER`, `_SCALE`, `_OPACITY`, `_COLOR`, `_SMALL_DETAIL` | 4 corners; `50..150%`; `0..100%`; 10 themes; `1`/`0` | `top-left`, `100%`, `50%`, `black`, `1` | No | **[Safe]** Live in F10 HUD tab. |
| Startup advisor | LARP | `menu_style.ini` `advisor` / `LARP_NO_ADVISOR` (inverted) | `1` (on), `0` (off) | `1` | No | **[Safe]** Warns on 512 MiB shader heap / slow RAM. |
| F10 menu UI (3) | LARP | `menu_style.ini`: `style`, `see`, `text` (Export/Import/Restart = menu-only actions) | `classic`/`new`; `0..80%` (step 10); `small`/`medium`/`large`/`xlarge` | `classic`, `20%`, `small` | No | **[Safe]** Controls F10 overlay look only. |
| Stream budget (MB) | Both | `options.ini` `stream_budget` -> `--stream-budget`; LARP also `menu_style.ini` | `default`, `2000`..`6000` (options.ini: any int MB) | `default` (6236 SX / 3977 SS) | No | **[Safe]** Next start; key 8 GB VRAM crash fix (`2000`). |
| Card VRAM budget (MB) | LARP | `menu_style.ini` `card_budget` / CLI `--card-budget` | `default`, `4096`, `6144`, `8192`, `10240`, `12288` | `default` | No | **[Safe]** Next start; caps GPU memory target. |
| NVIDIA shader heap | Both | Driver profile via Admin `bin\larp.exe nv-profile --mb 1024|2048` (F10 Memory / `configure.ps1`) | `1024`, `2048` MiB (default 512) | 512 (driver) | Read-only check (`larp_nvidia.py`) | **[Safe]** Needs UAC Admin; required to avoid 5–10 min crashes on NVIDIA. |
| NVAPI CVV (ReBAR) | LARP | `settings.ini` `[picture]` `nvapi_cvv` / `LARP_CVV` | `default` (`off`), `off`, `on` | `off` | No | **[Exp]** Next start; opt-in fallback for RTX 20 / Win10 w/ ReBAR >256 MiB. |
| Pipeline cache dir | LARP | `settings.ini` `[layer]` `pipeline_cache_dir` / `LARP_PIPELINE_CACHE_DIR` (not in F10) | `default` or folder path (no `;`/`#` in ini) | `<cache>\pipelines` | No | **[Safe]** Next start; move ~6 GB cache to another NVMe. |
| Keep all graphics PSOs | LARP | `settings.ini` `[layer]` `keep_graphics_pipelines` / `LARP_KEEP_GRAPHICS_PIPELINES` (not in F10) | `default` (`off`), `off`, `on` | `off` | No | **[Exp]** **64 GB+ RAM only**; warns <64 GiB commit headroom. |
| Hot PSO / preload / mips tuning (4) | LARP | Env-only: `LARP_KEEP_DRAWN_PIPELINES`, `LARP_PIPELINE_WAIT_MS`, `LARP_KEPT_MIPS_MB`, `LARP_PRELOAD_THREADS` | `0`/`1`; ms (e.g. `8`); MiB; `low`/`medium`/`high`/`max`/`1..32` | `1`; `0`; auto (128–512); auto | No | **[Safe]** Advanced stutter/VRAM tuning (blocked by `launch.ps1`). |
| Skip intro / Bink movies | Both | `launch.ps1 -Intro` (omits `-skipToIIS`); LARP env: `LARP_SKIP_INTRO`, `LARP_SKIP_BINK` | `-Intro` flag; `0`/`1`; `0`/`1`/`all` | `-skipToIIS` on (`0` env) | No | **[Safe]** `LARP_SKIP_BINK=all` leaves looping menu backgrounds black. |
| Add-on licenses | CNF | `options.ini` `licenses` -> `LARP_OWNED` | `all`, `none`, `ultimate`, `vcp` (CSV) | `all` | No | **[Safe]** CNF only (`9PN4LLBR8RCH`, `9PLVSSH8849X`). |
| Mods & trainer bridge | LARP | Env-only: `LARP_NO_MODS`, `LARP_TRAINER` (+ `LARP_HOST_NAME`) | `0`/`1`; `0`/`1` (`launch.ps1` sets `1`) | `0` / `0` (`1` in `launch.ps1`) | No | **[Safe]** Native `mods\` loader & Z-ROX pad hold page. |
| Untested title graphics (81 keys) | Both | `settings.ini` `[untested]` (F10 tabs: Quality, Shadows, Textures, Water) | `default`, `low`/`medium`/`high`/`ultra`, switches, LOD floats | `default` (title) | No | **[Exp]** Effects on PC unverified (RT shadows, GI, water, LODs, VRS, mip bias); keep hidden or behind an Experimental toggle. |

> **Excluded (internal / bisect / Linux-only diagnostics)**: `LARP_LOG`, `LARP_D3D12_DEBUG`, `LARP_D3D12_DRED`, `LARP_DLSS_LOG`, `LARP_HAPTICS_LOG`, `LARP_PAD_EFFECTS_LOG`, `LARP_STACKS_AT_KILL`, `LARP_TITLE_WATCHDOG`, `LARP_AGILITY`, `LARP_BYTE_VIEWS`, `LARP_SHADER_REPLACE`, `LARP_NVIDIA_SHADOW_REPLACE`, `LARP_AMD_GLASS_PREPASS`, `LARP_LEAVE_OUT`, `LARP_MEMORY_ORPHANS`, `LARP_HOST_RAM_FLOOR_MB`, `LARP_OWNERLESS_VIEWS`, `LARP_OPT_*`, `LARP_FAST_HEAP_TABLES`, `LARP_TEXTURE_AT_CACHE`, `LARP_COPY_MEMO`, `LARP_WINE_NO_SPARSE`, `LARP_GUARD_HOT`, `LARP_WORKER_STACK_MB`, `LARP_PIPELINE_BLOBS`, `LARP_DSTORAGE_*`, `LARP_PRELOAD*`, `LARP_SDL_PATH`, `SDL_GAMECONTROLLERCONFIG`.
