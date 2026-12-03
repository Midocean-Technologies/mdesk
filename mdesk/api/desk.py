"""Endpoints used by mDesk desk pages (Live Board, Day View, Screenshots) and forms."""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, get_url, getdate

from mdesk.services import devices, workday
from mdesk.services.access import (
	SCREENSHOTS,
	TIMELINE,
	can_view,
	my_employee,
	visible_employees,
)
from mdesk.services.settings import effective, get_settings
from mdesk.utils import (
	ACTIVE_STATUSES,
	CHECKED_OUT,
	MANAGER_ROLE,
	NOT_CHECKED_IN,
	ON_BREAK,
	is_admin,
	now,
	work_day_name,
)


def _is_manager() -> bool:
	return MANAGER_ROLE in frappe.get_roles()


def _require_admin():
	if not is_admin():
		frappe.throw(_("Only mDesk admins can do this."), frappe.PermissionError)


def _names(value) -> list[str]:
	if isinstance(value, str):
		value = json.loads(value) if value.strip().startswith("[") else [value]
	return [v for v in (value or []) if isinstance(v, str)]


@frappe.whitelist()
def me() -> dict:
	employee = my_employee()
	eff = effective(employee) if employee else None
	return {
		"employee": employee,
		"employee_name": eff.employee_name if eff else None,
		"is_admin": is_admin(),
		"is_manager": _is_manager(),
		"see_timeline": bool(eff and eff.see_timeline),
		"see_screenshots": bool(eff and eff.see_screenshots),
		"server_url": get_url(),
	}


@frappe.whitelist()
def my_ip() -> str:
	"""The caller's public IP as the server sees it (used to set up office networks)."""
	from mdesk.services.network import client_ip

	return client_ip()


@frappe.whitelist(methods=["POST"])
def create_enrollment_code(employee: str | None = None, ownership: str | None = None) -> dict:
	"""Employees create a code for their own computer; admins for anyone."""
	mine = my_employee()
	if employee and employee != mine:
		_require_admin()
		ownership = ownership if ownership in ("Company", "Personal") else "Company"
	else:
		employee = mine
		if not employee:
			frappe.throw(_("Your user is not linked to an active Employee."))
		ownership = ownership if ownership in ("Company", "Personal") else "Personal"
	out = devices.create_device(employee, ownership)
	out["server_url"] = get_url()
	return out


@frappe.whitelist()
def employees() -> list[dict]:
	allowed = visible_employees(what=TIMELINE)
	filters = {"status": "Active", "mdesk_enabled": 1}
	if allowed is not None:
		filters["name"] = ("in", allowed or [""])
	return frappe.get_all(
		"Employee",
		filters=filters,
		fields=["name", "employee_name", "department", "image"],
		order_by="employee_name asc",
	)


# --------------------------------------------------------------------------- live board


def _live_status(wd, device, idle_threshold: int, offline_after: timedelta, at) -> str:
	if not wd or wd.status == NOT_CHECKED_IN:
		return "Not Checked In"
	if wd.status == CHECKED_OUT:
		return "Checked Out"
	if wd.status == ON_BREAK:
		return "On Break"
	if not device or not device.last_seen or at - get_datetime(device.last_seen) > offline_after:
		return "Offline"
	if cint(device.idle_seconds) >= idle_threshold:
		return "Idle"
	return "Active"


