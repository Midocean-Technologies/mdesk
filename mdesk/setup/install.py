"""Install / migrate hooks. Everything here is idempotent."""

import frappe
from frappe.utils import cint

from mdesk.setup import custom_fields

ROLES = ("mDesk Admin", "mDesk Manager")

DEFAULT_POLICY = """<h4>How mDesk works on this computer</h4>
<p>Your employer uses mDesk to record attendance and work time. While mDesk is tracking, it records:</p>
<ul>
<li>your check-in, breaks and check-out, and the network (IP address) you used;</li>
<li>whether the computer is in use (keyboard or mouse activity), not what you type;</li>
<li>the app in front and, for browsers, the website domain (not page contents);</li>
<li>window titles, if your employer enabled them;</li>
<li>screenshots at random moments, if your employer enabled them.</li>
</ul>
<p>mDesk never records keystrokes, passwords, your webcam or microphone. On a personal computer it
records only between check-in and check-out.</p>
<p>Your manager and mDesk administrators can see this data. You can see your own timeline and
screenshots when your employer allows it. Screenshots are deleted automatically after the
retention period.</p>"""

DEFAULT_BREAKS = (
	{"break_name": "Lunch", "max_minutes": 45, "times_per_day": 1},
	{"break_name": "Tea", "max_minutes": 15, "times_per_day": 2},
)

SETTINGS_DEFAULTS = {
	"enabled": 1,
	"tracking_mode": "Check-in to Check-out",
	"pause_on_breaks": 1,
	"idle_threshold_minutes": 5,
	"capture_titles": 1,
	"capture_domains": 1,
	"screenshot_interval_minutes": 10,
	"screenshot_retention_days": 7,
	"screenshot_quality": "Medium",
	"activity_retention_days": 90,
	"employee_can_see_timeline": 1,
	"employee_can_see_screenshots": 1,
	"network_mode": "Office Networks",
	"wfh_allows_anywhere": 1,
	"require_shift": 1,
	"block_if_monitoring_unavailable": 1,
	"offline_alert_minutes": 10,
	"require_device_approval": 1,
}


def after_install():
	setup(first_install=True)


def after_migrate():
	setup(first_install=False)


def setup(first_install: bool = False):
	create_roles()
	custom_fields.apply()
	set_settings_defaults(first_install)
	if first_install:
		create_default_breaks()
	add_indexes()
	frappe.clear_cache(doctype="Employee")


def create_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def set_settings_defaults(first_install: bool):
	"""Fill defaults for settings that are empty (new fields get a value on migrate)."""
	settings = frappe.get_single("mDesk Settings")
	changed = False
	for field, value in SETTINGS_DEFAULTS.items():
		current = settings.get(field)
		is_check = settings.meta.get_field(field).fieldtype == "Check"
		if current in (None, "") or (first_install and is_check and cint(current) != value):
			settings.set(field, value)
			changed = True
	if not settings.policy_text:
		settings.policy_text = DEFAULT_POLICY
		changed = True
	if changed:
		settings.flags.ignore_permissions = True
		settings.save()


def create_default_breaks():
	for row in DEFAULT_BREAKS:
		if not frappe.db.exists("mDesk Break Type", row["break_name"]):
			frappe.get_doc({"doctype": "mDesk Break Type", "enabled": 1, **row}).insert(
				ignore_permissions=True
			)


def add_indexes():
	frappe.db.add_index("mDesk Activity Log", ["employee", "date"])
	frappe.db.add_index("mDesk Activity Log", ["work_day"])
	frappe.db.add_index("mDesk Screenshot", ["employee", "date"])
	frappe.db.add_index("mDesk Screenshot", ["work_day"])
	frappe.db.add_index("mDesk Work Day", ["employee", "status"])
	frappe.db.add_index("mDesk Agent Event", ["employee", "occurred_at"])
