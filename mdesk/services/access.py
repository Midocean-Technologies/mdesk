"""Who can see whose mDesk data.

- System Manager / mDesk Admin: everyone.
- mDesk Manager: employees who report to them (directly or indirectly).
- Employee: their own devices always; their own timeline / screenshots only when the
  "employees can see their own …" setting (global, or overridden on the Employee) allows it.
"""

import frappe

from mdesk.services.settings import effective
from mdesk.utils import MANAGER_ROLE, is_admin

TIMELINE, SCREENSHOTS, DEVICES, EVENTS = "timeline", "screenshots", "devices", "events"


def my_employee(user: str | None = None) -> str | None:
	user = user or frappe.session.user
	if user in ("Guest", "Administrator"):
		return None
	return frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")


def team(user: str | None = None) -> list[str]:
	"""Employees reporting to `user`'s employee record, at any depth."""
	user = user or frappe.session.user
	# Cache per web request only (frappe.local is reset between requests, not between tests).
	cache = frappe.local.__dict__.setdefault("mdesk_team_cache", {}) if frappe.request else {}
	if user in cache:
		return cache[user]
	me = my_employee(user)
	found, frontier = [], [me] if me else []
	while frontier:
		children = frappe.get_all("Employee", filters={"reports_to": ("in", frontier)}, pluck="name")
		children = [c for c in children if c not in found and c != me]
		found.extend(children)
		frontier = children
	cache[user] = found
	return found


def visible_employees(user: str | None = None, what: str = TIMELINE) -> list[str] | None:
	"""None means "everyone"; otherwise the list of employees `user` may see for `what`."""
	user = user or frappe.session.user
	if is_admin(user):
		return None
	employees = set()
	if MANAGER_ROLE in frappe.get_roles(user):
		employees.update(team(user))
	me = my_employee(user)
	if me:
		if what == DEVICES:
			employees.add(me)
		elif what in (TIMELINE, SCREENSHOTS):
			eff = effective(me)
			if (what == TIMELINE and eff.see_timeline) or (what == SCREENSHOTS and eff.see_screenshots):
				employees.add(me)
	return sorted(employees)


def can_view(employee: str, what: str = TIMELINE, user: str | None = None) -> bool:
	allowed = visible_employees(user, what)
	return allowed is None or employee in allowed


# --------------------------------------------------------------------------- hooks

_WHAT = {
	"mDesk Work Day": TIMELINE,
	"mDesk Activity Log": TIMELINE,
	"mDesk Screenshot": SCREENSHOTS,
	"mDesk Device": DEVICES,
	"mDesk Agent Event": EVENTS,
}


def _condition(doctype: str, user: str | None) -> str:
	allowed = visible_employees(user, _WHAT[doctype])
	if allowed is None:
		return ""
	if not allowed:
		return "1=0"
	values = ", ".join(frappe.db.escape(e) for e in allowed)
	return f"`tab{doctype}`.`employee` in ({values})"


def _has_permission(doc, user=None, permission_type=None) -> bool:
	allowed = visible_employees(user, _WHAT[doc.doctype])
	return allowed is None or doc.employee in allowed


def work_day_query(user=None, doctype=None):
	return _condition("mDesk Work Day", user)


def activity_log_query(user=None, doctype=None):
	return _condition("mDesk Activity Log", user)


def screenshot_query(user=None, doctype=None):
	return _condition("mDesk Screenshot", user)


def device_query(user=None, doctype=None):
	return _condition("mDesk Device", user)


def agent_event_query(user=None, doctype=None):
	return _condition("mDesk Agent Event", user)


def has_permission(doc, ptype=None, user=None, debug=False):
	return _has_permission(doc, user, ptype)