def leaves_on(employees: list[str], on_date) -> dict:
	"""Frappe HR Leave Applications covering `on_date`: approved (submitted) or applied (open)."""
	rows = frappe.get_all(
		"Leave Application",
		filters={
			"employee": ("in", employees or [""]),
			"from_date": ("<=", on_date),
			"to_date": (">=", on_date),
			"docstatus": ("<", 2),
			"status": ("in", ["Open", "Approved"]),
		},
		fields=[
			"name",
			"employee",
			"leave_type",
			"from_date",
			"to_date",
			"status",
			"docstatus",
			"half_day",
			"half_day_date",
		],
		order_by="docstatus desc, from_date asc",
	)
	out = {}
	for r in rows:
		approved = r.docstatus == 1 and r.status == "Approved"
		applied = r.docstatus == 0 and r.status == "Open"
		if not (approved or applied):
			continue
		current = out.get(r.employee)
		if current and current["approved"]:
			continue  # an approved leave beats a pending one
		half_day = bool(cint(r.half_day)) and (
			not r.half_day_date or getdate(r.half_day_date) == getdate(on_date) or r.from_date == r.to_date
		)
		out[r.employee] = {
			"name": r.name,
			"leave_type": r.leave_type,
			"from_date": r.from_date,
			"to_date": r.to_date,
			"approved": approved,
			"half_day": half_day,
		}
	return out


@frappe.whitelist()
def live_board(department: str | None = None, show_all: int = 0) -> dict:
	"""Cards for employees who connected a computer (any device record), or everyone."""
	if not (is_admin() or _is_manager()):
		frappe.throw(_("Only managers and mDesk admins can open the live board."), frappe.PermissionError)
	at = now()
	settings = get_settings()
	idle_threshold = max(60, cint(settings.idle_threshold_minutes) * 60)
	offline_after = timedelta(minutes=max(2, cint(settings.offline_alert_minutes) or 10))

	people = employees()
	if department:
		people = [p for p in people if p.department == department]
	if not cint(show_all):
		with_device = set(
			frappe.get_all(
				"mDesk Device",
				filters={"employee": ("in", [p.name for p in people] or [""])},
				pluck="employee",
				distinct=True,
			)
		)
		people = [p for p in people if p.name in with_device]
	names = [p.name for p in people] or [""]

	days = frappe.get_all(
		"mDesk Work Day",
		filters={"employee": ("in", names)},
		or_filters={"status": ("in", ACTIVE_STATUSES), "date": (">=", at.date() - timedelta(days=1))},
		fields=["name", "employee", "status", "date"],
		order_by="date desc",
	)
	by_employee = {}
	for d in days:
		current = by_employee.get(d.employee)
		if d.status in ACTIVE_STATUSES and (not current or current.status not in ACTIVE_STATUSES):
			by_employee[d.employee] = d
		elif not current and getdate(d.date) == at.date():
			by_employee[d.employee] = d

	device_rows = frappe.get_all(
		"mDesk Device",
		filters={"employee": ("in", names), "status": "Approved"},
		fields=[
			"name",
			"employee",
			"last_seen",
			"idle_seconds",
			"current_app",
			"current_domain",
			"tracking",
			"monitoring_ok",
			"monitoring_issues",
			"ownership",
			"hostname",
		],
		order_by="last_seen desc",
	)
	device_by_employee = {}
	for d in device_rows:
		device_by_employee.setdefault(d.employee, d)

	shots = {}
	if names != [""]:
		for row in frappe.db.sql(
			"""select s.employee, s.thumbnail, s.taken_at from `tabmDesk Screenshot` s
			join (select employee, max(taken_at) t from `tabmDesk Screenshot`
				where employee in %(names)s and date >= %(since)s group by employee) m
			on m.employee = s.employee and m.t = s.taken_at""",
			{"names": names, "since": at.date() - timedelta(days=1)},
			as_dict=True,
		):
			shots[row.employee] = row

	leaves = leaves_on([p.name for p in people], at.date())
	cards, counts = [], {}
	for p in people:
		row = by_employee.get(p.name)
		doc = frappe.get_doc("mDesk Work Day", row.name) if row else None
		wd = frappe._dict(workday.live(doc, at)) if doc else None
		device = device_by_employee.get(p.name)
		status = _live_status(wd, device, idle_threshold, offline_after, at)
		leave = leaves.get(p.name)
		if leave and leave["approved"] and not leave["half_day"] and status == "Not Checked In":
			status = "On Leave"
		counts[status] = counts.get(status, 0) + 1
		st = workday.state(p.name, at) if wd else {}
		shot = shots.get(p.name)
		cards.append(
			{
				"employee": p.name,
				"employee_name": p.employee_name,
				"department": p.department,
				"image": p.image,
				"status": status,
				"work_day": wd.name if wd else None,
				"check_in": wd.check_in if wd else None,
				"check_out": wd.check_out if wd else None,
				"late_entry": cint(wd.late_entry) if wd else 0,
				"worked_seconds": st.get("worked_seconds", 0),
				"active_seconds": flt(wd.active_time) if wd else 0,
				"productivity_pct": flt(wd.productivity_pct) if wd else 0,
				"activity_pct": flt(wd.activity_pct) if wd else 0,
				"current_break": st.get("current_break"),
				"current_app": device.current_app if device and status in ("Active", "Idle") else None,
				"current_domain": device.current_domain if device and status in ("Active", "Idle") else None,
				"device": device.name if device else None,
				"monitoring_ok": cint(device.monitoring_ok) if device else None,
				"monitoring_issues": device.monitoring_issues if device else None,
				"last_seen": device.last_seen if device else None,
				"last_screenshot": shot.thumbnail if shot else None,
				"last_screenshot_at": shot.taken_at if shot else None,
				"leave": leave,
			}
		)
	order = ["Active", "Idle", "On Break", "Offline", "On Leave", "Not Checked In", "Checked Out"]
	cards.sort(key=lambda c: (order.index(c["status"]), c["employee_name"] or ""))
	return {"cards": cards, "counts": counts, "server_time": at}


