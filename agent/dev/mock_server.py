#!/usr/bin/env python3
"""Mock mDesk server for agent development. Python 3.9+, standard library only.

Implements docs/AGENT_API.md with in-memory state so the agent can be exercised end-to-end
without Frappe:

    python3 dev/mock_server.py --port 8765 --skew 900

Enrol code: TEST-CODE (single use; restart the mock to reuse it). Every authenticated request
is HMAC-checked. GET /_mock/summary returns what was received, for scripted checks;
POST /_mock/approve approves every device waiting for approval (start with --pending).
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIX = "/api/method/mdesk.api.agent."
ARGS = None
LOCK = threading.Lock()

STATE = {
    "codes": {"TEST-CODE": {"used": False, "employee": "HR-EMP-00001", "employee_name": "Asha Rao (mock)"}},
    "devices": {},
    "segments": {},  # id -> segment
    "screenshots": [],
    "events": [],
    "rejected": [],
    "heartbeats": [],  # (local time, device status) — shows the 10 s cadence while pending
}

# Tea is multi-use (contract 0.2): any number of breaks, max_minutes is the daily total.
BREAKS = [
    {"break_type": "Lunch", "max_minutes": 45, "per_day": 1, "allow_multiple": False,
     "window_start": None, "window_end": None},
    {"break_type": "Tea", "max_minutes": 30, "per_day": 0, "allow_multiple": True,
     "window_start": None, "window_end": None},
]


def minutes_used(work, break_type, at):
    total = sum(b["end"] - b["start"] for b in work["breaks"] if b["type"] == break_type)
    cur = work["current"]
    if cur and cur["type"] == break_type:
        total += at - cur["start"]
    return total / 60


def break_entry(work, b, at):
    """One entry of `breaks` with remaining_today / remaining_minutes as in AGENT_API.md."""
    used_count = sum(1 for x in work["breaks"] if x["type"] == b["break_type"])
    if work["current"] and work["current"]["type"] == b["break_type"]:
        used_count += 1
    if b["allow_multiple"]:
        left_min = max(0, int(b["max_minutes"] - minutes_used(work, b["break_type"], at)))
        remaining_today = 1 if left_min > 0 else 0
    else:
        remaining_today = max(0, b["per_day"] - used_count)
        left_min = b["max_minutes"] if remaining_today else 0
    return {
        "break_type": b["break_type"],
        "max_minutes": b["max_minutes"],
        "remaining_today": remaining_today,
        "allow_multiple": b["allow_multiple"],
        "remaining_minutes": left_min,
        "window_start": b["window_start"],
        "window_end": b["window_end"],
    }

POLICY = (
    "<p>Your company uses <b>mDesk</b> on this computer while you are checked in.</p>"
    "<ul><li>Active and idle time, the app and website in use</li>"
    "<li>Screenshots at random moments (kept for 7 days)</li></ul>"
    "<p>Nothing is recorded during breaks or after check-out. Typed text is never recorded.</p>"
    "<script>alert('must be stripped')</script>"
)


def log(msg):
    print(time.strftime("%H:%M:%S"), "[mock]", msg, flush=True)


def now():
    return time.time() + ARGS.skew


def today_at(hh, mm):
    t = time.localtime(now())
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hh, mm, 0, 0, 0, -1))


# ----- state helpers ---------------------------------------------------------------------------


def work_of(dev):
    return dev.setdefault(
        "work",
        {"status": "Not Checked In", "check_in": None, "check_out": None, "breaks": [], "current": None},
    )


def break_seconds(work, at):
    total = sum(b["end"] - b["start"] for b in work["breaks"])
    if work["current"]:
        total += at - work["current"]["start"]
    return total


def worked_seconds(work, at):
    if not work["check_in"]:
        return 0
    end = work["check_out"] or at
    return max(0, end - work["check_in"] - break_seconds(work, min(end, at)))


def full_reply(dev, extra=None):
    at = now()
    work = work_of(dev)
    perms = dev.get("permissions") or {}
    caps = dev.get("capabilities")
    issues, warnings = [], []
    if caps is None:
        # Agents before 0.2 (no capabilities): old rules.
        if perms and not perms.get("screen_recording", True):
            issues.append("screen_recording_missing")
        if dev.get("session_type") == "wayland":
            issues.append("wayland_session")
    else:
        if not caps.get("screenshots", True) or not perms.get("screen_recording", True):
            issues.append("screen_recording_missing")
        if not caps.get("active_window", True):
            warnings.append("active_window_unavailable")
        if not caps.get("idle", True):
            warnings.append("idle_unavailable")
    approved = dev["status"] == "Approved"
    cur = work["current"]
    reply = {
        "ok": True,
        "server_time": at,
        "device_status": dev["status"],
        "employee": {"id": dev["employee"], "name": dev["employee_name"]},
        "policy": {"accepted": dev["policy_accepted"], "text": POLICY},
        "monitoring": {"ok": not issues, "issues": issues, "warnings": warnings},
        "state": {
            "status": work["status"],
            "work_day": f"{dev['employee']}-{time.strftime('%Y-%m-%d', time.localtime(at))}",
            "check_in": work["check_in"],
            "check_out": work["check_out"],
            "current_break": (
                {"break_type": cur["type"], "started_at": cur["start"], "max_minutes": cur["max_minutes"]}
                if cur
                else None
            ),
            "worked_seconds": int(worked_seconds(work, at)),
            "break_seconds": int(break_seconds(work, at)),
        },
        "shift": {
            "name": "General",
            "start": today_at(9, 30),
            "end": today_at(18, 30),
            "check_in_opens": today_at(8, 30),
            "check_in_closes": today_at(23, 59),
        },
        "breaks": [break_entry(work, b, at) for b in BREAKS],
        "config": {
            "track_now": approved and work["status"] == "Working",
            "tracking_mode": "Check-in to Check-out",
            "idle_threshold_seconds": ARGS.idle,
            "sample_seconds": ARGS.sample,
            "screenshot_interval_seconds": ARGS.screenshot_interval,
            "heartbeat_seconds": ARGS.heartbeat,
            "upload_seconds": ARGS.upload,
            "capture_titles": True,
            "capture_domains": not ARGS.no_domains,
        },
    }
    if extra:
        reply.update(extra)
    return reply


def error(code, message, status=200):
    return status, {"ok": False, "server_time": now(), "error": {"code": code, "message": message}}


# ----- methods ---------------------------------------------------------------------------------


def m_enroll(_dev, body):
    code = (body.get("code") or "").strip().upper()
    c = STATE["codes"].get(code)
    if not c:
        return error("invalid_code", "This code is not valid. Create a new one on your mDesk page.")
    if c["used"]:
        return error("code_expired", "This code was already used. Create a new one.")
    c["used"] = True
    device = f"MDEV-{len(STATE['devices']) + 1:05d}"
    secret = secrets.token_urlsafe(32)
    STATE["devices"][device] = {
        "secret": secret,
        "status": "Pending Approval" if ARGS.pending else "Approved",
        "employee": c["employee"],
        "employee_name": c["employee_name"],
        "policy_accepted": False,
        "hostname": body.get("hostname"),
        "os": body.get("os"),
        "machine_id": body.get("machine_id"),
    }
    log(f"enroll -> {device} host={body.get('hostname')} os={body.get('os')} {body.get('os_version')} "
        f"machine_id={body.get('machine_id')} agent={body.get('agent_version')}")
    return 200, {
        "ok": True,
        "server_time": now(),
        "device": device,
        "secret": secret,
        "employee": c["employee"],
        "employee_name": c["employee_name"],
        "device_status": STATE["devices"][device]["status"],
    }


def m_heartbeat(dev, body):
    dev["permissions"] = body.get("permissions")
    dev["session_type"] = body.get("session_type")
    dev["capabilities"] = body.get("capabilities")
    STATE["heartbeats"].append((round(time.time(), 1), dev["status"]))
    cur = body.get("current") or {}
    log(f"heartbeat {dev['id']} [{dev['status']}]: tracking={body.get('tracking')} idle={body.get('idle_seconds')}s "
        f"perms={body.get('permissions')} caps={body.get('capabilities')} session={body.get('session_type')} "
        f"queue={body.get('queue')} current={cur.get('app')!r}/{cur.get('domain')!r}")
    return 200, full_reply(dev)


def m_accept_policy(dev, _body):
    dev["policy_accepted"] = True
    log(f"accept_policy {dev['id']}")
    return 200, full_reply(dev, {"message": "Thank you. You can check in now."})


def guard(dev):
    if dev["status"] != "Approved":
        return error("device_not_approved", "Your admin hasn't approved this computer yet.")
    if not dev["policy_accepted"]:
        return error("policy_not_accepted", "Please accept the monitoring policy first.")
    return None


def m_check_in(dev, _body):
    g = guard(dev)
    if g:
        return g
    work = work_of(dev)
    if work["status"] != "Not Checked In":
        return error("already_checked_in", "You are already checked in today.")
    if ARGS.block_monitoring and full_reply(dev)["monitoring"]["issues"]:
        return error("monitoring_unavailable", "mDesk can't monitor this computer yet. Fix the issue shown above.")
    work.update(status="Working", check_in=now())
    log(f"check_in {dev['id']}")
    return 200, full_reply(dev, {"message": f"Checked in at {time.strftime('%H:%M', time.localtime(now()))}."})


def m_start_break(dev, body):
    g = guard(dev)
    if g:
        return g
    work = work_of(dev)
    if work["status"] == "On Break":
        return error("on_break", "You are already on a break.")
    if work["status"] != "Working":
        return error("not_checked_in", "Check in first.")
    bt = next((b for b in BREAKS if b["break_type"] == body.get("break_type")), None)
    if not bt:
        return error("break_not_allowed", "This break type is not allowed in your shift.")
    entry = break_entry(work, bt, now())
    if entry["remaining_today"] <= 0:
        what = "minutes" if bt["allow_multiple"] else "breaks"
        return error("break_limit", f"You have no {bt['break_type']} {what} left today.")
    # Multi-use: the limit for this break is what was left when it started.
    work["current"] = {"type": bt["break_type"], "start": now(), "max_minutes": entry["remaining_minutes"]}
    work["status"] = "On Break"
    log(f"start_break {dev['id']}: {bt['break_type']}")
    return 200, full_reply(dev, {"message": f"{bt['break_type']} break started."})


def m_end_break(dev, _body):
    g = guard(dev)
    if g:
        return g
    work = work_of(dev)
    if work["status"] != "On Break":
        return error("not_on_break", "You are not on a break.")
    cur = work["current"]
    cur["end"] = now()
    work["breaks"].append(cur)
    work["current"] = None
    work["status"] = "Working"
    mins = (cur["end"] - cur["start"]) / 60
    log(f"end_break {dev['id']}: {cur['type']} {mins:.1f} min")
    return 200, full_reply(dev, {"message": f"Welcome back. Break: {mins:.0f} min."})


def m_check_out(dev, _body):
    g = guard(dev)
    if g:
        return g
    work = work_of(dev)
    if work["status"] == "Checked Out":
        return error("already_checked_out", "You already checked out today.")
    if work["status"] == "Not Checked In":
        return error("not_checked_in", "You haven't checked in today.")
    if work["current"]:
        m_end_break(dev, {})
    work.update(status="Checked Out", check_out=now())
    log(f"check_out {dev['id']}: worked {worked_seconds(work, now()):.0f}s")
    return 200, full_reply(dev, {"message": f"Checked out at {time.strftime('%H:%M', time.localtime(now()))}."})


def in_work(dev, t):
    work = work_of(dev)
    if not work["check_in"] or t < work["check_in"] - 5:
        return False
    if work["check_out"] and t > work["check_out"] + 5:
        return False
    for b in work["breaks"]:
        if b["start"] + 5 < t < b["end"] - 5:
            return False
    return True


def m_activity(dev, body):
    segs = body.get("segments") or []
    if len(segs) > 500:
        return error("too_many", "At most 500 segments per call.")
    new = dup = 0
    per_app = {}
    problems = []
    at = now()
    for s in segs:
        sid = s.get("id")
        if sid in STATE["segments"]:
            dup += 1
            continue
        length = s["end"] - s["start"]
        sampled = s["active_seconds"] + s["idle_seconds"]
        if length > 60 or length <= 0:
            problems.append(f"{sid}: length {length}s")
        if sampled > length + 1:
            problems.append(f"{sid}: sampled {sampled}s > length {length}s")
        if abs(at - s["end"]) > 3600:
            problems.append(f"{sid}: end {s['end']} is {at - s['end']:.0f}s from server time (offset not applied?)")
        if not in_work(dev, (s["start"] + s["end"]) / 2):
            problems.append(f"{sid}: outside work time")
        STATE["segments"][sid] = dict(s, device=dev["id"])
        new += 1
        key = s["app"] + (f" ({s['domain']})" if s.get("domain") else "")
        a, i = per_app.get(key, (0, 0))
        per_app[key] = (a + s["active_seconds"], i + s["idle_seconds"])
    apps = ", ".join(f"{k} {a}s active/{i}s idle" for k, (a, i) in per_app.items())
    log(f"activity {dev['id']}: {new} new, {dup} duplicate | {apps}")
    for p in problems:
        log(f"  PROBLEM {p}")
    STATE["rejected"].extend(problems)
    return 200, {"ok": True, "server_time": now(), "accepted": new, "duplicates": dup}


def jpeg_size(data):
    """(width, height) from a JPEG's SOF marker."""
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + length
    return None


