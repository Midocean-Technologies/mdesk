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
npm run build                  # release bundles (app, dmg; msi/deb on their own OS)
(cd src-tauri && cargo test)   # unit tests
```

Run the debug app against the mock server (no Frappe needed):

```bash
python3 dev/mock_server.py --port 8765 --skew 900      # terminal 1; enrol code TEST-CODE
MDESK_DEV=1 MDESK_DATA_DIR=/tmp/mdesk-dev \
  src-tauri/target/debug/bundle/macos/mDesk.app/Contents/MacOS/mdesk-agent   # terminal 2
```

Enter `http://127.0.0.1:8765` and `TEST-CODE` in the window. Against the real test site use
`http://mdesk-test.localhost:8004` and a code from *My mDesk → Add this computer*.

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
  permissions change, `agent_stopping` on a dev quit.
- **No Quit** in release builds; closing the window only hides it. Stopping the agent for real is
  the installer's / admin's job (P3: LaunchAgent with KeepAlive, see
  `packaging/macos/app.mdesk.agent.plist`, Windows service, systemd unit).

## macOS permissions

| Permission | Why | Without it |
|---|---|---|
| Screen Recording | screenshots and other apps' window titles | no screenshots, titles empty; reported as `screen_recording_missing` |
| Automation (per browser) | read the active tab's URL (domain only) via AppleScript | no domain; macOS asks the first time |
| Accessibility | not required today; reported for information | — |

The window's *Open Settings* button opens the Screen Recording pane. On managed Macs these are
pre-approved with an MDM PPPC profile (P3).

## Status per OS

| | macOS | Windows | Ubuntu |
|---|---|---|---|
| Idle time | ✅ IOKit (`user-idle`) | ✅ GetLastInputInfo (not run yet) | ✅ X11 / ❌ Wayland |
| Active app + title | ✅ CGWindowList (`active-win-pos-rs`) | ✅ (not run yet) | ✅ X11 / ❌ Wayland |
| Browser domain | ✅ Chrome, Edge, Brave, Arc, Vivaldi, Opera, Safari (not Firefox) | ❌ TODO (UI Automation) | ❌ TODO |
| Screenshots | ✅ `xcap`, permission checked first | ✅ `xcap` (not run yet) | ✅ X11 / ❌ Wayland → `wayland_session` |
| Permissions check | ✅ CGPreflightScreenCaptureAccess, AXIsProcessTrusted | n/a | Wayland → reported missing |
| Autostart / watchdog | template plist only | ❌ TODO (service) | ❌ TODO (systemd) |
| Built and tested | ✅ unit tests + `dev/e2e.sh` | ❌ not compiled yet | ❌ not compiled yet |

Windows and Linux code compiles only on those OSes (behind `cfg`) and has not been built yet.

## Not done yet

Code signing / notarisation, installers that register the LaunchAgent / service, auto-update,
single-instance guard, keychain storage for the secret, session lock/unlock events, mouse-jiggler
detection (later phase).