# --------------------------------------------------------------------------- day view


def _bars(rows) -> list[dict]:
	bars = []
	for r in rows:
		if cint(r.outside_work):
			kind = "outside"
		elif cint(r.idle_seconds) > cint(r.active_seconds):
			kind = "idle"
		else:
			kind = (r.category or "Neutral").lower()
			if kind == "uncategorised":
				kind = "neutral"
		start, end = get_datetime(r.start), get_datetime(r.end)
		if bars and bars[-1]["kind"] == kind and (start - bars[-1]["_end"]).total_seconds() <= 20:
			bars[-1]["_end"] = max(end, bars[-1]["_end"])
			bars[-1]["apps"][r.domain or r.app or ""] = bars[-1]["apps"].get(
				r.domain or r.app or "", 0
			) + cint(r.active_seconds)
			continue
		bars.append(
			{
				"kind": kind,
				"_start": start,
				"_end": end,
				"apps": {r.domain or r.app or "": cint(r.active_seconds)},
			}
		)
	out = []
	for b in bars:
		top = sorted(b["apps"].items(), key=lambda kv: -kv[1])[:3]
		out.append(
			{"kind": b["kind"], "start": b["_start"], "end": b["_end"], "top": [k for k, _v in top if k]}
		)
	return out


@frappe.whitelist()
def day_view(employee: str, date: str | None = None) -> dict:
	if not can_view(employee, TIMELINE):
		frappe.throw(_("You can't see this employee's timeline."), frappe.PermissionError)
	date = getdate(date) if date else now().date()
	name = work_day_name(employee, date)
	wd = None
	if frappe.db.exists("mDesk Work Day", name):
		wd = workday.live(frappe.get_doc("mDesk Work Day", name))

	rows = frappe.get_all(
		"mDesk Activity Log",
		filters={"work_day": name},
		fields=[
			"start",
			"end",
			"app",
			"domain",
			"category",
			"active_seconds",
			"idle_seconds",
			"outside_work",
		],
		order_by="start asc",
		limit=5000,
	)
	apps = frappe.db.sql(
		"""select app, domain, category, sum(active_seconds) active, sum(idle_seconds) idle
		from `tabmDesk Activity Log` where work_day=%s and outside_work=0
		group by app, domain, category order by active desc limit 25""",
		name,
		as_dict=True,
	)
	shots = []
	if can_view(employee, SCREENSHOTS):
		shots = frappe.get_all(
			"mDesk Screenshot",
			filters={"work_day": name},
			fields=[
				"name",
				"taken_at",
				"thumbnail",
				"image",
				"app",
				"domain",
				"title",
				"activity_pct",
				"category",
				"keep",
				"monitor",
			],
			order_by="taken_at asc",
		)
	events = []
	if is_admin() or (_is_manager() and employee != my_employee()):
		events = frappe.get_all(
			"mDesk Agent Event",
			filters={"work_day": name},
			fields=["occurred_at", "event_type", "severity", "details"],
			order_by="occurred_at asc",
		)
	emp = frappe.db.get_value("Employee", employee, ["employee_name", "department", "image"], as_dict=True)
	return {
		"employee": employee,
		"employee_name": emp.employee_name,
		"department": emp.department,
		"image": emp.image,
		"date": date,
		"work_day": wd,
		"bars": _bars(rows),
		"apps": apps,
		"screenshots": shots,
		"events": events,
		"can_manage_screenshots": is_admin(),
		"server_time": now(),
	}


