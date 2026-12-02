# mDesk agent API (v1)

The contract between the desktop agent (`agent/`) and the mDesk Frappe app
(`mdesk/api/agent.py`). Change both sides together and bump `API_VERSION` when a change is not
backwards compatible.

## Transport

- Base URL: `{server}/api/method/mdesk.api.agent.<method>` (e.g. `http://mdesk-test.localhost:8004`).
- Every call is `POST` with a JSON body and `Content-Type: application/json`.
- Frappe wraps the reply: the payload is in `message`.
- Every reply has `ok` (bool). On a business error `ok` is `false` and `error` is
  `{"code": "<code>", "message": "<text for the employee>"}`. HTTP status is 200 for business
  errors, 401 for authentication errors (`code` = `auth_failed`, `device_revoked`, `clock_skew`).
- Every reply carries `server_time` (unix seconds, float).

## Authentication (all methods except `enroll`)

Headers:

| Header | Value |
|---|---|
| `X-MDesk-Device` | device id returned by `enroll` (e.g. `MDEV-00001`) |
| `X-MDesk-Timestamp` | unix seconds as an integer, **server-corrected** (see below) |
| `X-MDesk-Signature` | lowercase hex `HMAC-SHA256(secret, "{timestamp}\n{method}\n{raw_body}")` |

`method` is the last path segment (`heartbeat`, `check_in`, …). `raw_body` is the exact bytes sent.

Clock: the agent keeps `offset = server_time - local_time` from every reply and uses
`local_time + offset` for the timestamp header **and for every timestamp it sends** (segment
start/end, screenshot time). If the timestamp is more than 600 s away from the server clock the
server answers 401 `clock_skew` with `server_time`; the agent updates its offset and retries once.

## Methods

### `enroll` (no auth)

Body: `{"code": "ABCD-2345", "hostname": "...", "os": "macos|windows|linux", "os_version": "...",
"machine_id": "...", "agent_version": "0.1.0"}`

The code is created on the desk (employee: *My mDesk → Add this computer*; admin: *mDesk Device →
New*). It is single use and expires after 30 minutes.

Reply: `{"ok": true, "device": "MDEV-00001", "secret": "<base64url>", "employee": "HR-EMP-00001",
"employee_name": "...", "device_status": "Pending Approval|Approved", "server_time": ...}`

Errors: `invalid_code`, `code_expired`. Rate limited per IP.

### `heartbeat`

Sent every `config.heartbeat_seconds` (default 60) and right after start-up.

Body:

```json
{
  "agent_version": "0.1.0",
  "os_version": "macOS 26.2",
  "session_type": "aqua|windows|x11|wayland",
  "permissions": {"screen_recording": true, "accessibility": true},
  "idle_seconds": 12,
  "current": {"app": "Google Chrome", "title": "...", "domain": "github.com"},
  "tracking": true,
  "queue": {"segments": 0, "screenshots": 0}
}
```

Reply (`state`, `shift`, `breaks`, `config` are also returned by every attendance method):

```json
{
  "ok": true,
  "server_time": 1764570000.0,
  "device_status": "Pending Approval|Approved|Blocked",
  "employee": {"id": "HR-EMP-00001", "name": "Asha Rao"},
  "policy": {"accepted": false, "text": "<html>"},
  "monitoring": {"ok": true, "issues": ["screen_recording_missing", "wayland_session"]},
  "state": {
    "status": "Not Checked In|Working|On Break|Checked Out",
    "work_day": "HR-EMP-00001-2026-12-01",
    "check_in": 1764563400.0, "check_out": null,
    "current_break": {"break_type": "Lunch", "started_at": 1764568000.0, "max_minutes": 45},
    "worked_seconds": 5400, "break_seconds": 900
  },
  "shift": {"name": "General", "start": 1764561600.0, "end": 1764594000.0,
            "check_in_opens": 1764558000.0, "check_in_closes": 1764597600.0},
  "breaks": [{"break_type": "Lunch", "max_minutes": 45, "remaining_today": 1,
              "window_start": "13:00", "window_end": "14:30"}],
  "config": {
    "track_now": true,
    "tracking_mode": "Check-in to Check-out|Shift Hours|Always",
    "idle_threshold_seconds": 300,
    "sample_seconds": 5,
    "screenshot_interval_seconds": 600,
    "heartbeat_seconds": 60,
    "upload_seconds": 60,
    "capture_titles": true,
    "capture_domains": true
  }
}
```

`shift` is `null` when the employee has no shift today. `config.track_now` is the only switch the
agent needs: sample activity and take screenshots only while it is `true`.

`monitoring.issues` is a list of **codes**: `screen_recording_missing`, `wayland_session`. The agent
shows its own text and fix-it button for each. `permissions.accessibility` is informational only and
never blocks check-in.

### `accept_policy`

Body `{}`. Records that the employee accepted the monitoring policy shown in `policy.text`.
The agent shows the policy and blocks check-in until it is accepted.

### `check_in`, `end_break`, `check_out`

Body `{}`. `start_break` body: `{"break_type": "Lunch"}`.

Reply: same shape as `heartbeat` plus `"message"` (text to show the employee).

Error codes: `device_not_approved`, `policy_not_accepted`, `monitoring_unavailable`,
`employee_inactive`, `monitoring_disabled`, `outside_network`, `no_shift`, `check_in_not_open`,
`check_in_closed`, `already_checked_in`, `not_checked_in`, `already_checked_out`, `on_break`,
`not_on_break`, `break_not_allowed`, `break_window`, `break_limit`.

The server uses **its own clock** and **the IP it sees** for every attendance action.

### `activity`

Body: `{"segments": [{"id": "<uuid4>", "start": 1764570000, "end": 1764570060, "app": "Code",
"title": "agent.py — mdesk", "domain": "", "active_seconds": 55, "idle_seconds": 5}]}`

- A segment covers one app/title/domain for at most 60 s; `active_seconds + idle_seconds` equals
  the sampled time in it.
- A sample is *active* when the OS idle time is below `idle_threshold_seconds`, else *idle*.
- Ids make uploads idempotent: re-sending a segment is safe. Max 500 segments per call.

Reply: `{"ok": true, "accepted": 12, "duplicates": 0}`.

### `screenshot`

Body: `{"id": "<uuid4>", "taken_at": 1764570123, "monitor": 0, "app": "...", "title": "...",
"domain": "...", "activity_pct": 80, "image": "<base64 JPEG>"}`

One call per monitor. JPEG, longest side at most 1920 px, about 60 % quality. The server makes the
thumbnail and applies blur when it is enabled.

Errors: `screenshots_disabled`, `not_tracking`, `too_large` (> 4 MB).

### `event`

Body: `{"type": "agent_started|agent_stopping|permission_missing|permission_restored|clock_changed|session_locked|session_unlocked", "details": {...}}`

## Agent behaviour summary

1. Not enrolled → show the enrol screen (server URL + code).
2. Enrolled → heartbeat loop. Show status, shift, timer and the buttons the state allows.
3. Policy not accepted → show the policy with *I accept*; check-in disabled until then.
4. `config.track_now` → sample every `sample_seconds`, build segments, upload every
   `upload_seconds`, take one screenshot at a random moment inside each screenshot interval.
5. Offline → keep segments and screenshots in a local queue and send them later (same ids).
6. There is no *Quit* in the tray menu. Stopping or uninstalling needs an admin (see `docs/PLAN.md`).
