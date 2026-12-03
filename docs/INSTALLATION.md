# Installing mDesk

mDesk has two parts:

1. **The mDesk app** — installed on your Frappe site (with ERPNext and Frappe HR).
2. **The desktop agent** — installed on each employee's computer (macOS, Windows, Ubuntu).

Contents: [Requirements](#1-requirements) · [Install the app](#2-install-the-app) ·
[First-time setup](#3-first-time-setup) · [Install the desktop agent](#4-install-the-desktop-agent) ·
[Production pilot checklist](#5-production-pilot-checklist) · [Upgrade](#6-upgrade) ·
[Uninstall](#7-uninstall) · [Troubleshooting](#8-troubleshooting)

---

## 1. Requirements

| | |
|---|---|
| Frappe | 16.x |
| ERPNext | 16.x |
| Frappe HR (`hrms`) | 16.x — mDesk uses Employee, Shift Type, Shift Assignment, Employee Checkin and Attendance Request |
| Site | HTTPS in production; the scheduler must be running (alerts, auto check-out, clean-up) |
| Storage | Screenshots are private files: roughly 10–25 MB per employee per working day at the default interval (10 min); kept 7 days by default |
| Computers | macOS 11+, Windows 10/11 (64-bit), Ubuntu 24.04 with the **Xorg** session |

## 2. Install the app

### Frappe Cloud

1. Give the Frappe Cloud GitHub app access to `Midocean-Technologies/mdesk` (or your fork).
2. In Frappe Cloud open your **bench group → Apps → Add App**, choose the repository and the
   `main` branch (or a release tag).
3. **Deploy** the bench group.
4. Open the **site → Apps → Install App → mDesk**. ERPNext and Frappe HR must already be on the site.

### Self-hosted bench

```bash
cd ~/frappe-bench
bench get-app https://github.com/Midocean-Technologies/mdesk --branch main
bench --site your-site.example.com backup          # always back up first
bench --site your-site.example.com install-app mdesk
bench --site your-site.example.com migrate
bench restart                                       # or: sudo supervisorctl restart all
bench --site your-site.example.com enable-scheduler # if it isn't already
```

### What installing changes

Good to know before installing on a live site:

| Change | Details |
|---|---|
| New roles | **mDesk Admin**, **mDesk Manager** |
| New DocTypes | mDesk Settings, Office Network, Break Type, Device, Work Day, Activity Log, Screenshot, App Rule, Agent Event (+ child tables) |
| **Employee** | New **mDesk** tab (monitoring on/off and per-employee overrides). *Monitor with mDesk* is on for everyone, but nothing happens until a computer is connected. |
| **Shift Type** | New **mDesk breaks** table |
| **Employee Checkin** | Two read-only fields: *mDesk work day*, *mDesk action* |
| Default data | Break types **Lunch** (45 min, once a day) and **Tea** (15 min, twice a day); default settings and monitoring policy text |
| Scheduled jobs | Every 5 min: offline alerts · every 15 min: automatic check-out · daily: delete expired screenshots and old activity details |
| Desk | **mDesk** workspace, side panel and app icon |

Nothing changes for employees until an admin connects their computer.

## 3. First-time setup

Do these once, as a System Manager or mDesk Admin, in the **mDesk** workspace.

### 3.1 Give people roles

| Who | Role | Sees |
|---|---|---|
| HR / IT admins | **mDesk Admin** | Everything; settings, devices, screenshot management |
| Team leads | **mDesk Manager** | Employees who report to them (Employee → *Reports To*, any level) |
| Employees | **Employee** (Frappe HR) | Their own day and screenshots, when allowed |

Each employee's **User ID** must be set on their Employee record (to use the employee self view).
Managers need *Reports To* set on their team's Employee records.

### 3.2 mDesk Settings

Open **mDesk → Settings**. The defaults suit most companies:

| Setting | Default | Meaning |
|---|---|---|
| Tracking window | Check-in to Check-out | When activity and screenshots are recorded. *Shift Hours* and *Always* also record outside check-in (shown as "outside work time"). Personal computers always use Check-in to Check-out. |
| Pause tracking during breaks | On | |
| Idle after (minutes) | 5 | No keyboard/mouse input for this long counts as idle |
| Record window titles / website domains | On / On | Domains only — never full addresses |
| Screenshot every (minutes) | 10 | 0 turns screenshots off |
| Blur screenshots | Off | |
| Screenshot quality | Medium | Low 1280 px · Medium 1600 px · High 1920 px. Agents compress before upload; stored as WebP |
| Keep screenshots for (days) | 7 | Screenshots marked **Keep** are never deleted automatically |
| Keep activity details for (days) | 90 | Daily totals are kept forever |
| Employees can see their own timeline / screenshots | On / On | Can be overridden per employee |
| Allowed networks | Office Networks | Or *Anywhere* |
| Approved Work From Home request allows any network | On | Uses Frappe HR *Attendance Request* (reason Work From Home, submitted) |
| Check-in needs a shift | On | Turn off if your employees have no shifts |
| Default shift (when none is assigned) | — | Used when an employee has no Shift Assignment and no Default Shift on the Employee record |
| Block check-in when monitoring can't work | On | e.g. screen recording permission off, Ubuntu on Wayland |
| Alert when the agent is offline for (minutes) | 10 | |
| Check out automatically after offline for (minutes) | 0 (never) | |
| New devices need admin approval | On | |
| Policy shown to employees | (default text) | Employees accept it in the agent before their first check-in — edit it to match your company policy |

### 3.3 Office networks (IP restriction)

1. **mDesk → Office Networks → New**, name it (e.g. *Head Office*).
2. Click **Add my current IP** while you are on the office network — it adds your public IP as the
   server sees it. You can also type IPs or ranges, one per line (`203.0.113.10`, `203.0.113.0/24`).
3. Add one record per office.

Per employee (Employee → **mDesk** tab → *Allowed networks*): *Office Networks*, *Selected
Networks* (pick some), or *Anywhere* (e.g. remote staff).

### 3.4 Check that the IP can't be faked (sites behind a proxy)

On Frappe Cloud and behind most load balancers the real IP arrives in the `X-Forwarded-For`
header. Check that an employee can't fake it:

1. Create an API key for your user (**User → Settings → API Access → Generate Keys**).
2. Run, from any computer:

   ```bash
   curl -s -H "Authorization: token <api_key>:<api_secret>" \
        -H "X-Forwarded-For: 203.0.113.99" \
        https://your-site.example.com/api/method/mdesk.api.desk.my_ip
   ```

3. If the answer is `203.0.113.99`, the fake value got through. Set the number of trusted
   proxies in the site config and repeat until the answer is your real IP:

   ```bash
   bench --site your-site.example.com set-config mdesk_proxy_hops 1   # try 1, then 2
   ```

   (On Frappe Cloud: **Site → Site Config → Add** `mdesk_proxy_hops`.)

### 3.5 Shifts and breaks

- mDesk uses Frappe HR shifts: **Shift Type** (start/end, *Begin check-in before shift start*,
  *Allow check-out after shift end*, late-entry and early-exit grace) and the employee's **Shift
  Assignment** or **Default Shift**.
- On each Shift Type, the **mDesk breaks** table lists the breaks allowed in that shift and an
  optional time window (e.g. Lunch 12:30–15:00). Empty = every enabled break type is allowed.
- **mDesk → Break Types**: name, max minutes, times per day, paid or not. Tick **Allow multiple
  breaks** to let people take it as often as they like; *Max minutes* is then the daily total.
- No shift for someone? Set **Default shift** in mDesk Settings; it is used when an employee has
  no Shift Assignment and no Default Shift (Frappe HR auto attendance still uses the Employee's
  own shift).
- Recommended for Frappe HR auto attendance on the Shift Type: *Determine check-in and check-out*
  = **Strictly based on Log Type in Employee Checkin**, and *Working hours calculation* = **Every
  Valid Check-in and Check-out** (so breaks are not counted as work).

### 3.6 Productive / unproductive apps and websites

**mDesk → App Review.** Apps and websites your team uses appear here as suggestions (with usage
and who used them first); managers and admins pick a category for everyone or one department.
Managers and admins get a daily notification when new ones arrive. Rules can also be added by
hand in **mDesk → App & Website Rules**. A rule applies to everyone, one department, or one employee — the most specific wins,
and a website rule wins over the browser app.

### 3.7 Per-employee overrides

Employee → **mDesk** tab: monitor on/off, tracking window, pause during breaks, screenshots (use
global / custom interval / off), can see own timeline, can see own screenshots, allowed networks.
To change many employees at once: **Employee list → select → Edit**.

## 4. Install the desktop agent

### 4.1 Get the installer

| Option | How |
|---|---|
| **GitHub Releases** (recommended) | [github.com/Midocean-Technologies/mdesk/releases](https://github.com/Midocean-Technologies/mdesk/releases): `mDesk_<version>_universal.dmg` (macOS), `mDesk_<version>_x64-setup.exe` or `.msi` (Windows), `mDesk_<version>_amd64.deb` (Ubuntu). Check downloads against `SHA256SUMS.txt`. |
| Latest development build | GitHub **Actions → mDesk agent** → a run on `main` → *Artifacts* (debug builds) |
| Build yourself | See [agent/README.md](../agent/README.md): Rust + Node 24, then `npm install && npm run build` in `agent/` on each OS |

> Version 0.1.0 installers are **not code-signed**. macOS and Windows show a warning the first
> time (see below). Signing is planned before a wide rollout.

### 4.2 macOS

1. Open the `.dmg` and drag **mDesk** to **Applications**.
2. First start: right-click **mDesk → Open → Open** (unsigned app). An admin can instead run
   `sudo xattr -dr com.apple.quarantine /Applications/mDesk.app`.
3. Allow **Screen Recording**: *System Settings → Privacy & Security → Screen Recording → mDesk*
   (the agent's **Open Settings** button goes there). Without it there are no screenshots or window
   titles, and check-in is blocked when *Block check-in when monitoring can't work* is on.
4. The first time it reads a browser's address, macOS asks to let mDesk control that browser —
   allow it (only the domain is sent).
5. **Start at login for every user** (admin, recommended on company Macs):

   ```bash
   sudo cp agent/packaging/macos/app.mdesk.agent.plist /Library/LaunchAgents/
   sudo chown root:wheel /Library/LaunchAgents/app.mdesk.agent.plist
   ```

   It starts mDesk at each login and restarts it if it is closed.

### 4.3 Windows (preview — not yet tested on Windows)

1. Run the installer **as an administrator** (`mDesk_<version>_x64-setup.exe` or the `.msi`). It
   installs for all users in *Program Files* and starts mDesk at every user's logon.
2. SmartScreen (unsigned): *More info → Run anyway*.
3. Standard users can't uninstall it or remove the autostart entry.
4. For many PCs, deploy the `.msi` with Intune or Group Policy.

### 4.4 Ubuntu (preview — not yet tested on a real machine)

1. `sudo apt install ./mDesk_<version>_amd64.deb` — mDesk then starts at every user's login.
2. **Xorg session** (*Ubuntu on Xorg* on the login screen): everything works with no extra steps.
3. **Wayland session** (Ubuntu 24.04 default, GNOME), agent 0.2 or later:
   - **Which app is in front** comes from a small GNOME extension the package installs,
     *mDesk helper* (`mdesk-helper@mdesk.app`). It only tells mDesk the focused window's app,
     title and process id. mDesk turns it on for the user automatically; it takes effect after
     logging out and in. To turn it on for every user (and optionally stop them turning it off):

     ```bash
     sudo /usr/share/mdesk/enable-gnome-extension.sh          # default for all users
     sudo /usr/share/mdesk/enable-gnome-extension.sh --lock   # and lock it on
     ```

     Without it, time is still counted but not per app (the agent and the device show a warning).
   - **Screenshots** go through Ubuntu's screenshot permission: the first time, Ubuntu asks the
     employee to allow mDesk (the agent's **Allow screenshots** button asks again). If it is
     refused, check-in is blocked when *Block check-in when monitoring can't work* is on.
   - **Idle time** comes from GNOME directly.
   - Other Wayland desktops (KDE): idle time works; which app is in front is not available.
4. To use Xorg only instead: `sudo /usr/share/mdesk/force-xorg.sh` (takes effect at the next login).

### 4.5 Connect a computer

1. Create a code — either:
   - the **employee**: *mDesk → Day View → Connect a computer* (chooses *My own computer* or
     *Company computer*), or
   - an **admin**: *mDesk → Devices → Connect a computer* (pick the employee and ownership).
2. On the computer, open mDesk and enter the **company address** (e.g. `https://your-site.example.com`)
   and the **code**. Codes work once and expire after 30 minutes.
3. The employee reads and accepts the **monitoring policy**.
4. An admin opens **mDesk → Devices**, opens the device and clicks **Approve**.
5. The employee can now check in.

To move an agent to a new install or a new computer: open the device → **Re-install (new code)**.
The old agent stops working at once. To stop a computer: **Block**.

## 5. Production pilot checklist

Start with a few people before everyone:

- [ ] Back up the site; install mDesk; confirm the scheduler is enabled.
- [ ] Edit the **monitoring policy** text and tell the pilot group what is recorded and why.
- [ ] Add the office network with **Add my current IP**; do the [proxy check](#34-check-that-the-ip-cant-be-faked-sites-behind-a-proxy).
- [ ] Pilot employees have a shift (or turn off *Check-in needs a shift*), a User ID and *Reports To*.
- [ ] Give the pilot's team lead **mDesk Manager**.
- [ ] Install the agent on the pilot computers, connect and approve them.
- [ ] Day 1: check the **Live Board**, one **Day View** and the **Attendance Register**.
- [ ] Classify the **Uncategorised** apps and websites after the first day.
- [ ] After a week: confirm screenshots older than 7 days were deleted and alerts reached managers.

## 6. Upgrade

```bash
cd ~/frappe-bench
bench --site your-site.example.com backup
cd apps/mdesk && git pull && cd ../..
bench --site your-site.example.com migrate
bench build --app mdesk && bench restart
```

Frappe Cloud: deploy the bench group with the new commit, then *Update* the site.

Agents: install the new version over the old one (connection details are kept).

## 7. Uninstall

**Agent**
- macOS: quit is not offered — an admin removes `/Library/LaunchAgents/app.mdesk.agent.plist`,
  logs out, deletes `/Applications/mDesk.app` and `~/Library/Application Support/app.mdesk.agent`.
- Windows: *Settings → Apps → mDesk → Uninstall* (needs an administrator).
- Ubuntu: `sudo apt remove m-desk` (the Debian package is named `m-desk`).
- Then **Block** the device in mDesk so a copy of its secret can't be reused.

**App** (deletes all mDesk data — work days, activity, screenshots, devices):

```bash
bench --site your-site.example.com backup
bench --site your-site.example.com uninstall-app mdesk
```

Employee Checkins created by mDesk stay in Frappe HR. The custom fields mDesk added to Employee,
Shift Type and Employee Checkin (names start with `mdesk_`) may remain; delete them in
*Customize Form* if you want them gone.

## 8. Troubleshooting

| What the employee sees | Cause | Fix |
|---|---|---|
| *This computer is waiting for approval* | Device not approved | Admin: Devices → open → **Approve** |
| *You are not on an allowed network (your IP: …)* | IP not in an office network | Add the IP/range, set the employee to *Anywhere*, or submit a Work From Home Attendance Request; check [the proxy setting](#34-check-that-the-ip-cant-be-faked-sites-behind-a-proxy) |
| *You have no shift today* / *Check-in opens at …* / *closed at …* | Shift missing or outside the window | Assign a shift / default shift, widen *Begin check-in before shift start*, or turn off *Check-in needs a shift* |
| *Monitoring can't run on this computer: Screen recording permission is off* | macOS permission | System Settings → Privacy & Security → Screen Recording → mDesk |
| *…Ubuntu is running on Wayland* | Wayland session | Log in with **Ubuntu on Xorg** |
| *Please accept the monitoring policy first* | Policy not accepted | Accept it in the agent window |
| *This code is not valid* / *has expired* | Wrong, used or old code | Create a new code |
| *This computer has been blocked* | Admin blocked it | Admin: create a new code if it should work again |
| *You already checked out today* | One check-in per day | v0.1 has no "reopen day" yet |

| What the admin sees | Cause | Fix |
|---|---|---|
| Employee shows **Offline** while checked in | Agent closed, computer asleep, no network | Ask the employee; the gap counts as offline time; repeated cases appear in **Alerts** |
| Live Board empty | Nobody has connected a computer | Tick *Include people without a computer* or connect computers |
| No alerts arrive | Scheduler stopped | `bench --site … enable-scheduler`; check *Scheduled Job Log* |
| Productivity 0 % | Apps still *Uncategorised* | Classify them in App & Website Rules |