# --------------------------------------------------------------------------- screenshots


@frappe.whitelist()
def screenshot_list(
	employee: str | None = None,
	date: str | None = None,
	department: str | None = None,
	kept_only: int = 0,
	start: int = 0,
	page_length: int = 60,
) -> dict:
	filters = {}
	if employee:
		filters["employee"] = employee
	if date:
		filters["date"] = getdate(date)
	if cint(kept_only):
		filters["keep"] = 1
	if department:
		filters["employee"] = (
			"in",
			frappe.get_all("Employee", filters={"department": department}, pluck="name") or [""],
		)
		if employee:
			filters["employee"] = employee
	rows = frappe.get_list(
		"mDesk Screenshot",
		filters=filters,
		fields=[
			"name",
			"employee",
			"employee_name",
			"date",
			"taken_at",
			"thumbnail",
			"image",
			"app",
			"domain",
			"title",
			"activity_pct",
			"category",
			"keep",
			"monitor",
		],
		order_by="taken_at desc",
		start=cint(start),
		page_length=min(200, cint(page_length) or 60),
	)
	settings = get_settings()
	return {
		"screenshots": rows,
		"can_manage": is_admin(),
		"retention_days": cint(settings.screenshot_retention_days),
		"interval_minutes": cint(settings.screenshot_interval_minutes),
	}


@frappe.whitelist(methods=["POST"])
def set_keep(names, keep: int = 1) -> int:
	_require_admin()
	names = _names(names)
	for name in names:
		frappe.db.set_value("mDesk Screenshot", name, "keep", 1 if cint(keep) else 0)
	return len(names)


@frappe.whitelist(methods=["POST"])
def delete_screenshots(names) -> int:
	_require_admin()
	from mdesk.services.screenshots import delete

	names = _names(names)
	work_days = set(
		frappe.get_all("mDesk Screenshot", filters={"name": ("in", names or [""])}, pluck="work_day")
	)
	count = delete(names)
	for wd in work_days:
		if wd:
			workday.recompute(wd)
	return count


@frappe.whitelist(methods=["POST"])
def delete_day_screenshots(employee: str, date: str) -> int:
	_require_admin()
	names = frappe.get_all(
		"mDesk Screenshot", filters={"employee": employee, "date": getdate(date)}, pluck="name"
	)
	return delete_screenshots(names)


# --------------------------------------------------------------------------- app review

CATEGORIES = ("Productive", "Unproductive", "Neutral")


def _require_reviewer():
	if not (is_admin() or _is_manager()):
		frappe.throw(_("Only managers and mDesk admins can review apps."), frappe.PermissionError)


