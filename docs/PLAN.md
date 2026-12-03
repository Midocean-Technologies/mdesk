# mDesk — plan and status

## Current status (2026-12-01)

**v0.2.2 released** (pre-release; earlier: v0.2.1, v0.2.0, v0.1.0) on GitHub: `Midocean-Technologies/mdesk`, tag `v0.2.2`, with the
universal macOS dmg, Windows exe + msi, Ubuntu deb, app package and checksums. CI is green on macOS,
Windows and Ubuntu (build, unit tests, clippy, installers). Windows and Ubuntu agents have not yet
been run interactively on a real machine. Not installed on `f16.localhost`.

| Area | Status |
|---|---|
| Server: DocTypes, settings (global + per-employee), Frappe HR custom fields | ✅ built, tested |
| Check-in / breaks / check-out with IP rules, shift rules, WFH requests, Employee Checkin | ✅ built, tested |
| Device enrolment (codes), approval, HMAC-signed agent API, heartbeats, events | ✅ built, tested, verified over HTTP |
| Activity ingest, app/website rules (employee > department > everyone), reclassification | ✅ built, tested |
| Screenshots: upload, thumbnail, blur, private files, 7-day retention, Keep, delete | ✅ built, tested |
| Jobs: offline alert, auto check-out (offline / forgot), retention | ✅ built, tested (scheduler not running on the dev site) |
| Desk: Live Board, Day View, Screenshots, Attendance Register, Productivity report, workspace, side panel | ✅ built, checked in browser |
| Demo data generator | ✅ `mdesk.setup.demo.make_demo` / `refresh_live` |
| Desktop agent (Tauri): macOS | ✅ built; unit tests + e2e against mock **and** the real server |
| Desktop agent: Windows | ⚠️ implemented (idle, window, browser domain via UI Automation, screenshots, lock detection, per-machine NSIS/MSI with logon autostart); cross-compiles, links and passes clippy here; **never run on Windows** |
| Agent 0.2 (released v0.2.0) | ✅ single instance; approval picked up in ~10 s without restart; multi-use break labels; Wayland (GNOME) via the mDesk helper extension + screenshot portal — **Wayland never run on a real session** |
| Server 0.2 (released v0.2.0) | ✅ default shift fallback, multi-use breaks, App Review + manager classification + daily nudge, capabilities → issues/warnings; onboarding guide with screenshots |
| Desktop agent: Ubuntu (X11) | ⚠️ implemented (x11rb window/idle, screenshots, Wayland detection, .deb with XDG autostart, optional force-xorg script); only the OS module compile-checked; **Docker run blocked** (Docker Desktop image pulls hang) |
| CI | `.github/workflows/agent.yml` builds and tests on macOS / Windows / Ubuntu once the repo is pushed |
| Docs | ✅ `README.md` (GitHub), `docs/INSTALLATION.md`, `docs/USER_GUIDE.md`, `CHANGELOG.md` (v0.1.0 scope), `docs/RELEASING.md` |
| Releases | ✅ `.github/workflows/release.yml` (tag `v*` → draft GitHub Release: universal dmg, exe + msi, deb, app package, checksums), `scripts/release.py` (bump / check / notes) |
| Production readiness | ✅ app version 0.1.0; *Add my current IP* + `mdesk_proxy_hops` check for proxies; Live Board shows only people with a computer by default |
| Installers, signing, auto-update, tamper watchdog | ❌ P3 |

Tests: `bench --site mdesk-test.localhost run-tests --app mdesk` — 36 passing. Agent: `cargo test` — 24 passing;
Windows `cargo clippy --target x86_64-pc-windows-gnu -D warnings` clean.

## Next step

1. Ubuntu: get Docker Desktop pulling images again, then run `agent/dev/linux-docker.sh`
   (image → up → build → x → agent) against the test site with a new "Ubuntu Tester" employee.
2. Windows: run the agent on a real Windows 10/11 machine (or the CI build) — enrol, check in,
   activity, browser domain, screenshots, lock/unlock, installer autostart.
3. P3: Windows SYSTEM-service watchdog, macOS LaunchDaemon watchdog, signing, auto-update.

---

## Scope (approved 2026-12-01)

Requirements from the owner:

1. Check-in, check-out, lunch break management with IP restriction and shift timing.
2. Desktop monitoring: active hours, idle hours, hours spent.
3. Employees must not stop or manipulate the app; control by admin only.
4. Productive, unproductive and neutral hours.

Out of scope: keystroke logging, webcam photos, stealth mode, mobile apps, reading email/chat
content, payroll (Frappe HR does it).

### Measures

| Measure | Meaning |
|---|---|
| Time at work | check-in → check-out, minus breaks |
| Active time | the computer is in use (input within the idle limit) |
| Idle time | checked in, computer on, no input longer than the idle limit (default 5 min) |
| Offline time | checked in but no activity received (PC off, no network, agent stopped) |
| Productive / Unproductive / Neutral | active time by app or website category |
| Activity % | active ÷ time at work |
| Productivity % | productive ÷ active |

### Phases

| Phase | Delivers | Status |
|---|---|---|
| P0 Setup | app repo, test site, agent API contract, agent spike on macOS | ✅ |
| P1 Attendance | policies, networks, break types, enrolment + heartbeat, check-in/break/out rules, Employee Checkin, agent window, attendance register | ✅ |
| P2 Monitoring | activity, idle/offline, screenshots + retention, app/website rules, daily totals, live board, day view, screenshot manager, productivity report, employee self view | ✅ (see open items) |
| P3 Tamper-proofing & rollout | system service + watchdog, admin uninstall codes, signed installers (.pkg/.msi/.deb), MDM/GPO guide, auto-update, Windows + Ubuntu builds, pilot, install on f16 after backup | ❌ |
| Later (propose only) | idle-time reclaim with approval, mouse-jiggler detection, browser extension for exact URLs, time to ERPNext Timesheets, SaaS plan limits | — |

### Open items in P2
- Admin "reopen day" / manual corrections of check-in and check-out.
- Number cards on the workspace (checked in now, late today, offline now).
- Employee self view checked in the browser as an employee user (covered by tests only).
- Screenshot view audit log ("who viewed which screenshot").

### P3 notes
- macOS: LaunchAgent (KeepAlive) + LaunchDaemon watchdog; MDM PPPC profile for Screen Recording.
- Windows: service as LocalSystem launching the agent in the user session; MSI for Intune/GPO.
- Ubuntu: systemd unit; force the Xorg session on company machines.
- Code signing: Apple Developer ID + notarisation; Windows signing certificate.
