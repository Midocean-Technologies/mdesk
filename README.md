# mDesk

**Employee attendance and desktop monitoring for Frappe HR.** Employees check in, take breaks and
check out from a small desktop app; mDesk checks the network and the shift, records active, idle
and offline time, the apps and websites in use and screenshots, and shows managers who is
working right now.

Built for Frappe / ERPNext / Frappe HR **v16**. Desktop agent for **macOS, Windows and Ubuntu**.

![Live Board](docs/images/live-board.jpg)

## Features

- **Check-in, breaks, check-out** with **IP restriction** (office networks, per-employee networks,
  approved work-from-home requests) and **shift timing** (late entry, early exit, break windows
  and limits, automatic check-out). Every action also writes a Frappe HR *Employee Checkin*.
- **Active, idle and offline hours**, time at work, activity %.
- **Productive / unproductive / neutral** time from app and website rules — for everyone, a
  department or one employee.
- **Screenshots** at random moments, optional blur, kept 7 days by default; admins keep or delete.
- **Admin control:** devices need approval, signed requests, no *Quit* in the agent, alerts when
  the agent stops, loses permission or the clock is changed.
- **Live Board, Day View, Screenshots**, Attendance Register and Productivity reports.
- **Global settings with per-employee overrides**: tracking window, screenshots, self view,
  networks. Personal computers are tracked only between check-in and check-out.

| Day View | Screenshots | Desktop agent |
|---|---|---|
| ![Day View](docs/images/day-view.jpg) | ![Screenshots](docs/images/screenshots.jpg) | ![Agent](docs/images/agent-screens.png) |

## Status

Version **0.1.0**. The server app is complete for attendance and monitoring; the macOS agent is
complete. Windows and Ubuntu agents are implemented but not yet tested on real machines. See
[CHANGELOG.md](CHANGELOG.md) for exactly what is and isn't included.

## Requirements

- Frappe **16**, ERPNext **16**, Frappe HR (`hrms`) **16** on the same site.
- Employees linked to Frappe HR *Employee* records; shifts in *Shift Type* (recommended).
- HTTPS for production sites (the agent signs every request; HTTPS protects it in transit).

## Download

Desktop agent installers for macOS, Windows and Ubuntu are on the
[**Releases**](https://github.com/Midocean-Technologies/mdesk/releases) page.

## Install (server)

```bash
cd ~/frappe-bench
bench get-app https://github.com/Midocean-Technologies/mdesk --branch main
bench --site your-site.example.com install-app mdesk
bench --site your-site.example.com migrate
```

Frappe Cloud: add the GitHub repository to your bench group, deploy, then install **mDesk** on
the site. Full steps, first-time setup and the desktop agent: **[docs/INSTALLATION.md](docs/INSTALLATION.md)**.

## Documentation

| Document | For |
|---|---|
| [Team onboarding](docs/ONBOARDING.md) | Picture-by-picture guide for employees, managers and admins |
| [Installation](docs/INSTALLATION.md) | Installing the app and the desktop agent, first-time setup, production checklist |
| [User guide](docs/USER_GUIDE.md) | Admins, managers and employees: daily use, settings, reports |
| [Changelog](CHANGELOG.md) | What's in each version |
| [Releasing](docs/RELEASING.md) | Making a release with installers (maintainers) |
| [Agent API](docs/AGENT_API.md) | The agent ↔ server contract (developers) |
| [Agent README](agent/README.md) | Building the desktop agent (developers) |
| [AGENTS.md](AGENTS.md) | Development rules and architecture (developers, AI agents) |

## Privacy

mDesk is built for transparent monitoring. The agent shows an icon at all times, employees must
accept the monitoring policy before their first check-in, it never records what is typed,
passwords, the webcam or the microphone, and personal computers are only tracked during work
time. Check your local law (for example India's DPDP Act, or GDPR) and tell employees how the data
is used before you start.

## Development

```bash
bench --site <test-site> run-tests --app mdesk          # server tests
cd apps/mdesk/agent/src-tauri && cargo test             # agent tests
```

This app uses `pre-commit` for formatting and linting (ruff, eslint, prettier):

```bash
cd apps/mdesk
pre-commit install
```

## License

GPL-3.0 — see [license.txt](license.txt).