def _usage(employees: list[str] | None, days: int) -> dict:
	"""Active seconds and people per (type, pattern) over the last `days`, for `employees`."""
	conditions = ["date >= %(since)s", "outside_work = 0"]
	values = {"since": now().date() - timedelta(days=days)}
	if employees is not None:
		conditions.append("employee in %(employees)s")
		values["employees"] = employees or [""]
	where = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""select if(domain != '', 'Website', 'Application') rule_type,
			lower(if(domain != '', domain, app)) pattern,
			sum(active_seconds) active, count(distinct employee) people, max(title) sample_title
		from `tabmDesk Activity Log` where {where}
		group by rule_type, pattern""",
		values,
		as_dict=True,
	)
	return {(r.rule_type, r.pattern): r for r in rows}


@frappe.whitelist()
def app_suggestions(days: int = 7) -> dict:
	"""Apps and websites the team used that nobody has classified yet, most used first."""
	_require_reviewer()
	days = max(1, min(90, cint(days) or 7))
	team = visible_employees(what=TIMELINE)
	usage = _usage(team, days)
	rules = frappe.get_all(
		"mDesk App Rule",
		filters={"category": "Uncategorised", "enabled": 1, "applies_to": "Everyone"},
		fields=["name", "rule_type", "pattern", "first_seen", "first_seen_by"],
	)
	department_rules = {}
	for r in frappe.get_all(
		"mDesk App Rule",
		filters={"applies_to": "Department", "enabled": 1},
		fields=["rule_type", "pattern", "department", "category"],
	):
		department_rules.setdefault((r.rule_type, r.pattern.lower()), []).append(
			{"department": r.department, "category": r.category}
		)
	names = dict(frappe.get_all("Employee", fields=["name", "employee_name"], as_list=True))
	out = []
	for r in rules:
		key = (r.rule_type, (r.pattern or "").lower())
		u = usage.get(key)
		if team is not None and not u:
			continue  # managers see what their own team used
		out.append(
			{
				"name": r.name,
				"rule_type": r.rule_type,
				"pattern": r.pattern,
				"first_seen": r.first_seen,
				"first_seen_by": names.get(r.first_seen_by) if r.first_seen_by else None,
				"active_seconds": flt(u.active) if u else 0,
				"people": cint(u.people) if u else 0,
				"sample_title": (u.sample_title or "")[:140] if u else "",
				"department_rules": department_rules.get(key, []),
			}
		)
	out.sort(key=lambda x: (-x["active_seconds"], x["pattern"].lower()))
	reviewed = frappe.get_all(
		"mDesk App Rule",
		filters={"reviewed_on": ("is", "set")},
		fields=[
			"name",
			"rule_type",
			"pattern",
			"category",
			"applies_to",
			"department",
			"employee",
			"reviewed_by",
			"reviewed_on",
		],
		order_by="reviewed_on desc",
		limit=20,
	)
	return {"suggestions": out, "reviewed": reviewed, "days": days, "is_admin": is_admin()}


@frappe.whitelist(methods=["POST"])
def classify_apps(names, category: str, department: str | None = None) -> int:
	"""Set the category of suggested rules — for everyone, or as a rule for one department."""
	_require_reviewer()
	if category not in CATEGORIES:
		frappe.throw(_("Choose Productive, Unproductive or Neutral."))
	if department and not frappe.db.exists("Department", department):
		frappe.throw(_("Department {0} not found").format(department))
	count = 0
	for name in _names(names):
		rule = frappe.get_doc("mDesk App Rule", name)
		if department:
			existing = frappe.db.get_value(
				"mDesk App Rule",
				{
					"rule_type": rule.rule_type,
					"pattern": rule.pattern,
					"applies_to": "Department",
					"department": department,
				},
				"name",
			)
			target = (
				frappe.get_doc("mDesk App Rule", existing) if existing else frappe.new_doc("mDesk App Rule")
			)
			target.update(
				{
					"rule_type": rule.rule_type,
					"pattern": rule.pattern,
					"applies_to": "Department",
					"department": department,
					"category": category,
					"enabled": 1,
				}
			)
			target.save(ignore_permissions=True)
		else:
			rule.category = category
			rule.save(ignore_permissions=True)
		count += 1
	return count
