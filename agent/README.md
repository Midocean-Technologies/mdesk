# mDesk desktop agent

Tauri 2 app (Rust + plain HTML/CSS/JS) installed on employees' computers. It shows a small window
and a tray menu for **check-in, breaks and check-out**, and — only while the server says so — records
active/idle time, the app and website in use, and screenshots. The server contract is
[`../docs/AGENT_API.md`](../docs/AGENT_API.md).

## Prerequisites (macOS dev machine)

| Tool | How it was installed here |
|---|---|
| Rust (stable, 1.92+) | `brew install rustup && rustup default stable` — keg-only: `export PATH=/opt/homebrew/opt/rustup/bin:$PATH` |
| Node 24 (for the Tauri CLI only) | `export PATH=/opt/homebrew/opt/node@24/bin:$PATH` |
| Xcode command line tools | already present |
| Tauri CLI | `npm install` in this folder (`@tauri-apps/cli` v2, dev dependency) |

## Build and run

```bash
cd apps/mdesk/agent
npm install
npm run build:debug            # → src-tauri/target/debug/bundle/macos/mDesk.app
npm run build                  # release bundles (app, dmg; nsis/msi/deb on their own OS)
(cd src-tauri && cargo test)   # unit tests
```

Run the debug app against the mock server (no Frappe needed):

```bash
python3 dev/mock_server.py --port 8765 --skew 900      # terminal 1; enrol code TEST-CODE
MDESK_DEV=1 MDESK_DATA_DIR=/tmp/mdesk-dev \
  src-tauri/target/debug/bundle/macos/mDesk.app/Contents/MacOS/mdesk-agent   # terminal 2
```

Enter `http://127.0.0.1:8765` and `TEST-CODE` in the window. Against the real test site use
`http://mdesk-test.localhost:8004` and a code from *Devices → Connect a computer* (or *Day View → Connect a computer* as the employee).

Automated end-to-end run (enrol → policy → clock-skew retry → check-in → ~1 min of activity →
Lunch break → check-out → upload): `./dev/e2e.sh`. It uses a generated image instead of the real
screen and never triggers OS permission prompts.

`ui/index.html?demo=working|break|enrol|policy|pending` opened in a normal browser shows each screen
with demo data (layout checks only).

### Dev-only switches (debug build **and** `MDESK_DEV=1`; ignored in release builds)

| Variable | Effect |
|---|---|
| `MDESK_DATA_DIR` | Use this folder instead of the app data folder |
| `MDESK_DEV_SCRIPT` | Run scripted steps (see `src/dev.rs`), used by `dev/e2e.sh` |
| `MDESK_NO_PROMPT=1` | Never trigger the screen-recording prompt |
| `MDESK_FAKE_SCREEN=1` | Screenshot a generated image instead of the screen |
| (any) | Tray menu gets *Quit (dev only)* |

## Where data lives

App data folder (`~/Library/Application Support/app.mdesk.agent` on macOS,
`%APPDATA%\app.mdesk.agent` on Windows, `~/.local/share/app.mdesk.agent` on Linux):

| File | Content |
|---|---|
| `agent.json` | server URL, device id, device secret, employee — mode 0600 |
| `segments.jsonl` | activity segments waiting to upload (max 50 000) — mode 0600 |
| `shots/<id>.jpg` + `.json` | screenshots waiting to upload (max 200) — mode 0600 |

## How it behaves

- **Heartbeat** every `config.heartbeat_seconds` (and right after any action); the reply drives the
  window, the tray and `config.track_now`.
- **Tracking only while `track_now`**: a sample every `sample_seconds` (OS idle time, frontmost app,
  window title, browser domain). A sample is *active* when idle time < `idle_threshold_seconds`.
  Samples merge into segments of one app/title/domain, at most 60 s; uploaded in batches of ≤ 500
  every `upload_seconds`, with ids so re-sending is safe. Offline → queued on disk, retried with
  back-off (30 s → 5 min).
