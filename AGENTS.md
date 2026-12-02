# AGENTS.md — mDesk

Operating manual for **any** AI coding agent or developer working on this repository. It is
tool-neutral: the scope, rules and discipline are the same whichever tool you use.

Read before doing anything, in this order:

1. **This file** — how we work and the rules that are not negotiable.
2. [`docs/PLAN.md`](docs/PLAN.md) — the approved plan, scope, phases and **current status**.
3. [`docs/DECISIONS.md`](docs/DECISIONS.md) — decisions already made with the owner. Do not reopen them.
4. [`docs/AGENT_API.md`](docs/AGENT_API.md) — the contract between the desktop agent and the server.
5. [`agent/README.md`](agent/README.md) when you touch the desktop agent.
6. User-facing docs to keep in step with behaviour changes: [`docs/INSTALLATION.md`](docs/INSTALLATION.md),
   [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md), [`CHANGELOG.md`](CHANGELOG.md).

If anything here conflicts with an instruction from the owner in your current session, the owner
wins. Record the new decision in `docs/DECISIONS.md` and update this file.

---

## 1. What this project is

**mDesk** (`mdesk`) is a Frappe / ERPNext / Frappe HR **v16** app for employee attendance and
desktop monitoring (in the space of DeskTime, Time Doctor, Workfolio), plus a desktop agent for
macOS, Windows and Ubuntu.

- Check-in, breaks and check-out from the desktop agent, with **IP restriction** and **shift
  timing** rules; every action also writes a Frappe HR *Employee Checkin*, so HR attendance and
  payroll keep working.
- Activity (active / idle / offline time), apps and website domains, screenshots, and
  productive / unproductive / neutral classification.
- The employee can't stop or manipulate the agent on company devices; on personal devices
  stopping it is detected and alerted (see D2, D5).
- **Owner:** Midocean. Tenant-agnostic so it can be sold (one Frappe site per customer).

## 2. Non-negotiable working rules

1. **Plan before code.** New features: plan → owner approval → build. Stay inside the current
   phase (`docs/PLAN.md`); propose anything else, don't build it.
2. **Do not reopen decisions** in `docs/DECISIONS.md`; ask if you think one is wrong.
3. **Never run destructive commands on uncommitted work.** `git status` before any `rm`, `mv`,
   `git checkout --`, `git reset`. Never chain a move and a delete.
4. **Git:** GitHub `Midocean-Technologies/mdesk`, default branch `main` (public repository).
   Work on a feature branch for larger changes. **Commit only when the owner asks. Never push or
   tag** unless asked. Releases: [`docs/RELEASING.md`](docs/RELEASING.md).
5. **`f16.localhost` is a restored production copy.** mDesk is **not** installed there. Install it
   only when the owner asks, and back up first (`bench --site f16.localhost backup`).
6. **Secrets:** never print or commit passwords, device secrets or tokens. Local logins are in
   `setup-logs/mdesk/` at the bench root.
7. **Privacy by design (product rule):** no keystroke content, no webcam, no stealth mode; on
   personal devices nothing is recorded outside check-in → check-out. Don't add features that
   break this without an owner decision.
8. **Done means verified:** tests pass, ruff clean, `node --check` passes, migrate clean, UI
   checked in a browser. Report failures with output.
9. **Every behaviour change gets a test.** Fix the code, not the test, unless the test is wrong.

## 3. Architecture

```
agent/                       Desktop agent (Tauri 2 + Rust, plain HTML UI) — see agent/README.md
docs/                        PLAN, DECISIONS, AGENT_API
mdesk/
  hooks.py                   install hooks, permission hooks, scheduler
  api/agent.py               guest endpoints for the agent (HMAC-signed, see AGENT_API.md)
  api/desk.py                endpoints for desk pages (live board, day view, screenshots)
  services/                  business logic — controllers stay thin
    settings.py              effective settings: global (mDesk Settings) + Employee overrides
    network.py               IP rules (office networks, per-employee networks, WFH requests)
    shift.py                 shift window + break rules (Frappe HR Shift Type / Assignment)
    workday.py               check-in / breaks / check-out state machine, totals
    activity.py              segment ingest, app/website rules, reclassification
    screenshots.py           upload, thumbnail, blur, retention
    devices.py               enrolment codes, request signing, heartbeats
    access.py                who sees whose data (+ permission hooks)
    events.py                agent events (health / tamper log) + manager notifications
    jobs.py                  scheduled: offline alerts, auto check-out, retention
  setup/                     install / migrate (roles, custom fields, defaults), demo data
  mdesk/                     the single Frappe module "mDesk": DocTypes, pages, reports, workspace
  public/                    mdesk.bundle.js / .css (shared desk helpers, timeline, viewer)
  tests/                     integration tests + shared fixtures (tests/utils.py)
```

