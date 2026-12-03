# Changelog

## 0.2.2 — Frappe Cloud clock fix, smaller screenshots (December 2026)

- **Fix — no activity or screenshots on Frappe Cloud:** the server sent agents a clock 5.5 hours
  ahead when the server machine runs in UTC and the site in another timezone (e.g. Asia/Kolkata), so
  every activity segment and screenshot looked like it was in the future and was dropped (work days
  showed 100 % offline; App Review stayed empty). Server-side fix; connected agents correct their
  clock on the next reply. Activity from before the fix can't be recovered.
- **Smaller screenshots:** new *Screenshot quality* setting (Low 1280 px, Medium 1600 px — default,
  High 1920 px). Agents 0.2.2+ compress to that size and quality before upload; the server stores
  WebP (about a third smaller than JPEG).
- **Less noise:** *IP Changed* is logged at most once an hour per computer (mobile networks change
  IP every few minutes).

## 0.2.1 — Leave on the Live Board (December 2026)

- **Leave on the Live Board:** employees on approved leave today (Frappe HR Leave Application)
  show as **On leave** with the leave type and dates, with their own status chip; a leave applied
  for today and not yet approved shows a *Leave applied · waiting for approval* line. Half-day
  leave and leave taken while checked in show as a line without changing the status. Click the
  line to open the Leave Application.

## 0.2.0 — Wayland, multi-use breaks, App Review (December 2026)

- **Default shift:** new *Default shift (when none is assigned)* in mDesk Settings, used when an
  employee has no Shift Assignment and no Default Shift on the Employee record.
- **Multi-use breaks:** *Allow multiple breaks* on a Break Type — take it as often as needed;
  *Max minutes* becomes the daily total and is still enforced (a break may only last what is left).
- **App Review** (*mDesk → App Review*): new apps and websites the team uses appear as suggestions
  with usage, people and who used them first; managers and admins pick Productive / Unproductive /
  Neutral for everyone or one department. Managers can now classify apps. Daily notification when
  new suggestions arrive.
- **Ubuntu on Wayland (GNOME):** supported by agent 0.2 (idle time, active window through the mDesk
  GNOME extension, screenshots through the desktop portal). Limits are shown as warnings instead
  of blocking check-in. Built and unit-tested on CI; not yet tried on a real Wayland desktop.
- **Agent:** only one copy runs (opening it again shows the window); approval is picked up within
  seconds without a restart; break picker shows minutes left.
- **Onboarding guide** with screenshots: [docs/ONBOARDING.md](docs/ONBOARDING.md).

## 0.1.0 — first version (December 2026)

The first working version: the server app is complete for attendance and monitoring, and the
desktop agent is ready on macOS. Windows and Ubuntu agents are written but not yet tested on real
machines.

### Included

**Attendance (check-in, breaks, check-out)**
- Check-in, Start Break, End Break and Check-out from the desktop agent (window and tray menu).
- **IP restriction:** office networks (public IPs or ranges), per-employee networks, or anywhere.
  An approved Frappe HR *Attendance Request* (Work From Home) allows any network for that day.
- **Shift timing** from Frappe HR (Shift Assignment or the employee's default shift): check-in
  window, late entry and early exit with grace periods, automatic check-out when someone forgets.
- **Breaks:** break types (e.g. Lunch 45 min, Tea 15 min ×2) with a time window and a daily
  limit, set per shift; long breaks are flagged.
- Every action also creates a Frappe HR *Employee Checkin*, so HR attendance and payroll keep
  working as before.
- The server's clock and the IP the server sees are used — changing the computer's clock or
  network settings has no effect on attendance.

**Monitoring**
- Active, idle, offline and break time; "time at work"; activity %.
- App in use, window title (optional) and website domain (optional; never the full address).
- Screenshots at a random moment in each interval, all monitors, optional blur, stored as private
  files, kept **7 days** by default; admins can **Keep** or **Delete** them.
- **Productive / Unproductive / Neutral** rules for apps and websites, for everyone, a department
  or one employee. New apps and websites appear as *Uncategorised* for an admin to classify;
  changing a rule recalculates the last 30 days.

**Control and tamper detection**
- Devices are connected with a single-use code and need **admin approval**; the employee accepts
  the monitoring policy before the first check-in.
- Every agent request is signed (HMAC) with a per-device secret; admins can block a device or
  issue a new code (which disables the old install).
- No *Quit* in the agent. If the agent stops, loses its permission, or the clock is changed, the
  manager gets an alert and the time counts as **offline**, not worked.
- Check-in is refused when monitoring can't work (e.g. screen recording permission off, Ubuntu on
  Wayland) — a setting.

**Settings** — global, with a per-employee override on the Employee form (*mDesk* tab): tracking
window (check-in → check-out / shift hours / always), pause during breaks, screenshots (interval
or off), employee can see own timeline, employee can see own screenshots, allowed networks.
Personal devices are always tracked only between check-in and check-out.

**Screens and reports**
- **Live Board:** who is active, idle, on break, offline or not checked in right now, with the
  current app, today's time and the latest screenshot.
- **Day View:** one employee's day — timeline, totals, apps and websites, breaks, alerts and
  screenshots. Employees see their own day when allowed.
- **Screenshots:** browse, keep and delete in bulk.
- **Attendance Register** and **Productivity** reports; Work Days, Devices and Alerts lists.
- Roles: *mDesk Admin*, *mDesk Manager* (sees their reporting team), employees (own data).

**Desktop agent**
- macOS: complete and tested end to end against the server.
- Windows: implemented (idle, window, browser domain, screenshots, lock detection, per-machine
  installer that starts at every logon) — compiles; **not yet run on Windows**.
- Ubuntu (Xorg): implemented (window, idle, screenshots, Wayland detection, `.deb` with autostart)
  — **not yet built in full or run**.
- Offline queue: activity and screenshots are kept and sent when the connection is back.

**Releases** — GitHub Releases with installers for macOS (universal `.dmg`), Windows (`.exe` and
`.msi`) and Ubuntu (`.deb`), a Frappe app package and checksums, built by GitHub Actions from a
version tag ([docs/RELEASING.md](docs/RELEASING.md)).

### Not included yet

| Area | Not yet |
|---|---|
| Agent hardening | A background service / watchdog that restarts a killed agent (Windows service, macOS LaunchDaemon, systemd); today a killed agent comes back at the next login and the gap is shown as offline |
| Distribution | Code signing (macOS notarisation, Windows certificate), auto-update, MDM / Intune / GPO deployment profiles |
| Windows / Ubuntu | Testing on real machines; browser domain on Ubuntu; session-lock events on macOS and Ubuntu |
| Corrections | Admin "reopen day" or editing check-in / check-out times |
| Idle time | Employee explains idle/offline time ("I was in a meeting") for approval |
| Anti-cheating | Mouse-jiggler / fake-activity detection |
| Extras | Workspace number cards, screenshot-view audit log, ERPNext Timesheet / Project time, browser extension for exact URLs, mobile app, SaaS plan limits |