- **Screenshots**: one at a random moment inside each `screenshot_interval_seconds` window, every
  monitor, resized to ≤ 1920 px, JPEG quality 60. Skipped (and reported) when the permission is
  missing.
- **Clock**: every reply's `server_time` updates `offset`; all timestamps sent are server-corrected.
  A `clock_skew` reply is retried once with the corrected clock. A wall clock set backwards by more
  than a minute is reported as a `clock_changed` event.
- **Events**: `agent_started` on launch, `permission_missing` / `permission_restored` when OS
  permissions change, `session_locked` / `session_unlocked` (Windows), `agent_stopping` on a dev
  quit.
- **No Quit** in release builds; closing the window only hides it. Stopping the agent for real is
  the installer's / admin's job (P3: LaunchAgent with KeepAlive, see
  `packaging/macos/app.mdesk.agent.plist`, Windows service, systemd unit).

## Windows

- **Implemented** (`src/os/windows.rs`): idle time (`GetLastInputInfo` / `GetTickCount`),
  foreground window title + process image (`QueryFullProcessImageNameW`) with friendly names
  (`chrome.exe` → Google Chrome, `msedge.exe` → Microsoft Edge, `Code.exe` → Code, UWP apps → their
  window title), browser domain from the address bar through UI Automation for Chrome / Edge /
  Brave / Vivaldi / Opera / Firefox (domain only, 1.5 s timeout, cached 30 s), screenshots via
  `xcap`, hostname, hashed `MachineGuid`, OS version from the registry (Windows 11 detected by
  build ≥ 22000), session lock / unlock (input desktop ≠ `Default`) → `session_locked` /
  `session_unlocked` events and no screenshots while locked. Permissions are reported as granted.
- **Installer**: NSIS `installMode: perMachine` (Program Files, needs admin) with
  `packaging/windows/nsis-hooks.nsh`, and an MSI with `packaging/windows/autostart.wxs`. Both add
  `HKLM\Software\Microsoft\Windows\CurrentVersion\Run\mDesk`, so the agent starts at every user's
  logon and a standard user can neither remove the value nor uninstall the app.
- **Cross-check from macOS** (no Windows machine here; CI builds the real installers):

  ```bash
  rustup target add x86_64-pc-windows-gnu && brew install mingw-w64
  cd src-tauri
  cargo check  --target x86_64-pc-windows-gnu --all-targets
  cargo clippy --target x86_64-pc-windows-gnu --all-targets
  cargo build  --target x86_64-pc-windows-gnu --features custom-protocol   # links mdesk-agent.exe
  ```

- **Still P3**: a SYSTEM service (watchdog) that restarts a killed agent in the user's session
  (`CreateProcessAsUser`) and reports the kill; today a user can end the process in Task Manager
  (it comes back at the next logon, and the server logs the gap as offline time).

## Ubuntu (X11)

- **Implemented** (`src/os/linux.rs`, pure-Rust `x11rb`): active window from `_NET_ACTIVE_WINDOW`,
  title from `_NET_WM_NAME` / `WM_NAME`, app from `_NET_WM_PID` → `/proc/<pid>/comm` or `WM_CLASS`
  (friendly names as on Windows), idle time from MIT-SCREEN-SAVER `ms_since_user_input`,
  screenshots via `xcap`, `/etc/machine-id` (hashed), hostname, `PRETTY_NAME` from `/etc/os-release`.
- **Wayland** (`XDG_SESSION_TYPE=wayland` or `WAYLAND_DISPLAY`): no window / idle / screenshots;
  the agent reports `session_type = "wayland"` and `screen_recording = false`, the server shows
  "log in with Ubuntu on Xorg" and refuses check-in when *block if monitoring unavailable* is on.
  `packaging/linux/force-xorg.sh` (installed at `/usr/share/mdesk/force-xorg.sh`, never run by the
  package) lets an admin set `WaylandEnable=false` in `/etc/gdm3/custom.conf`.
