# mDesk — decisions

Decisions made with the owner (Midocean). Do not reopen them; ask if you think one is wrong.
Newest at the bottom.

| # | Date | Decision |
|---|---|---|
| D1 | 2026-12-01 | **Name: mDesk** (`mdesk`). Separate app from Implement Hub; tenant-agnostic so it can be sold. DocType/role prefix `mDesk `, field/config prefix `mdesk_`, one module `mDesk`. |
| D2 | 2026-12-01 | **Employees may use personal devices** as well as company devices. Each device is marked Company or Personal. On personal devices uninstalling can't be prevented, so mDesk relies on "no agent, no check-in" plus offline / permission alerts. |
| D3 | 2026-12-01 | **Screenshots are kept 1 week by default**, configurable (`screenshot_retention_days`). Admins can delete screenshots (one, many, or a day) and mark any as **Keep** so the nightly clean-up skips them. |
| D4 | 2026-12-01 | **Personal devices always track only between check-in and check-out**, whatever the tracking setting (privacy and legal risk). |
| D5 | 2026-12-01 | **Employee self view** (own timeline, own screenshots): two settings, each with a **global default and a per-employee override** (Use Global Setting / Yes / No). Default: both on. |
| D6 | 2026-12-01 | **Tracking window is a setting**, global with per-employee override: *Check-in to Check-out* (default), *Shift Hours*, *Always* (company devices only). Time outside check-in is shown as "Outside work time" and never counts toward attendance or productivity. *Pause tracking during breaks* is a separate setting (default on). |
| D7 | 2026-12-01 | **Built on Frappe HR** (Employee, Shift Type / Assignment, Employee Checkin, Attendance Request for work from home). Requires `erpnext` and `hrms`. |
| D8 | 2026-12-01 | **Desktop agent: Rust + Tauri 2**, plain HTML UI. Lives in this repo under `agent/` (one repo keeps the API contract and both sides in step). |
| D9 | 2026-12-01 | **New devices need admin approval** before they can check in (setting `require_device_approval`, default on). |
| D10 | 2026-12-01 | The owner approved the plan and asked to **start development directly** ("I would like to see product"), so the separate clickable prototype step was skipped for v1; the working product on `mdesk-test.localhost` serves as the review. |
| D11 | 2026-12-01 | Licence **GPL-3.0**, same as Implement Hub (chosen by default; the owner can change it before release). |
| D12 | 2026-12-01 | Technical: settings live in **mDesk Settings + an mDesk tab on Employee** (no separate Policy DocType). Break rules are per **Shift Type** (`mdesk_breaks`), falling back to all enabled break types. Admins bulk-edit employee settings from the Employee list. |
| D13 | 2026-12-01 | Technical: the server is the source of truth for time and IP. Activity is placed by segment midpoint and screenshots by `taken_at`; anything outside work time is dropped in check-in mode. |
| D14 | 2026-12-03 | **Shift fallback order:** Shift Assignment → Employee *Default Shift* → mDesk Settings *Default shift*. The mDesk default affects mDesk check-in rules only (Frappe HR auto attendance still needs the Employee's shift). |
| D15 | 2026-12-03 | **Multi-use breaks** are opt-in per Break Type (*Allow multiple breaks*). Then *Max minutes* is the daily total; each break may last only what is left, and going over is flagged. |
| D16 | 2026-12-03 | **App rules are suggested automatically** from team activity (*Uncategorised*, with who used them first) and **managers review them** (App Review page). Managers can create/edit App Rules; department-only choices create a department rule. |
| D17 | 2026-12-03 | **Wayland:** supported on GNOME (Ubuntu 24.04) via a bundled GNOME Shell extension (active window) and the desktop portal (screenshots). Missing active window / idle are **warnings**, not blockers; only missing screenshots block check-in. |
| D18 | 2026-12-03 | **The agent runs as a single instance**; launching it again shows the existing window. |
