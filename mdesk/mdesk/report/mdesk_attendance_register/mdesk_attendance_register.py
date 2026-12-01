# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import add_days, get_first_day, getdate, today


def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	from_date = getdate(filters.from_date or get_first_day(today()))
	to_date = getdate(filters.to_date or today())
	conditions = {"date": ("between", [from_date, to_date]), "check_in": ("is", "set")}
	for key in ("employee", "department", "status"):
		if filters.get(key):
			conditions[key] = filters.get(key)
	if filters.get("only_flags"):
		conditions["name"] = (
			"in",
			frappe.get_all(
				"mDesk Work Day",
				filters=conditions,
				or_filters={"late_entry": 1, "early_exit": 1, "break_overrun": 1, "auto_checked_out": 1},
				pluck="name",
			)
			or [""],
		)

	rows = frappe.get_list(
		"mDesk Work Day",
		filters=conditions,
		fields=[
			"name",
			"date",
			"employee",
			"employee_name",
			"department",
			"shift_type",
			"status",
			"check_in",
			"check_out",
			"late_entry",
			"early_exit",
			"break_overrun",
			"auto_checked_out",
			"work_from_home",
			"time_at_work",
			"break_time",
			"active_time",
			"idle_time",
			"offline_time",
			"productivity_pct",
			"check_in_ip",
		],
		order_by="date desc, employee_name asc",
		limit_page_length=0,
	)
	for row in rows:
		flags = []
		if row.late_entry:
			flags.append(_("Late"))
		if row.early_exit:
			flags.append(_("Early exit"))
		if row.break_overrun:
			flags.append(_("Long break"))
		if row.auto_checked_out:
			flags.append(_("Auto check-out"))
		if row.work_from_home:
			flags.append(_("WFH"))
		row.flags = ", ".join(flags)
	return get_columns(), rows, None, None, summary(rows)


def summary(rows):
	days = len(rows)
	return [
		{"label": _("Days"), "value": days, "datatype": "Int"},
		{
			"label": _("Late"),
			"value": sum(1 for r in rows if r.late_entry),
			"indicator": "Orange",
			"datatype": "Int",
		},
		{
			"label": _("Early exits"),
			"value": sum(1 for r in rows if r.early_exit),
			"indicator": "Orange",
			"datatype": "Int",
		},
		{
			"label": _("Long breaks"),
			"value": sum(1 for r in rows if r.break_overrun),
			"indicator": "Red",
			"datatype": "Int",
		},
		{
			"label": _("Avg. productivity"),
			"value": round(sum(r.productivity_pct or 0 for r in rows) / days, 1) if days else 0,
			"datatype": "Percent",
			"indicator": "Green",
		},
	]


def get_columns():
	def col(fieldname, label, fieldtype="Data", width=110, **kw):
		return {"fieldname": fieldname, "label": _(label), "fieldtype": fieldtype, "width": width, **kw}

	return [
		col("date", "Date", "Date", 100),
		col("employee", "Employee", "Link", 130, options="Employee"),
		col("employee_name", "Name", "Data", 150),
		col("department", "Department", "Link", 130, options="Department"),
		col("shift_type", "Shift", "Link", 100, options="Shift Type"),
		col("check_in", "Check-in", "Datetime", 150),
		col("check_out", "Check-out", "Datetime", 150),
		col("flags", "Flags", "Data", 160),
		col("time_at_work", "At work", "Duration", 100),
		col("break_time", "Breaks", "Duration", 90),
		col("active_time", "Active", "Duration", 90),
		col("idle_time", "Idle", "Duration", 90),
		col("offline_time", "Offline", "Duration", 90),
		col("productivity_pct", "Productivity", "Percent", 100),
		col("check_in_ip", "Check-in IP", "Data", 120),
		col("name", "Work Day", "Link", 160, options="mDesk Work Day"),
	]
