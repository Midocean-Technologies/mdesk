"""Scheduled jobs: offline alerts, automatic check-out, retention clean-up."""

from datetime import datetime, time, timedelta

import frappe
from frappe.utils import add_days, cint, get_datetime, today

from mdesk.services import screenshots, shift, workday
from mdesk.services.events import log_event
from mdesk.services.settings import get_settings
from mdesk.utils import ACTIVE_STATUSES, now


def _last_seen(employee: str):
	return frappe.db.get_value(
		"mDesk Device",
		{"employee": employee, "status": "Approved"},
		"last_seen",
		order_by="last_seen desc",
	)


def _open_days():
	return frappe.get_all(
		"mDesk Work Day",
		filters={"status": ("in", ACTIVE_STATUSES)},
		fields=[
			"name",
			"employee",
			"check_in",
			"offline_alerted",
			"shift_type",
			"shift_start",
			"shift_end",
			"date",
		],
	)


def check_offline(at=None):
	"""Every 5 minutes: alert when a checked-in employee's agent stops reporting."""
	at = at or now()
	settings = get_settings()
	alert_after = timedelta(minutes=cint(settings.offline_alert_minutes) or 10)
	auto_after = cint(settings.auto_check_out_offline_minutes)
	for row in _open_days():
		check_in = get_datetime(row.check_in)
		seen = _last_seen(row.employee)
		reference = max(get_datetime(seen), check_in) if seen else check_in
		gap = at - reference
		if gap >= alert_after and not cint(row.offline_alerted):
			frappe.db.set_value("mDesk Work Day", row.name, "offline_alerted", 1, update_modified=False)
			log_event(
				"Agent Offline",
				employee=row.employee,
				work_day=row.name,
				at=at,
				details={"last_seen": str(seen or ""), "minutes": int(gap.total_seconds() // 60)},
			)
		if auto_after and gap >= timedelta(minutes=auto_after):
			wd = frappe.get_doc("mDesk Work Day", row.name, for_update=True)
			workday._do_check_out(wd, None, None, reference, auto_reason="offline")
		else:
			workday.recompute(row.name, at)


def auto_check_out(at=None):
	"""Every 15 minutes: close days whose check-out window has passed (employee forgot)."""
	at = at or now()
	for row in _open_days():
		if row.shift_type and row.shift_start and row.shift_end:
			s = shift.shift_by_name(
				row.shift_type, get_datetime(row.shift_start), get_datetime(row.shift_end)
			)
			deadline = s.actual_end
			out_at = s.end
		else:
			deadline = datetime.combine(get_datetime(row.date).date(), time(23, 59, 59))
			out_at = deadline
		if at <= deadline:
			continue
		seen = _last_seen(row.employee)
		if seen and get_datetime(seen) < out_at:
			out_at = get_datetime(seen)
		wd = frappe.get_doc("mDesk Work Day", row.name, for_update=True)
		workday._do_check_out(wd, None, None, out_at, auto_reason="forgot_check_out")


def purge_old_data():
	"""Daily: delete expired screenshots and old activity details (totals stay on work days)."""
	screenshots.purge_expired()
	days = cint(get_settings().activity_retention_days) or 90
	frappe.db.delete("mDesk Activity Log", {"date": ("<", add_days(today(), -days))})


def notify_new_suggestions(at=None):
	"""Daily: tell managers and admins how many new apps/websites are waiting to be classified."""
	at = at or now()
	new = frappe.db.count(
		"mDesk App Rule",
		{"auto_created": 1, "category": "Uncategorised", "first_seen": (">=", at - timedelta(days=1))},
	)
	if not new:
		return 0
	waiting = frappe.db.count("mDesk App Rule", {"category": "Uncategorised", "enabled": 1})
	users = set(
		frappe.get_all(
			"Has Role",
			filters={"role": ("in", ["mDesk Admin", "mDesk Manager"]), "parenttype": "User"},
			pluck="parent",
		)
	)
	users = [
		u for u in users if u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled")
	]
	for user in users:
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": user,
				"type": "Alert",
				"subject": frappe._("mDesk: {0} new apps or websites to review ({1} waiting)").format(
					new, waiting
				),
				"link": "/desk/mdesk-app-review",
			}
		).insert(ignore_permissions=True)
	return len(users)
