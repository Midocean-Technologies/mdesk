"""mDesk Agent Events (health and tamper log) and the notifications they raise."""

import json

import frappe

from mdesk.utils import now

SEVERITY = {
	"Agent Offline": "Alert",
	"Permission Missing": "Alert",
	"Clock Changed": "Warning",
	"Check-in Blocked": "Warning",
	"Auto Check-out": "Warning",
	"Agent Stopping": "Warning",
	"IP Changed": "Info",
}
NOTIFY = {"Agent Offline", "Permission Missing", "Clock Changed", "Auto Check-out"}


def log_event(
	event_type: str,
	employee: str | None = None,
	device: str | None = None,
	work_day: str | None = None,
	details=None,
	ip: str | None = None,
	at=None,
	severity: str | None = None,
) -> str:
	if isinstance(details, dict | list):
		details = json.dumps(details, default=str)
	doc = frappe.get_doc(
		{
			"doctype": "mDesk Agent Event",
			"event_type": event_type,
			"severity": severity or SEVERITY.get(event_type, "Info"),
			"occurred_at": at or now(),
			"employee": employee,
			"device": device,
			"work_day": work_day,
			"ip": ip,
			"details": (details or "")[:2000],
		}
	).insert(ignore_permissions=True)
	if event_type in NOTIFY and employee:
		_notify_manager(doc)
	return doc.name


def _notify_manager(event):
	"""In-app notification to the employee's manager (reports_to → user)."""
	manager = frappe.db.get_value("Employee", event.employee, "reports_to")
	user = manager and frappe.db.get_value("Employee", manager, "user_id")
	if not user:
		return
	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"for_user": user,
			"type": "Alert",
			"document_type": "mDesk Agent Event",
			"document_name": event.name,
			"subject": frappe._("mDesk: {0} — {1}").format(
				frappe.bold(event.employee_name or event.employee), event.event_type
			),
		}
	).insert(ignore_permissions=True)
