"""Shared fixtures for mDesk tests. Tests roll back in tearDown, so nothing here persists."""

from datetime import datetime, time

import frappe

from mdesk.services.activity import clear_rules_cache
from mdesk.services.devices import DEVICE_FIELDS
from mdesk.utils import to_epoch

# A fixed Monday in the past so shift and break windows are predictable.
DAY = datetime(2026, 11, 16).date()
SHIFT = "_Test mDesk Shift"
NETWORK = "_Test mDesk Office"
OFFICE_IP = "203.0.113.25"
HOME_IP = "198.51.100.7"


def at(hh: int, mm: int = 0, ss: int = 0, day=DAY) -> datetime:
	return datetime.combine(day, time(hh, mm, ss))


def company() -> str:
	return (
		frappe.defaults.get_global_default("company") or frappe.get_all("Company", pluck="name", limit=1)[0]
	)


def set_settings(**values):
	for field, value in values.items():
		frappe.db.set_single_value("mDesk Settings", field, value)
	frappe.clear_document_cache("mDesk Settings", "mDesk Settings")


def reset_caches():
	clear_rules_cache()
	frappe.clear_document_cache("mDesk Settings", "mDesk Settings")


def make_shift() -> str:
	if not frappe.db.exists("Shift Type", SHIFT):
		frappe.get_doc(
			{
				"doctype": "Shift Type",
				"name": SHIFT,
				"start_time": "09:00:00",
				"end_time": "18:00:00",
				"begin_check_in_before_shift_start_time": 60,
				"allow_check_out_after_shift_end_time": 120,
				"enable_late_entry_marking": 1,
				"late_entry_grace_period": 10,
				"enable_early_exit_marking": 1,
				"early_exit_grace_period": 10,
				"mdesk_breaks": [
					{"break_type": "Lunch", "window_start": "12:30:00", "window_end": "15:00:00"},
					{"break_type": "Tea"},
				],
			}
		).insert(ignore_permissions=True)
	for name, minutes, times in (("Lunch", 45, 1), ("Tea", 15, 2)):
		if not frappe.db.exists("mDesk Break Type", name):
			frappe.get_doc(
				{
					"doctype": "mDesk Break Type",
					"break_name": name,
					"max_minutes": minutes,
					"times_per_day": times,
				}
			).insert(ignore_permissions=True)
	return SHIFT


def make_network(ranges: str = "203.0.113.0/24") -> str:
	if not frappe.db.exists("mDesk Office Network", NETWORK):
		frappe.get_doc(
			{"doctype": "mDesk Office Network", "network_name": NETWORK, "ip_ranges": ranges}
		).insert(ignore_permissions=True)
	return NETWORK


def make_department(label: str) -> str:
	abbr = frappe.get_cached_value("Company", company(), "abbr")
	name = f"{label} - {abbr}"
	if not frappe.db.exists("Department", name):
		frappe.get_doc(
			{
				"doctype": "Department",
				"department_name": label,
				"company": company(),
				"parent_department": "All Departments",
			}
		).insert(ignore_permissions=True)
	return name


def make_user(email: str, roles=("Employee",)) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"roles": [{"role": r} for r in roles],
			}
		).insert(ignore_permissions=True)
	return email


def make_employee(first_name: str, department: str | None = None, reports_to=None, user=None, **extra) -> str:
	make_shift()
	doc = frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": first_name,
			"last_name": "Test",
			"gender": "Female",
			"date_of_birth": "1990-01-01",
			"date_of_joining": "2024-01-01",
			"company": company(),
			"department": department,
			"default_shift": SHIFT,
			"reports_to": reports_to,
			"user_id": user,
			"status": "Active",
			"mdesk_enabled": 1,
			**extra,
		}
	).insert(ignore_permissions=True)
	return doc.name


def make_device(employee: str, ownership: str = "Company", approved=True, policy=True, monitoring_ok=True):
	doc = frappe.get_doc({"doctype": "mDesk Device", "employee": employee, "ownership": ownership})
	doc.insert(ignore_permissions=True)
	doc.flags.mdesk_action = True
	doc.status = "Approved" if approved else "Pending Approval"
	doc.policy_accepted_on = at(8, 0) if policy else None
	doc.monitoring_ok = 1 if monitoring_ok else 0
	doc.monitoring_issues = None if monitoring_ok else "Screen recording permission is off"
	doc.device_secret = "test-secret"
	doc.save(ignore_permissions=True)
	return device_row(doc.name)


def device_row(name: str):
	return frappe._dict(frappe.db.get_value("mDesk Device", name, DEVICE_FIELDS, as_dict=True))


def segment(start: datetime, seconds: int = 60, app="Code", domain="", title="", active=None, idle=0):
	import uuid

	active = seconds - idle if active is None else active
	return {
		"id": str(uuid.uuid4()),
		"start": to_epoch(start),
		"end": to_epoch(start) + seconds,
		"app": app,
		"domain": domain,
		"title": title,
		"active_seconds": active,
		"idle_seconds": idle,
	}


def tiny_jpeg_b64() -> str:
	import base64
	from io import BytesIO

	from PIL import Image

	out = BytesIO()
	Image.new("RGB", (64, 40), (30, 60, 90)).save(out, format="JPEG")
	return base64.b64encode(out.getvalue()).decode()
