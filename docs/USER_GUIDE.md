# mDesk user guide

For **employees** (the desktop app), **managers** (watching their team) and **admins** (setup and
control). Installing mDesk: [INSTALLATION.md](INSTALLATION.md).

Contents: [What mDesk measures](#what-mdesk-measures) · [Employees](#employees) ·
[Managers](#managers) · [Admins](#admins) · [Privacy](#privacy)

---

## What mDesk measures

| Measure | Meaning |
|---|---|
| **Time at work** | Check-in → check-out, minus breaks |
| **Active** | The computer is in use (keyboard or mouse within the idle limit, default 5 minutes) |
| **Idle** | Checked in and the computer is on, but no input for longer than the idle limit |
| **Offline** | Checked in, but nothing received from the computer (closed, asleep, no network, mDesk stopped) |
| **Breaks** | Time between *Start Break* and *End Break* |
| **Productive / Unproductive / Neutral** | Active time split by the category of the app or website in use |
| **Activity %** | Active ÷ time at work |
| **Productivity %** | Productive ÷ active |
| **Outside work time** | Only with the *Shift Hours* or *Always* tracking window: activity outside check-in. Never counts toward attendance or productivity |

Flags on a day: **Late** (check-in after shift start + grace), **Early exit** (check-out before
shift end − grace), **Long break** (a break over its limit), **Auto check-out** (forgot to check
out, or offline too long), **Work from home** (checked in from outside the office with an approved
Work From Home request).

---

## Employees

### The mDesk app

mDesk sits in the menu bar (macOS) or system tray (Windows, Ubuntu). Click the icon to open the
window or use the menu.

![Agent screens](images/agent-screens.png)

### First time

1. Your admin gives you a code, or you create one: in your browser open mDesk → **Day View →
   Connect a computer** and choose *My own computer* or *Company computer*.
2. Open the mDesk app, enter the company address and the code, and click **Connect**.
3. Read the **monitoring policy** and click **I accept**.
4. Wait for your admin to approve the computer (the app says *Waiting for approval*).
5. On a Mac, allow **Screen Recording** when asked (*Open Settings* in the app takes you there).

### Every day

| To | Do |
|---|---|
| Start work | **Check In** (window or tray menu). It works only on an allowed network and inside your shift's check-in window. |
| Take a break | **Start Break** → pick the break (e.g. Lunch, Tea). The timer shows time used of the limit. Breaks marked *multiple* can be taken several times a day; the app shows the minutes left today. |
| Come back | **End Break** |
| Finish | **Check Out**. Checking out during a break ends the break. |

The window shows your status, time worked today, your shift, and any problem with a fix-it button.
If you forget to check out, mDesk checks you out once your shift's check-out window has closed —
at the end of your shift, or earlier if your computer was last seen earlier (flagged *Auto
check-out*).

### Seeing your own day

If your company allows it, open mDesk in your browser → **Day View**: your check-in and check-out,
time at work, active/idle/offline time, a timeline, the apps and websites you used and your
screenshots. Each of these can be turned on or off for you by an admin.

### Messages you may see

| Message | What to do |
|---|---|
| *You are not on an allowed network* | Connect to the office network, or ask for a Work From Home request to be approved |
| *Check-in opens at 08:30* / *closed at 20:30* | Check in inside your shift's window |
| *You have no shift today* | Ask your manager to assign a shift |
| *Monitoring can't run on this computer…* | Follow the message (e.g. turn on Screen Recording, or log in with *Ubuntu on Xorg*) |
| *Lunch is allowed between 12:30 and 15:00* / *You have already taken your Tea today* | Break rules for your shift |
| *You already checked out today* | Ask your manager |

---

## Managers

Managers (role **mDesk Manager**) see the employees who report to them, at any level.

### Live Board — *mDesk → Live Board*

![Live Board](images/live-board.jpg)

- One card per person: status (**Active**, **Idle**, **On break**, **Offline**, **On leave**,
  **Not checked in**, **Checked out**), check-in time, *Late*, time at work, current app or
  website, activity % and productive %, and the latest screenshot.
- **Leave** (from Frappe HR Leave Applications covering today): approved leave → **On leave** with
  the leave type and dates; applied but not yet approved → an orange *Leave applied · waiting for
  approval* line (status unchanged); half-day leave, or leave while checked in → a line only. Click
  the line to open the Leave Application.
- Click a status chip to filter; filter by department; it refreshes every 30 seconds.
- People appear once they have connected a computer; tick *Include people without a computer* to
  see everyone.
- Click a card to open that person's **Day View**.

### Day View — *mDesk → Day View*

![Day View](images/day-view.jpg)

Pick an employee and a date (or use *Previous day* / *Next day*):
- tiles: check-in/out and the IP used, time at work, active, idle, offline, breaks, productivity;
- **timeline**: green productive, red unproductive, grey neutral, amber idle, blue break, hatched
  offline, purple outside work time — hover for times and apps;
- **apps and websites** with their category and active time;
- **breaks** (with the limit) and **alerts** for that day;
- **screenshots** in time order — click to enlarge and step through.

### App Review — *mDesk → App Review*

Apps and websites your team used that have no category yet, most used first, with the time used,
how many people used them and who used them first. Click **Productive**, **Unproductive** or
**Neutral** on a row (or tick several and use the bar at the top). To decide for one department
only, fill *Only for department* first — the suggestion stays open for everyone else. *Recently
reviewed* shows the last decisions and who made them. You get a notification when new suggestions
arrive.

### Alerts

You get a notification (bell icon) when someone on your team: has their agent **offline** while
checked in, turns off a **permission**, has their computer **clock changed**, or is **checked out
automatically**. All alerts: *mDesk → Alerts*.

### Reports

- **Attendance Register** (*mDesk → Reports*): one row per person per day — check-in, check-out,
  flags, time at work, breaks, active, idle, offline, productivity, IP. Filter *Only late / early /
  long breaks* for exceptions. Export with *Menu → Export*.
- **Productivity**: per person for a date range — days, late days, average day, active, idle,
  offline, productive, unproductive, neutral, activity % and productivity %, with a chart.

---

## Admins

Admins (role **mDesk Admin** or System Manager) see everyone and manage settings, devices and
screenshots. First-time setup is in [INSTALLATION.md → First-time setup](INSTALLATION.md#3-first-time-setup).

### Devices — *mDesk → Devices*

| Status | Meaning |
|---|---|
| Waiting for Agent | A code was created; the computer hasn't connected yet |
| Pending Approval | The computer connected; **Approve** it to allow check-in |
| Approved | Working |
| Blocked | Stopped by an admin; the agent can't do anything |

- **Connect a computer** (list button): create a code for any employee, as a company or personal
  computer.
- On a device: **Approve**, **Block**, **Re-install (new code)** (the old install stops working).
- The device shows its health: last seen, IP, monitoring problems, current app, agent version.
- Personal computers are tracked only between check-in and check-out, whatever the settings.

### Screenshots — *mDesk → Screenshots*

![Screenshots](images/screenshots.jpg)

- Filter by employee, date, department or *Kept only*; grouped by person and day.
- Tick screenshots and use **Keep**, **Don't keep** or **Delete**; or open one and use the same
  buttons.
- Screenshots are deleted automatically after *Keep screenshots for (days)* (default 7) unless kept.

### Apps and websites — *mDesk → App & Website Rules*

- Each rule: **Type** (Application or Website), **App name or website** (e.g. `Slack`,
  `youtube.com` — also matches its subdomains), **Category**, **Applies to** (Everyone, a
  Department, or an Employee).
- The most specific rule wins (employee → department → everyone); a website rule wins over the
  browser app.
- New apps and websites appear as **Uncategorised** suggestions (*Found automatically*, with who
  used them first). Classify them in **App Review** (managers can too).
- Changing a rule recalculates the last 30 days.

### Settings

- Global: **mDesk → Settings** (all options are explained in
  [INSTALLATION.md → mDesk Settings](INSTALLATION.md#32-mdesk-settings)).
- Per employee: **Employee → mDesk tab**. Every option can be *Use Global Setting* or its own
  value:

| Option | Choices |
|---|---|
| Monitor with mDesk | on / off |
| Tracking window | Check-in to Check-out · Shift Hours · Always (company computers only) |
| Pause tracking during breaks | Yes / No |
| Screenshots | Custom interval (minutes) · Off |
| Can see own timeline | Yes / No |
| Can see own screenshots | Yes / No |
| Allowed networks | Office Networks · Selected Networks (pick) · Anywhere |

### Work Days — *mDesk → Work Days*

One record per employee per day with every time and flag. Read-only; **Recalculate** refreshes its
totals, **Open Day View** shows it visually. Times can't be edited in v0.1.

### Office networks, shifts and breaks

See [INSTALLATION.md](INSTALLATION.md#33-office-networks-ip-restriction): office networks (with
**Add my current IP**), the *mDesk breaks* table on each Shift Type, and Break Types.

---

## Privacy

- The mDesk icon is always visible; there is no hidden mode.
- Employees accept the monitoring policy (edited in mDesk Settings) before their first check-in.
- mDesk never records what is typed, passwords, the webcam or the microphone. For websites it
  records only the domain (e.g. `github.com`), never the page address or content.
- Personal computers: nothing is recorded outside check-in → check-out.
- Managers see only their team; employees see only their own data, when allowed.
- Screenshots are private files and are deleted after the retention period unless kept.