def m_screenshot(dev, body):
    if ARGS.screenshot_interval == 0:
        return error("screenshots_disabled", "Screenshots are off for you.")
    raw = body.get("image") or ""
    if len(raw) > 4 * 1024 * 1024:
        return error("too_large", "Screenshot too large.")
    data = base64.b64decode(raw)
    if data[:2] != b"\xff\xd8":
        return error("bad_image", "Not a JPEG.")
    if not in_work(dev, body.get("taken_at", 0)):
        return error("not_tracking", "Screenshot taken outside work time.")
    size = jpeg_size(data)
    STATE["screenshots"].append({k: body.get(k) for k in ("id", "taken_at", "monitor", "app", "domain", "activity_pct")})
    log(f"screenshot {dev['id']}: monitor {body.get('monitor')} {size} {len(data) // 1024} KB "
        f"activity {body.get('activity_pct')}% app={body.get('app')!r} domain={body.get('domain')!r}")
    if ARGS.save_dir:
        os.makedirs(ARGS.save_dir, exist_ok=True)
        with open(os.path.join(ARGS.save_dir, f"{body.get('id')}.jpg"), "wb") as f:
            f.write(data)
    return 200, {"ok": True, "server_time": now()}


def m_event(dev, body):
    STATE["events"].append({"device": dev["id"], "type": body.get("type"), "details": body.get("details")})
    log(f"event {dev['id']}: {body.get('type')} {json.dumps(body.get('details'))}")
    return 200, {"ok": True, "server_time": now()}