### Naming (never break)
| Thing | Rule | Example |
|---|---|---|
| DocTypes, roles | prefix `mDesk ` | `mDesk Work Day`, `mDesk Admin` |
| Custom fields, site config keys | prefix `mdesk_` | `Employee.mdesk_tracking_mode`, `mdesk_proxy_hops` |
| Pages | `mdesk-…` | `mdesk-live`, `mdesk-day`, `mdesk-screenshots` |
| Frappe module | one module only: `mDesk` | — |

### Backend rules
- DocType schema changes in developer mode on `mdesk-test.localhost` (form or a script that saves
  the `DocType` doc); the exported JSON is the source. Navigation records (Workspace, Sidebar,
  Dock, Desktop Icon, Pages, Reports) are exported the same way.
- **Status fields change only through actions** (`workday.check_in`, `mDesk Device.approve`, …).
  Actions set `doc.flags.mdesk_action`, save, and reset the flag in `finally`.
- The server decides time (its own clock) and location (the IP it sees). Never trust agent clock
  or agent-reported IP for attendance.
- Activity is placed by the segment **midpoint**; screenshots by `taken_at`; never by arrival time.
- Desk GET endpoints must not write (two concurrent refreshes deadlocked once); use
  `workday.live()` / `workday.totals()` for fresh numbers.
- Custom fields live in `setup/custom_fields.py`; setup is idempotent and runs on every migrate.
- Wrap user-facing strings in `_()` / `__()`; escape user text in HTML (`mdesk.esc`).

### Tests
- `frappe.tests.IntegrationTestCase`, roll back in `tearDown`, fixtures in `tests/utils.py`.
- Tests use fixed past dates (`tests/utils.DAY`) and pass `at=` to services; never depend on the
  wall clock.
- Rule cache lives in Redis: call `reset_caches()` in setUp/tearDown.
- Run on `mdesk-test.localhost` only.

## 4. Environment (this machine)

| Item | Value |
|---|---|
| Bench | `/Users/sagarbhogayata/f16` (not a git repo; this app is `apps/mdesk`) |
| Dev / test site | `mdesk-test.localhost` — frappe + erpnext + hrms + mdesk, developer mode, demo company "mDesk Demo", demo data |
| Serve | `bench --site mdesk-test.localhost serve --port 8004` (needs the bench Redis servers) |
| Agent toolchain | Rust via Homebrew rustup: `export PATH=/opt/homebrew/opt/rustup/bin:$PATH`; Node 24: `/opt/homebrew/opt/node@24/bin` |

```bash
cd /Users/sagarbhogayata/f16 && export PATH=/opt/homebrew/opt/node@24/bin:$PATH
bench --site mdesk-test.localhost migrate
bench build --app mdesk
bench --site mdesk-test.localhost run-tests --app mdesk
bench --site mdesk-test.localhost execute mdesk.setup.demo.make_demo --kwargs "{'confirm': 1}"
bench --site mdesk-test.localhost execute mdesk.setup.demo.refresh_live --kwargs "{'confirm': 1}"

cd apps/mdesk
uvx ruff@0.14.10 check --select I --fix mdesk && uvx ruff@0.14.10 check mdesk && uvx ruff@0.14.10 format mdesk
for f in $(find mdesk -name "*.js" -not -path "*/dist/*"); do node --check "$f"; done
(cd agent/src-tauri && cargo test)
```

## 5. Gotchas already hit

- **`frappe.set_user()` clears `form_dict`**: read the request payload first. Restore the original
  user (Guest) in `finally`, or a session could be saved for a guest request.
- **Frappe HR returns the default shift for any time of day**: check the shift window yourself
  (`services/shift.current_shift`).
- **A new enrolment code must remove the old secret** (`remove_encrypted_password`); setting a
  Password field to None via `db.set_value` leaves `__Auth` untouched.
- **`frappe.local` isn't reset between tests**: only cache per request when `frappe.request` is set.
- **Employee Checkin duplicates are per log type**: IN and OUT at the same second are fine.
