### mDesk

Employee attendance and desktop monitoring for Frappe / ERPNext / Frappe HR v16.

- **Check-in, breaks, check-out** from a desktop agent, with IP restriction (office networks,
  per-employee networks, approved work-from-home requests) and shift timing (late entry, early
  exit, break windows and limits). Every action also writes a Frappe HR *Employee Checkin*.
- **Monitoring:** active, idle and offline time; apps and website domains; screenshots (kept 7 days
  by default, admins can keep or delete); productive / unproductive / neutral rules by everyone,
  department or employee.
- **Desk:** Live Board, Day View (timeline, apps, breaks, screenshots), Screenshots manager,
  Attendance Register and Productivity reports.
- **Desktop agent** (`agent/`, Tauri 2 + Rust): macOS now; Windows and Ubuntu next.
- Settings are global with per-employee overrides (tracking window, screenshots, self view,
  networks). Personal devices are tracked only between check-in and check-out.

Requires `erpnext` and `hrms`. Developer guide: [AGENTS.md](AGENTS.md). Plan and status:
[docs/PLAN.md](docs/PLAN.md). Agent ↔ server contract: [docs/AGENT_API.md](docs/AGENT_API.md).

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch develop
bench install-app mdesk
```

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/mdesk
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

gpl-3.0
