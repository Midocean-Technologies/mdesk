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

Automated end-to-end run: `./dev/e2e.sh` — enrol while the mock keeps the device *Pending
Approval* → the mock "admin" approves → the agent picks it up within 10 s **without a restart**
→ check-in → activity → the multi-use Tea break twice + Lunch → check-out → upload; then a restart
(clock-skew retry) and a **second launch** that must hand over to the running agent and exit. It
uses a generated image instead of the real screen and never triggers OS permission prompts.
`POST /_mock/approve` approves pending devices by hand when you run the mock yourself
(`--pending`).

`ui/index.html?demo=working|break|enrol|policy|pending|picker|wayland|reconnect` opened in a
normal browser shows each screen with demo data (layout checks only).

### Dev-only switches (debug build **and** `MDESK_DEV=1`; ignored in release builds)

| Variable | Effect |
|---|---|
| `MDESK_DATA_DIR` | Use this folder instead of the app data folder, **and** a single-instance key of its own, so a dev run works next to an installed agent |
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

- **Single instance**: a second launch (autostart + a click, Finder, Start menu…) doesn't start a
  second agent; it hands over to the running one, which shows its window
  (`tauri-plugin-single-instance`: a Unix socket in `/tmp` on macOS, a named mutex on Windows, a
  D-Bus name on Linux). On macOS a click on the app while it runs (Dock / Finder / Launchpad,
  `RunEvent::Reopen`) also shows the window.
- **Heartbeat** every `config.heartbeat_seconds` (and right after any action); the reply drives the
  window, the tray and `config.track_now`. **Until the server says Approved** (right after
  enrolment and while *Pending Approval*) the agent sends one every **10 s**, so an approval shows
  up within seconds — window, tray and tracking switch over with no restart.
- **Re-enrolment without restart**: when the server answers `auth_failed` / `device_revoked`
  (new code issued, device removed or blocked) the window shows *Connect again*, which forgets the
  device (keeps the server address) and opens the enrol screen. A new enrolment always starts with
  a clean state (no leftover `track_now` from the old device).
- **Monitoring**: every heartbeat reports `capabilities` (`screenshots`, `active_window`, `idle`).
  The server answers with blocking `monitoring.issues` and non-blocking `monitoring.warnings`
  (codes); the window words them itself, with a fix-it hint (amber = blocks check-in, blue = only
  a warning).
