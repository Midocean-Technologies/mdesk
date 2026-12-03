# mDesk — team onboarding

A short, picture-by-picture guide for new team members. Find your role and follow it:

- [Everyone: what mDesk is and what it records](#everyone)
- [Employees: set up the app and use it every day](#employees) (10 minutes)
- [Managers: see your team, review apps, reports](#managers) (15 minutes)
- [Admins: first-time setup](#admins) (30 minutes)

Installation details for IT: [INSTALLATION.md](INSTALLATION.md). Full reference: [USER_GUIDE.md](USER_GUIDE.md).

---

## Everyone

mDesk records **attendance** (check-in, breaks, check-out) and, while you are checked in, **how
work time is spent**: active or idle, the app or website in use, and occasional screenshots.

| mDesk records | mDesk never records |
|---|---|
| Check-in, breaks, check-out, and the network (IP) used | What you type, passwords |
| Whether the computer is in use (keyboard/mouse activity) | Your webcam or microphone |
| The app in front; for browsers the **website domain** only | Page addresses or page contents |
| Window titles (if your company enabled them) | Anything outside work time on a **personal** computer |
| Screenshots at random moments (if enabled), kept 7 days | — |

Who sees it: your manager and mDesk admins. You see your own day when your company allows it.

---

## Employees

### 1. Install the app

Your IT team usually installs it. If you do it yourself, download it from the
[latest release](https://github.com/Midocean-Technologies/mdesk/releases/latest):

| Computer | File | Notes |
|---|---|---|
| Mac | `mDesk_…_universal.dmg` | Drag to Applications. First time: right-click **mDesk → Open**. Allow **Screen Recording** when asked. |
| Windows | `mDesk_…_x64-setup.exe` | Run as administrator. If SmartScreen warns: *More info → Run anyway*. |
| Ubuntu | `mDesk_…_amd64.deb` | `sudo apt install ./mDesk_…_amd64.deb`. On Wayland, ask IT to enable the mDesk GNOME extension (or log in with *Ubuntu on Xorg*). |

mDesk starts by itself when you log in. Opening it again just brings the window to the front.

### 2. Connect your computer

Your admin gives you a **code**, or you create one yourself: open mDesk in your browser →
**Day View → Connect a computer**, choose *My own computer* or *Company computer*.

![Code to connect a computer](images/onboarding/connect-code.jpg)

In the app, enter the **server address** and the **code**, then click **Connect**:

![Connect screen](images/onboarding/agent-connect.jpg)

### 3. Accept the policy and wait for approval

Read the monitoring policy and click **I accept**. Your admin then approves the computer — the app
switches to the main screen by itself within a few seconds of approval (no restart).

| Policy | Waiting for approval |
|---|---|
| ![Policy](images/onboarding/agent-policy.jpg) | ![Pending](images/onboarding/agent-pending.jpg) |

### 4. Every day

| To | Do |
|---|---|
| Start work | **Check In** — only on an allowed network and inside your shift's check-in window |
| Take a break | **Start Break** → pick the break. Some breaks can be taken several times a day; the app shows the minutes you have left |
| Come back | **End Break** |
| Finish | **Check Out** |

| Working | Choosing a break | On a break |
|---|---|---|
| ![Working](images/onboarding/agent-working.jpg) | ![Break picker](images/onboarding/agent-break-picker.jpg) | ![On break](images/onboarding/agent-on-break.jpg) |

Everything is also in the menu-bar / tray icon. Forgot to check out? mDesk checks you out after
your shift ends (marked *Auto check-out*).

**If the app shows a message**

| Message | What to do |
|---|---|
| *Not on an allowed network* | Connect to the office network, or ask for a Work From Home request |
| *Check-in opens at 08:30* | Check in inside your shift's window |
| *Screen recording permission is off* (Mac) | Click **Open Settings** and turn on mDesk |
| *Can't see which app you're using* (Ubuntu Wayland) | Turn on **mDesk helper** in the Extensions app (or ask IT), then log out and in |
| *Ubuntu is blocking screenshots* (Ubuntu Wayland) | Click **Allow screenshots** and choose *Allow* when Ubuntu asks |
| *You have used all 30 minutes of Tea today* | That break's daily total is used up |

On Ubuntu (Wayland) the first time may look like this until the helper and screenshots are allowed:

![Ubuntu Wayland messages](images/onboarding/agent-wayland.jpg)

### 5. See your own day

In your browser: **mDesk → Day View** shows your check-in, time at work, active / idle / offline
time, the timeline, apps and websites, and your screenshots (when allowed).

---

## Managers

You see the employees who report to you (at any level).

### Live Board — who is working right now

![Live Board](images/onboarding/live-board.jpg)

Each card: status (*Active, Idle, On break, Offline, On leave, Not checked in, Checked out*),
check-in time, *Late*, time at work, current app, activity and productive %, latest screenshot.
Click a status to filter, click a card to open the person's day.

**Leave** comes from Frappe HR: approved leave for today shows **On leave** with the leave type and
dates; leave someone applied for and is still waiting for approval shows an orange line. Click the
line to open the Leave Application (to approve it, for example).

![Leave on the Live Board](images/onboarding/live-board-leave.png)

### Day View — one person's day

![Day View](images/onboarding/day-view.jpg)

Tiles for check-in/out, time at work, active, idle, offline, breaks and productivity; a timeline
(green productive, red unproductive, grey neutral, amber idle, blue break, hatched offline); apps
and websites; breaks and alerts; screenshots. Use *Previous day / Next day*.

### Screenshots

![Screenshots](images/onboarding/screenshots.jpg)

Filter by person, date or department; click to enlarge. Screenshots are kept 7 days.

### App Review — classify what your team uses

When someone uses a new app or website, mDesk adds it here as a suggestion. Pick
**Productive**, **Unproductive** or **Neutral** — for everyone, or only for one department (fill
*Only for department* first). You get a notification when new ones arrive.

![App Review](images/onboarding/app-review.jpg)

### Reports and alerts

- **Attendance Register** — every day with check-in/out, late, early exit, long breaks, time at
  work and productivity. Tick *Only late / early / long breaks* for exceptions.
- **Productivity** — per person for a period, with a chart.
- **Alerts** (bell icon) — agent offline while checked in, permission turned off, clock changed,
  automatic check-out.

![Attendance Register](images/onboarding/attendance-register.jpg)

---

## Admins

Do these once, in the **mDesk** workspace (System Manager or *mDesk Admin* role).

![mDesk workspace](images/onboarding/workspace.jpg)

### 1. Settings

**mDesk → Settings.** The defaults suit most teams. Check especially:

- *Tracking window*, *Screenshot every (minutes)*, *Keep screenshots for (days)*;
- **Check-in rules**: allowed networks, *Check-in needs a shift*, and **Default shift (when none
  is assigned)** — used for anyone without a Shift Assignment or a Default Shift on their
  Employee record;
- the **monitoring policy** text employees accept.

| Monitoring and screenshots | Check-in rules |
|---|---|
| ![Settings](images/onboarding/settings.jpg) | ![Check-in rules](images/onboarding/settings-checkin.jpg) |

### 2. Office network (IP restriction)

**mDesk → Office Networks → New.** While on the office network, click **Add my current IP**.

![Office network](images/onboarding/office-network.jpg)

### 3. Breaks

**mDesk → Break Types.** Tick **Allow multiple breaks** to let people take a break as often as
they like — *Max minutes* then becomes the **total for the day** (e.g. Tea, 30 minutes in total).
Without it, *Times per day* breaks of up to *Max minutes* each. Limit breaks per shift and give
them a time window in the shift's **mDesk breaks** table (Shift Type).

![Break type](images/onboarding/break-type.jpg)

### 4. Employees

Employee → **mDesk** tab: monitoring on/off and per-person overrides (tracking window, breaks,
screenshots, what they can see, networks). Each employee needs a **User ID**, and *Reports To* for
their manager. Give team leads the **mDesk Manager** role.

![Employee mDesk tab](images/onboarding/employee-mdesk-tab.jpg)

### 5. Connect and approve computers

**mDesk → Devices → Connect a computer**: pick the employee and *Company* or *Personal*, give them
the code. When their computer connects it shows **Pending Approval** — open it and click
**Approve**. The app picks up the approval by itself.

| Create a code | Approve |
|---|---|
| ![Connect a computer](images/onboarding/connect-computer.jpg) | ![Approve](images/onboarding/device-approve.jpg) |

![Devices](images/onboarding/devices-list.jpg)

To move someone to a new computer: open the device → **Re-install (new code)**. To stop a
computer: **Block**.

### 6. Check the first day

Open the **Live Board**, one **Day View** and the **Attendance Register**, then classify the
suggestions in **App Review**.