METHODS = {
    "enroll": m_enroll,
    "heartbeat": m_heartbeat,
    "accept_policy": m_accept_policy,
    "check_in": m_check_in,
    "start_break": m_start_break,
    "end_break": m_end_break,
    "check_out": m_check_out,
    "activity": m_activity,
    "screenshot": m_screenshot,
    "event": m_event,
}


def authenticate(headers, method, raw):
    device = headers.get("X-MDesk-Device") or ""
    dev = STATE["devices"].get(device)
    if not dev:
        return None, error("auth_failed", "Unknown device.", 401)
    try:
        ts = int(headers.get("X-MDesk-Timestamp") or "")
    except ValueError:
        return None, error("auth_failed", "Bad timestamp.", 401)
    if abs(now() - ts) > 600:
        log(f"clock_skew from {device}: agent ts {ts} vs server {now():.0f} ({ts - now():+.0f}s)")
        return None, error("clock_skew", "This computer's clock is wrong.", 401)
    expected = hmac.new(dev["secret"].encode(), f"{ts}\n{method}\n".encode() + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, headers.get("X-MDesk-Signature") or ""):
        log(f"bad signature from {device} on {method}")
        return None, error("auth_failed", "Signature mismatch.", 401)
    if dev["status"] == "Revoked":
        return None, error("device_revoked", "This computer was removed from mDesk.", 401)
    dev["id"] = device
    return dev, None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet default access log
        pass

    def send_json(self, status, payload):
        data = json.dumps({"message": payload}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/_mock/summary":
            with LOCK:
                segs = list(STATE["segments"].values())
                summary = {
                    "devices": {k: {kk: v[kk] for kk in ("status", "policy_accepted")} | {"work": v.get("work")}
                                for k, v in STATE["devices"].items()},
                    "segments": len(segs),
                    "active_seconds": sum(s["active_seconds"] for s in segs),
                    "idle_seconds": sum(s["idle_seconds"] for s in segs),
                    "apps": sorted({s["app"] for s in segs}),
                    "screenshots": len(STATE["screenshots"]),
                    "events": [e["type"] for e in STATE["events"]],
                    "problems": STATE["rejected"],
                    "heartbeats": STATE["heartbeats"],
                }
            data = json.dumps(summary, indent=2, default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        if self.path.startswith("/_mock/approve"):
            with LOCK:
                approved = [k for k, d in STATE["devices"].items() if d["status"] == "Pending Approval"]
                for k in approved:
                    STATE["devices"][k]["status"] = "Approved"
            log(f"approved by admin (mock): {approved}")
            data = json.dumps({"approved": approved}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if not self.path.startswith(PREFIX):
            self.send_response(404)
            self.end_headers()
            return
        method = self.path[len(PREFIX):].split("?")[0]
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        fn = METHODS.get(method)
        if not fn:
            self.send_response(404)
            self.end_headers()
            return
        with LOCK:
            dev = None
            if method != "enroll":
                dev, err = authenticate(self.headers, method, raw)
                if err:
                    self.send_json(*err)
                    return
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                self.send_json(*error("bad_json", "Body is not JSON.", 400))
                return
            status, payload = fn(dev, body)
        self.send_json(status, payload)


def main():
    global ARGS
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--skew", type=float, default=0, help="server clock = local clock + SKEW seconds")
    p.add_argument("--pending", action="store_true", help="new devices start as Pending Approval")
    p.add_argument("--block-monitoring", action="store_true", help="refuse check-in while monitoring has issues")
    p.add_argument("--sample", type=int, default=5)
    p.add_argument("--upload", type=int, default=15)
    p.add_argument("--heartbeat", type=int, default=10)
    p.add_argument("--idle", type=int, default=300)
    p.add_argument("--screenshot-interval", type=int, default=30)
    p.add_argument("--save-dir", default=None, help="save received screenshots here")
    p.add_argument("--no-domains", action="store_true", help="tell the agent not to read browser domains")
    ARGS = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", ARGS.port), Handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    log(f"listening on http://127.0.0.1:{ARGS.port} (skew {ARGS.skew:+.0f}s, code TEST-CODE)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        segs = STATE["segments"].values()
        log(f"summary: {len(segs)} segments, {sum(s['active_seconds'] for s in segs)}s active, "
            f"{sum(s['idle_seconds'] for s in segs)}s idle, {len(STATE['screenshots'])} screenshots, "
            f"events={[e['type'] for e in STATE['events']]}, problems={len(STATE['rejected'])}")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
