"""Small helpers shared by mDesk services (time conversion, codes, constants)."""

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, now_datetime

ADMIN_ROLES = ("System Manager", "mDesk Admin")
MANAGER_ROLE = "mDesk Manager"

NOT_CHECKED_IN = "Not Checked In"
WORKING = "Working"
ON_BREAK = "On Break"
CHECKED_OUT = "Checked Out"
ACTIVE_STATUSES = (WORKING, ON_BREAK)

INHERIT = "Use Global Setting"
TRACK_CHECKIN = "Check-in to Check-out"
TRACK_SHIFT = "Shift Hours"
TRACK_ALWAYS = "Always"


def _tz() -> ZoneInfo:
	return ZoneInfo(get_system_timezone())


def now() -> datetime:
	"""Current time in the system timezone, naive, whole seconds (how Frappe stores Datetime)."""
	return now_datetime().replace(microsecond=0)


def now_epoch() -> float:
	"""Real unix time. Never use `now().timestamp()`: `now()` is naive *system-timezone* time and
	`.timestamp()` reads a naive datetime in the *server OS* timezone, which is UTC on Frappe Cloud
	(that bug put every agent timestamp 5.5 hours in the future on an Asia/Kolkata site)."""
	return time.time()


def from_epoch(ts: float) -> datetime:
	return datetime.fromtimestamp(float(ts), _tz()).replace(tzinfo=None, microsecond=0)


def to_epoch(value) -> float | None:
	if not value:
		return None
	return get_datetime(value).replace(tzinfo=_tz()).timestamp()


def work_day_name(employee: str, on_date) -> str:
	"""Name of an mDesk Work Day; must match the DocType's autoname `{employee}-{date}`."""
	return f"{employee}-{frappe.utils.getdate(on_date).isoformat()}"


def is_admin(user: str | None = None) -> bool:
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return bool(set(frappe.get_roles(user)) & set(ADMIN_ROLES))