- **Browser domain**: TODO (no portable API; AT-SPI is the likely route).
- **Package**: `.deb` with `/usr/bin/mdesk-agent` and `/etc/xdg/autostart/mdesk.desktop`
  (starts at every user's login). Depends on webkit2gtk-4.1, GTK 3, `libayatana-appindicator3-1`,
  `libxdo3`.
- **Build dependencies** (Ubuntu 24.04, also in `dev/docker/Dockerfile` and CI):
  `libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev
  libssl-dev pkg-config libpipewire-0.3-dev libspa-0.2-dev libclang-dev clang libxcb1-dev
  libxcb-randr0-dev libxrandr-dev libdbus-1-dev libgbm-dev libegl-dev libwayland-dev`.
- **Docker run** (Xvfb + openbox + xterm/xclock): `dev/linux-docker.sh image | up | build | x |
  agent "<steps>" | down`; `@CODE@` in the steps is replaced inside the container from
  `$MDESK_CODE_FILE`, so the enrolment code is never printed.
- **Still P3**: a systemd user service with `Restart=always` (autostart entries can be disabled
  per user), session lock events.

## macOS permissions

| Permission | Why | Without it |
|---|---|---|
| Screen Recording | screenshots and other apps' window titles | no screenshots, titles empty; reported as `screen_recording_missing` |
| Automation (per browser) | read the active tab's URL (domain only) via AppleScript | no domain; macOS asks the first time |
| Accessibility | not required today; reported for information | — |

The window's *Open Settings* button opens the Screen Recording pane. On managed Macs these are
pre-approved with an MDM PPPC profile (P3).

## Status per OS

✅ done · ⚠️ partly · ❌ not yet. "Compiled" and "Unit tests" = on this Mac or on GitHub CI; "Run-tested" = the agent actually ran against a server.

| | macOS | Windows | Ubuntu (X11) |
|---|---|---|---|
| Idle time | ✅ IOKit | ✅ GetLastInputInfo | ✅ MIT-SCREEN-SAVER (❌ on Wayland) |
| Active app + title | ✅ CGWindowList | ✅ Win32 + friendly names | ✅ EWMH + /proc (❌ on Wayland) |
| Browser domain | ✅ AppleScript (not Firefox) | ✅ UI Automation (Chrome, Edge, Firefox, …) | ❌ TODO |
| Screenshots | ✅ xcap, permission checked | ✅ xcap, skipped while locked | ✅ xcap (❌ on Wayland → issue) |
| Session lock events | ❌ TODO | ✅ | ❌ TODO |
| Autostart for all users | ⚠️ LaunchAgent template, not installed | ✅ HKLM Run (NSIS + MSI) | ✅ /etc/xdg/autostart |
| Watchdog / service | ❌ P3 | ❌ P3 (SYSTEM service) | ❌ P3 (systemd) |
| Compiled | ✅ | ✅ GitHub CI (MSVC) + local cross-check | ✅ GitHub CI (Ubuntu 24.04) |
| Unit tests run | ✅ 24 | ✅ GitHub CI | ✅ GitHub CI |
| Run-tested end to end | ✅ mock server + real server | ❌ not yet on a real PC | ❌ not yet on a real machine |
| Installer built | ✅ universal `.dmg` (release v0.1.0) | ✅ `.exe` + `.msi` (release v0.1.0) | ✅ `.deb` (release v0.1.0) |

## CI

`.github/workflows/agent.yml` (repo root): macOS (latest), Windows, Ubuntu 24.04 → `cargo test`,
`cargo clippy -D warnings`, `npm run tauri -- build --debug --bundles …`, bundles uploaded as
artifacts. Runs once the branch is pushed.

## Not done yet (P3 and later)

Code signing / notarisation, the watchdog services above, MDM / GPO deployment profiles,
auto-update, single-instance guard, keychain / DPAPI storage for the device secret, browser domain
on Linux, session lock on macOS / Linux, mouse-jiggler detection (later phase).
