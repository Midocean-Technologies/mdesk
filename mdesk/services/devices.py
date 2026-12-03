"""Device enrolment, request signing and heartbeats."""

import hashlib
import hmac
import json
import secrets
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime
from frappe.utils.password import get_decrypted_password, remove_encrypted_password

from mdesk.exceptions import AgentError
from mdesk.services.events import log_event
from mdesk.services.settings import get_settings
from mdesk.utils import ACTIVE_STATUSES, now, now_epoch

DOCTYPE = "mDesk Device"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_MINUTES = 30
MAX_SKEW_SECONDS = 600
DEVICE_FIELDS = [
	"name",
	"employee",
	"employee_name",
	"ownership",
	"status",
	"hostname",
	"os",
	"last_seen",
	"last_ip",
	"monitoring_ok",
	"monitoring_issues",
	"monitoring_issue_codes",
	"policy_accepted_on",
	"agent_version",
]


def _hash(code: str) -> str:
	return hashlib.sha256(code.strip().upper().replace(" ", "").encode()).hexdigest()


def new_code(device_name: str) -> dict:
	"""Issue a single-use enrolment code for `device_name` (shown once, stored hashed)."""
	raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
	code = f"{raw[:4]}-{raw[4:]}"
	expires = now() + timedelta(minutes=CODE_MINUTES)
	frappe.db.set_value(
		DOCTYPE,
		device_name,
		{
			"enrollment_code_hash": _hash(code),
			"enrollment_expires": expires,
			"status": "Waiting for Agent",
		},
	)
	# A new code always invalidates the old agent: it must enrol again.
	remove_encrypted_password(DOCTYPE, device_name, "device_secret")
	return {"device": device_name, "code": code, "expires": expires}


def create_device(employee: str, ownership: str = "Company") -> dict:
	doc = frappe.get_doc({"doctype": DOCTYPE, "employee": employee, "ownership": ownership})
	doc.insert(ignore_permissions=True)
	return new_code(doc.name)


def enroll(payload: dict, ip: str) -> dict:
	code = (payload.get("code") or "").strip()
	if not code:
		raise AgentError("invalid_code", _("Enter the enrolment code from mDesk."))
	name = frappe.db.get_value(
		DOCTYPE, {"enrollment_code_hash": _hash(code), "status": "Waiting for Agent"}, "name"
	)
	if not name:
		raise AgentError("invalid_code", _("This code is not valid. Create a new one in mDesk."))
	doc = frappe.get_doc(DOCTYPE, name, for_update=True)
	if not doc.enrollment_expires or get_datetime(doc.enrollment_expires) < now():
		raise AgentError("code_expired", _("This code has expired. Create a new one in mDesk."))

	secret = secrets.token_urlsafe(32)
	approved = not cint(get_settings().require_device_approval)
	doc.update(
		{
			"hostname": (payload.get("hostname") or "")[:140],
			"os": (payload.get("os") or "")[:40],
			"os_version": (payload.get("os_version") or "")[:140],
			"machine_id": (payload.get("machine_id") or "")[:140],
			"agent_version": (payload.get("agent_version") or "")[:40],
			"enrollment_code_hash": None,
			"enrollment_expires": None,
			"enrolled_on": now(),
			"last_ip": ip,
			"device_secret": secret,
		}
	)
	doc.flags.mdesk_action = True
	doc.status = "Approved" if approved else "Pending Approval"
	doc.save(ignore_permissions=True)
	log_event(
		"Device Enrolled", employee=doc.employee, device=doc.name, ip=ip, details={"hostname": doc.hostname}
	)
	return {
		"device": doc.name,
		"secret": secret,
		"employee": doc.employee,
		"employee_name": doc.employee_name,
		"device_status": doc.status,
	}


def signature(secret: str, timestamp, method: str, body: bytes) -> str:
	message = f"{timestamp}\n{method}\n".encode() + (body or b"")
	return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def authenticate(method: str) -> frappe._dict:
	"""Verify the agent's signed request and return the device row."""
	device_id = frappe.get_request_header("X-MDesk-Device") or ""
	timestamp = frappe.get_request_header("X-MDesk-Timestamp") or ""
	sig = (frappe.get_request_header("X-MDesk-Signature") or "").lower()
	if not (device_id and timestamp and sig):
		raise AgentError("auth_failed", "Missing authentication headers.", 401)
	device = frappe.db.get_value(DOCTYPE, device_id, DEVICE_FIELDS, as_dict=True)
	if not device or device.status == "Waiting for Agent":
		raise AgentError("auth_failed", "Unknown device. Enrol this computer again.", 401)
	secret = get_decrypted_password(DOCTYPE, device_id, "device_secret", raise_exception=False)
	if not secret:
		raise AgentError("auth_failed", "Unknown device. Enrol this computer again.", 401)
	body = frappe.request.get_data() if frappe.request else b""
	if not hmac.compare_digest(signature(secret, timestamp, method, body), sig):
		raise AgentError("auth_failed", "Invalid signature.", 401)
	if device.status == "Blocked":
		raise AgentError("device_revoked", _("This computer has been blocked by your admin."), 401)
	try:
		skew = float(timestamp) - now_epoch()
	except ValueError:
		raise AgentError("auth_failed", "Invalid timestamp.", 401)
	if abs(skew) > MAX_SKEW_SECONDS:
		raise AgentError("clock_skew", "Clock difference too large; resync.", 401)
	device.clock_skew_seconds = skew
	return device


BLOCKING_ISSUES = ("screen_recording_missing", "wayland_session")