- **Breaks**: the picker and tray show *Tea · 20 min left today* for multi-use breaks
  (`allow_multiple`, `remaining_minutes`), *Lunch (45 min)* for single ones, and disable a break
  with nothing left; the running break shows its limit from `current_break.max_minutes`.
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
- **Events**: `agent_started` on launch, `permission_missing` / `permission_restored` when screen
  recording changes (accessibility is informational only), `session_locked` /
  `session_unlocked` (Windows; Linux via the desktop's ScreenSaver D-Bus service),
  `agent_stopping` on a dev quit.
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

## Ubuntu

### X11 (Xorg session)

- `src/os/linux.rs`, pure-Rust `x11rb`: active window from `_NET_ACTIVE_WINDOW`, title from
  `_NET_WM_NAME` / `WM_NAME`, app from `_NET_WM_PID` → `/proc/<pid>/comm` or `WM_CLASS` (friendly
  names as on Windows), idle time from MIT-SCREEN-SAVER `ms_since_user_input`, screenshots via
  `xcap`, `/etc/machine-id` (hashed), hostname, `PRETTY_NAME` from `/etc/os-release`.

### Wayland (agent 0.2; Ubuntu 24.04 GNOME, best effort KDE)

Everything goes over the D-Bus session bus (`src/os/desktop_bus.rs`, `ashpd` / `zbus`, pure Rust —
no new system packages):

| | GNOME (Ubuntu) | KDE Plasma | If it doesn't work |
|---|---|---|---|
| Idle time | `org.gnome.Mutter.IdleMonitor` `GetIdletime` | `org.freedesktop.ScreenSaver` `GetSessionIdleTime` | `capabilities.idle = false` → warning `idle_unavailable`; tracked time counts as active |
| Window in front | **mDesk GNOME Shell extension** (below) | ❌ no API | `capabilities.active_window = false` → warning `active_window_unavailable`; activity counted without an app |
| Screenshots | xdg-desktop-portal *Screenshot*, non-interactive | same portal | refused / no portal → `screen_recording = false` → issue `screen_recording_missing` |
| Lock state | `org.gnome.ScreenSaver` `GetActive` | `org.freedesktop.ScreenSaver` `GetActive` | no lock events |

- **The extension** `mdesk-helper@mdesk.app` (`packaging/linux/gnome-extension/`, GNOME 45+ ES
  module) owns the bus name `app.mdesk.Helper` and exports **one** method, `FocusedWindow`, that
  returns the focused window's WM_CLASS (the app id on Wayland), title and pid. Nothing else. The
  `.deb` installs it in `/usr/share/gnome-shell/extensions/`. If it's installed but not enabled,
  the agent runs `gnome-extensions enable mdesk-helper@mdesk.app` once for the current user;
  GNOME on Wayland loads it at the next login. For all users at once an admin runs
  `sudo /usr/share/mdesk/enable-gnome-extension.sh [--lock]` (dconf system database; never run by
  the package).
- **Screenshots**: one portal request per shot captures the whole desktop (all monitors in one
  image, then resized to ≤ 1920 px). The agent first registers the host app id `app.mdesk.agent`
  (`org.freedesktop.host.portal.Registry`, xdg-desktop-portal ≥ 1.19; Ubuntu 24.04 has 1.18, so
  there it's skipped) so the desktop can remember the answer; the `.deb` adds a hidden
  `app.mdesk.agent.desktop` for that. The PNG the portal writes (GNOME: `~/Pictures/Screenshots`)
  is read and **deleted immediately** — only a fresh image file is ever deleted. GNOME asks the
  employee the first time; if they refuse, *Allow screenshots* in the window asks again. xcap
  isn't used on Wayland: it lists monitors through wlroots-only protocols and calls the portal once
  per monitor.
- `session_type` is reported as `wayland` with the real capabilities; Wayland itself is no longer
  an issue. `packaging/linux/force-xorg.sh` stays available for admins who prefer Xorg.
- **Not run on a real GNOME/KDE Wayland session yet** (no Linux desktop here): compile-checked
  from macOS and built + unit-tested by the Ubuntu CI job only.

### Package, build, Docker

- **Package**: `.deb` with `/usr/bin/mdesk-agent`, `/etc/xdg/autostart/mdesk.desktop` (starts at
  every user's login), the GNOME extension, `/usr/share/mdesk/{force-xorg.sh,enable-gnome-extension.sh}`
  and the hidden `app.mdesk.agent.desktop`. Depends on webkit2gtk-4.1, GTK 3,
  `libayatana-appindicator3-1`, `libxdo3`.
- **Build dependencies** (Ubuntu 24.04, also in `dev/docker/Dockerfile` and CI):
  `libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev
  libssl-dev pkg-config libpipewire-0.3-dev libspa-0.2-dev libclang-dev clang libxcb1-dev
  libxcb-randr0-dev libxrandr-dev libdbus-1-dev libgbm-dev libegl-dev libwayland-dev` (unchanged
  in 0.2).
- **Docker run** (Xvfb + openbox + xterm/xclock): `dev/linux-docker.sh image | up | build | x |
  agent "<steps>" | down`; `@CODE@` in the steps is replaced inside the container from
  `$MDESK_CODE_FILE`, so the enrolment code is never printed.
- **Compile-check the Linux `os/` module from macOS**: a throw-away crate that includes
  `src/os/mod.rs` by `#[path]` with the same Linux dependencies (x11rb, ashpd, pollster, image),
  `cargo clippy --target x86_64-unknown-linux-gnu --tests` (the full app needs GTK/WebKit, so CI
  builds it).
- **Still P3**: a systemd user service with `Restart=always` (autostart entries can be disabled
  per user).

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

| | macOS | Windows | Ubuntu X11 | Ubuntu Wayland (GNOME) |
|---|---|---|---|---|
| Idle time | ✅ IOKit | ✅ GetLastInputInfo | ✅ MIT-SCREEN-SAVER | ⚠️ Mutter IdleMonitor (KDE: ScreenSaver) — not run yet |
| Active app + title | ✅ CGWindowList | ✅ Win32 + friendly names | ✅ EWMH + /proc | ⚠️ needs the mDesk Shell extension — not run yet |
| Browser domain | ✅ AppleScript (not Firefox) | ✅ UI Automation | ❌ TODO | ❌ TODO |
| Screenshots | ✅ xcap, permission checked | ✅ xcap, skipped while locked | ✅ xcap | ⚠️ portal, file deleted at once — not run yet |
| Session lock events | ❌ TODO | ✅ | ⚠️ ScreenSaver D-Bus (not run yet) | ⚠️ same |
| Single instance | ✅ (e2e: second launch hands over) | ✅ compiled | ✅ compiled (CI) | ✅ compiled (CI) |
| Approval without restart | ✅ (e2e) | ✅ same code | ✅ same code | ✅ same code |
| Autostart for all users | ⚠️ LaunchAgent template, not installed | ✅ HKLM Run (NSIS + MSI) | ✅ /etc/xdg/autostart | ✅ same |
| Watchdog / service | ❌ P3 | ❌ P3 (SYSTEM service) | ❌ P3 (systemd) | ❌ P3 |
| Compiled | ✅ | ✅ GitHub CI (MSVC) + local cross-check (GNU) | ✅ GitHub CI | ✅ GitHub CI + local `os/` check |
| Unit tests run | ✅ 29 (this Mac) | ✅ GitHub CI | ✅ GitHub CI | ✅ GitHub CI (pure logic only) |
| Run-tested end to end | ✅ mock server + real server | ❌ not yet on a real PC | ❌ not yet on a real machine | ❌ not yet on a real machine |
| Installer built | ✅ universal `.dmg` (release v0.1.0) | ✅ `.exe` + `.msi` (release v0.1.0) | ✅ `.deb` (release v0.1.0) | — |

## CI

`.github/workflows/agent.yml` (repo root): macOS (latest), Windows, Ubuntu 24.04 → `cargo test`,
`cargo clippy -D warnings`, `npm run tauri -- build --debug --bundles …`, bundles uploaded as
artifacts. Runs once the branch is pushed.

## Not done yet (P3 and later)

Code signing / notarisation, the watchdog services above, MDM / GPO deployment profiles,
auto-update, keychain / DPAPI storage for the device secret, browser domain on Linux, the window
in front on KDE Wayland, session lock on macOS, mouse-jiggler detection (later phase).
