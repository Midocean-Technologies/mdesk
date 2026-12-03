"""Endpoints for the mDesk desktop agent. Contract: docs/AGENT_API.md.

All endpoints are guest-callable POSTs; every call except `enroll` is authenticated with the
device's HMAC signature (services/devices.authenticate). Business errors come back as
{"ok": false, "error": {"code", "message"}} so the agent can show them to the employee.
"""

import frappe
from frappe.rate_limiter import rate_limit

from mdesk.exceptions import AgentError
from mdesk.services import activity as activity_service
from mdesk.services import devices, network, screenshots, shift, workday
from mdesk.services.settings import effective, get_settings
from mdesk.utils import now, now_epoch, to_epoch

API_VERSION = 1


def _payload() -> dict:
	data = dict(frappe.local.form_dict or {})
	data.pop("cmd", None)
	return data


def _respond(fn, method: str | None, auth: bool = True) -> dict:
	payload = _payload()  # read before set_user(), which clears form_dict
	ip = network.client_ip()
	user = frappe.session.user
	try:
		device = devices.authenticate(method) if auth else None
		# Agent calls run as Administrator so HR hooks behave as for a system action;
		# every record still names the device and employee it came from.
		frappe.set_user("Administrator")
		result = fn(device, payload, ip) or {}
		result.setdefault("ok", True)
	except AgentError as e:
		if e.http_status != 200:
			frappe.local.response.http_status_code = e.http_status
		result = {"ok": False, "error": {"code": e.code, "message": e.message, **e.extra}}
	finally:
		# Back to Guest so no session is saved or cookie set for this request.
		frappe.set_user(user)
	result["server_time"] = now_epoch()
	result["api_version"] = API_VERSION
	return result


def _shift_payload(employee: str, at):
	s = shift.current_shift(employee, at)
	if not s:
		return None, None
	return s, {
		"name": s.name,
		"start": to_epoch(s.start),
		"end": to_epoch(s.end),
		"check_in_opens": to_epoch(s.actual_start),
		"check_in_closes": to_epoch(s.actual_end),
	}


def _breaks_payload(employee: str, state: dict, s, at) -> list[dict]:
	wd_name = state.get("work_day")
	breaks = []
	if wd_name:
		wd = frappe.get_doc("mDesk Work Day", wd_name)
		if wd.shift_type:
			s = shift.shift_by_name(wd.shift_type, wd.shift_start, wd.shift_end)
		breaks = wd.breaks
	out = []
	for r in shift.break_rules(s):
		usage = shift.break_usage(r, breaks, at)
		out.append(
			{
				"break_type": r.break_type,
				"max_minutes": r.max_minutes,
				"allow_multiple": bool(r.allow_multiple),
				"remaining_today": usage.remaining_today,
				"remaining_minutes": usage.remaining_minutes,
				"window_start": r.window_start,
				"window_end": r.window_end,
			}
		)
	return out


def _full_state(device: frappe._dict, extra: dict | None = None) -> dict:
	at = now()
	eff = effective(device.employee, device)
	settings = get_settings()
	st = workday.state(device.employee, at)
	s, shift_payload = _shift_payload(device.employee, at)
	codes = [i for i in (device.get("monitoring_issue_codes") or "").split(",") if i]
	issues = [c for c in codes if c in devices.BLOCKING_ISSUES]
	warnings = [c for c in codes if c not in devices.BLOCKING_ISSUES]
	approved = device.status == "Approved"
	track_now = (
		approved and bool(device.policy_accepted_on) and workday.is_tracking_time(device.employee, eff, at)
	)
	shot_side, shot_quality = screenshots.quality_for(settings.get("screenshot_quality"))
	result = {
		"device_status": device.status,
		"employee": {"id": device.employee, "name": eff.employee_name},
		"policy": {
			"accepted": bool(device.policy_accepted_on),
			"text": settings.policy_text or "",
		},
		"monitoring": {"ok": not issues, "issues": issues, "warnings": warnings},
		"state": st,
		"shift": shift_payload,
		"breaks": _breaks_payload(device.employee, st, s, at),
		"config": {
			"track_now": track_now,
			"tracking_mode": eff.tracking_mode,
			"idle_threshold_seconds": eff.idle_threshold_seconds,
			"sample_seconds": 5,
			"screenshot_interval_seconds": eff.screenshot_interval_seconds,
			"heartbeat_seconds": 60,
			"upload_seconds": 60,
			"capture_titles": eff.capture_titles,
			"capture_domains": eff.capture_domains,
			"screenshot_max_side": shot_side,
			"screenshot_quality": shot_quality,
		},
	}
	if extra:
		result.update(extra)
	return result


# --------------------------------------------------------------------------- endpoints


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=15 * 60)
def enroll(**kwargs) -> dict:
	return _respond(lambda _device, payload, ip: devices.enroll(payload, ip), None, auth=False)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def heartbeat(**kwargs) -> dict:
	def run(device, payload, ip):
		device = devices.heartbeat(device, payload, ip)
		return _full_state(device)

	return _respond(run, "heartbeat")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def accept_policy(**kwargs) -> dict:
	def run(device, payload, ip):
		devices.accept_policy(device, ip)
		device.policy_accepted_on = now()
		return _full_state(device)

	return _respond(run, "accept_policy")


def _attendance(action):
	def run(device, payload, ip):
		if action == "check_in":
			out = workday.check_in(device, ip)
		elif action == "start_break":
			out = workday.start_break(device, ip, (payload.get("break_type") or "").strip())
		elif action == "end_break":
			out = workday.end_break(device, ip)
		else:
			out = workday.check_out(device, ip)
		return _full_state(device, {"message": out.message})

	return run


@frappe.whitelist(allow_guest=True, methods=["POST"])
def check_in(**kwargs) -> dict:
	return _respond(_attendance("check_in"), "check_in")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def start_break(**kwargs) -> dict:
	return _respond(_attendance("start_break"), "start_break")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def end_break(**kwargs) -> dict:
	return _respond(_attendance("end_break"), "end_break")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def check_out(**kwargs) -> dict:
	return _respond(_attendance("check_out"), "check_out")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def activity(**kwargs) -> dict:
	return _respond(
		lambda device, payload, ip: activity_service.ingest(device, payload.get("segments")), "activity"
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def screenshot(**kwargs) -> dict:
	def run(device, payload, ip):
		if device.status != "Approved":
			raise AgentError("device_not_approved", "This computer is not approved yet.")
		return screenshots.save(device, payload)

	return _respond(run, "screenshot")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def event(**kwargs) -> dict:
	def run(device, payload, ip):
		devices.record_agent_event(device, payload, ip)
		return {}

	return _respond(run, "event")