def _issues(payload: dict) -> list[str]:
	"""Codes for what the agent can't do. BLOCKING_ISSUES stop check-in (setting); others warn.

	Agents from 0.2 report `capabilities`; older ones are judged by permissions and session type.
	"""
	codes = []
	permissions = payload.get("permissions") or {}
	capabilities = payload.get("capabilities")
	# Only permissions the agent can't work without count. Accessibility is reported by the macOS
	# agent but not needed (window titles come from screen recording), so it never blocks check-in.
	if permissions.get("screen_recording") is False or (
		isinstance(capabilities, dict) and capabilities.get("screenshots") is False
	):
		codes.append("screen_recording_missing")
	if isinstance(capabilities, dict):
		if capabilities.get("active_window") is False:
			codes.append("active_window_unavailable")
		if capabilities.get("idle") is False:
			codes.append("idle_unavailable")
	elif (payload.get("session_type") or "").lower() == "wayland":
		codes.append("wayland_session")
	return codes


ISSUE_TEXT = {
	"screen_recording_missing": "Screen recording permission is off",
	"wayland_session": "Ubuntu is running on Wayland (update the agent, or log in with 'Ubuntu on Xorg')",
	"active_window_unavailable": "Can't see the app in use (GNOME on Wayland: enable the mDesk extension)",
	"idle_unavailable": "Can't read idle time",
}


def _recent_event(device_name: str, event_type: str, at, minutes: int = 60) -> bool:
	return bool(
		frappe.db.exists(
			"mDesk Agent Event",
			{
				"device": device_name,
				"event_type": event_type,
				"occurred_at": (">=", at - timedelta(minutes=minutes)),
			},
		)
	)


def heartbeat(device: frappe._dict, payload: dict, ip: str, at=None) -> frappe._dict:
	"""Store the agent's health and current activity; log changes as events."""
	at = at or now()
	issues = _issues(payload)
	ok = not any(code in BLOCKING_ISSUES for code in issues)
	current = payload.get("current") or {}
	queue = payload.get("queue") or {}
	values = {
		"last_seen": at,
		"last_ip": ip,
		"agent_version": (payload.get("agent_version") or device.agent_version or "")[:40],
		"os_version": (payload.get("os_version") or "")[:140],
		"session_type": (payload.get("session_type") or "")[:40],
		"monitoring_ok": int(ok),
		"monitoring_issues": "; ".join(ISSUE_TEXT.get(i, i) for i in issues),
		"monitoring_issue_codes": ",".join(issues),
		"tracking": int(bool(payload.get("tracking"))),
		"current_app": (current.get("app") or "")[:140],
		"current_title": (current.get("title") or "")[:255],
		"current_domain": (current.get("domain") or "")[:140],
		"idle_seconds": cint(payload.get("idle_seconds")),
		"clock_skew_seconds": round(device.get("clock_skew_seconds") or 0, 1),
		"queued_items": cint(queue.get("segments")) + cint(queue.get("screenshots")),
	}
	frappe.db.set_value(DOCTYPE, device.name, values, update_modified=False)

	work_day = frappe.db.get_value(
		"mDesk Work Day",
		{"employee": device.employee, "status": ("in", ACTIVE_STATUSES)},
		["name", "offline_alerted"],
		as_dict=True,
	)
	wd_name = work_day.name if work_day else None
	if bool(cint(device.monitoring_ok)) != ok and device.last_seen:
		log_event(
			"Permission Restored" if ok else "Permission Missing",
			employee=device.employee,
			device=device.name,
			work_day=wd_name,
			ip=ip,
			at=at,
			details={"issues": issues},
		)
	if (
		work_day
		and device.last_ip
		and device.last_ip != ip
		and not _recent_event(device.name, "IP Changed", at)
	):
		# Mobile networks change IP every few minutes: log at most one IP change per hour.
		log_event(
			"IP Changed",
			employee=device.employee,
			device=device.name,
			work_day=wd_name,
			ip=ip,
			at=at,
			details={"from": device.last_ip, "to": ip},
		)
	if work_day and cint(work_day.offline_alerted):
		frappe.db.set_value("mDesk Work Day", wd_name, "offline_alerted", 0, update_modified=False)
		log_event(
			"Agent Back Online", employee=device.employee, device=device.name, work_day=wd_name, ip=ip, at=at
		)
	if abs(device.get("clock_skew_seconds") or 0) > 120:
		last = frappe.db.get_value(
			"mDesk Agent Event",
			{"device": device.name, "event_type": "Clock Changed"},
			"occurred_at",
			order_by="occurred_at desc",
		)
		if not last or get_datetime(last) < at - timedelta(hours=1):
			log_event(
				"Clock Changed",
				employee=device.employee,
				device=device.name,
				work_day=wd_name,
				ip=ip,
				at=at,
				details={"skew_seconds": round(device.clock_skew_seconds)},
			)
	device.update(values)
	return device


def record_agent_event(device: frappe._dict, payload: dict, ip: str):
	mapping = {
		"agent_started": "Agent Started",
		"agent_stopping": "Agent Stopping",
		"permission_missing": "Permission Missing",
		"permission_restored": "Permission Restored",
		"clock_changed": "Clock Changed",
		"session_locked": "Session Locked",
		"session_unlocked": "Session Unlocked",
	}
	event_type = mapping.get(payload.get("type"))
	if not event_type:
		raise AgentError("bad_request", "unknown event type")
	details = payload.get("details")
	log_event(
		event_type,
		employee=device.employee,
		device=device.name,
		ip=ip,
		details=json.dumps(details or {})[:2000],
	)


def accept_policy(device: frappe._dict, ip: str):
	if not device.policy_accepted_on:
		frappe.db.set_value(DOCTYPE, device.name, "policy_accepted_on", now(), update_modified=False)
		log_event("Policy Accepted", employee=device.employee, device=device.name, ip=ip)
