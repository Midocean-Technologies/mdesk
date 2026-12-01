"""Effective mDesk settings for one employee: global defaults with per-employee overrides."""

import frappe
from frappe.utils import cint

from mdesk.utils import INHERIT, TRACK_CHECKIN

EMPLOYEE_FIELDS = (
	"name",
	"status",
	"department",
	"user_id",
	"employee_name",
	"mdesk_enabled",
	"mdesk_tracking_mode",
	"mdesk_pause_on_breaks",
	"mdesk_screenshots",
	"mdesk_screenshot_interval",
	"mdesk_see_timeline",
	"mdesk_see_screenshots",
	"mdesk_network_mode",
)


def get_settings():
	return frappe.get_cached_doc("mDesk Settings")


def _choice(value, default):
	"""Resolve an employee override ("Use Global Setting" / blank = inherit)."""
	return default if value in (None, "", INHERIT) else value


def _yes_no(value, default) -> bool:
	if value == "Yes":
		return True
	if value == "No":
		return False
	return bool(cint(default))


def effective(employee: str, device=None) -> frappe._dict:
	"""Settings that apply to `employee` (and to `device`, when given).

	Personal devices are always limited to check-in → check-out tracking (owner decision D4).
	"""
	s = get_settings()
	emp = frappe.db.get_value("Employee", employee, EMPLOYEE_FIELDS, as_dict=True)
	if not emp:
		frappe.throw(frappe._("Employee {0} not found").format(employee), frappe.DoesNotExistError)

	tracking_mode = _choice(emp.mdesk_tracking_mode, s.tracking_mode or TRACK_CHECKIN)
	if device is not None and device.get("ownership") == "Personal":
		tracking_mode = TRACK_CHECKIN

	shots = emp.mdesk_screenshots or INHERIT
	if shots == "Off":
		interval_minutes = 0
	elif shots == "Custom Interval":
		interval_minutes = cint(emp.mdesk_screenshot_interval)
	else:
		interval_minutes = cint(s.screenshot_interval_minutes)

	network_mode = _choice(emp.mdesk_network_mode, s.network_mode or "Office Networks")
	networks = []
	if network_mode == "Selected Networks":
		networks = frappe.get_all(
			"mDesk Employee Network",
			filters={"parent": employee, "parenttype": "Employee"},
			pluck="network",
		)

	return frappe._dict(
		employee=emp.name,
		employee_name=emp.employee_name,
		employee_status=emp.status,
		department=emp.department,
		user=emp.user_id,
		enabled=bool(cint(s.enabled)) and bool(cint(emp.mdesk_enabled)),
		tracking_mode=tracking_mode,
		pause_on_breaks=_yes_no(emp.mdesk_pause_on_breaks, s.pause_on_breaks),
		idle_threshold_seconds=max(60, cint(s.idle_threshold_minutes or 5) * 60),
		screenshot_interval_seconds=max(0, interval_minutes) * 60,
		capture_titles=bool(cint(s.capture_titles)),
		capture_domains=bool(cint(s.capture_domains)),
		blur=bool(cint(s.blur_screenshots)),
		see_timeline=_yes_no(emp.mdesk_see_timeline, s.employee_can_see_timeline),
		see_screenshots=_yes_no(emp.mdesk_see_screenshots, s.employee_can_see_screenshots),
		network_mode=network_mode,
		networks=networks,
	)
