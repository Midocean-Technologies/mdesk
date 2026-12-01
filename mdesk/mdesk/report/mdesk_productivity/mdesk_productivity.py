# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, get_first_day, getdate, today


def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	from_date = getdate(filters.from_date or get_first_day(today()))
	to_date = getdate(filters.to_date or today())
	conditions = {"date": ("between", [from_date, to_date]), "check_in": ("is", "set")}
	for key in ("employee", "department"):
		if filters.get(key):
			conditions[key] = filters.get(key)

	days = frappe.get_list(
		"mDesk Work Day",
		filters=conditions,
		fields=[
			"employee",
			"employee_name",
			"department",
			"time_at_work",
			"active_time",
			"idle_time",
			"offline_time",
			"productive_time",
			"unproductive_time",
			"neutral_time",
			"late_entry",
		],
		limit_page_length=0,
	)
	by_employee = {}
	for d in days:
		row = by_employee.setdefault(
			d.employee,
			frappe._dict(
				employee=d.employee,
				employee_name=d.employee_name,
				department=d.department,
				days=0,
				late=0,
				time_at_work=0,
				active_time=0,
				idle_time=0,
				offline_time=0,
				productive_time=0,
				unproductive_time=0,
				neutral_time=0,
			),
		)
		row.days += 1
		row.late += d.late_entry or 0
		for f in (
			"time_at_work",
			"active_time",
			"idle_time",
			"offline_time",
			"productive_time",
			"unproductive_time",
			"neutral_time",
		):
			row[f] += flt(d.get(f))
	rows = sorted(by_employee.values(), key=lambda r: -r.productive_time)
	for r in rows:
		r.productivity_pct = round(r.productive_time * 100 / r.active_time, 1) if r.active_time else 0
		r.activity_pct = round(r.active_time * 100 / r.time_at_work, 1) if r.time_at_work else 0
		r.avg_day = r.time_at_work / r.days if r.days else 0
	return get_columns(), rows, None, chart(rows)


def chart(rows):
	top = rows[:15]
	hours = lambda s: round(flt(s) / 3600, 1)  # noqa: E731
	return {
		"type": "bar",
		"barOptions": {"stacked": 1},
		"colors": ["#16a34a", "#dc2626", "#94a3b8"],
		"data": {
			"labels": [r.employee_name for r in top],
			"datasets": [
				{"name": _("Productive (h)"), "values": [hours(r.productive_time) for r in top]},
				{"name": _("Unproductive (h)"), "values": [hours(r.unproductive_time) for r in top]},
				{"name": _("Neutral (h)"), "values": [hours(r.neutral_time) for r in top]},
			],
		},
	}


def get_columns():
	def col(fieldname, label, fieldtype="Duration", width=110, **kw):
		return {"fieldname": fieldname, "label": _(label), "fieldtype": fieldtype, "width": width, **kw}

	return [
		col("employee", "Employee", "Link", 130, options="Employee"),
		col("employee_name", "Name", "Data", 160),
		col("department", "Department", "Link", 130, options="Department"),
		col("days", "Days", "Int", 70),
		col("late", "Late days", "Int", 80),
		col("avg_day", "Avg. day"),
		col("time_at_work", "At work"),
		col("active_time", "Active"),
		col("idle_time", "Idle"),
		col("offline_time", "Offline"),
		col("productive_time", "Productive"),
		col("unproductive_time", "Unproductive"),
		col("neutral_time", "Neutral"),
		col("activity_pct", "Activity", "Percent", 90),
		col("productivity_pct", "Productivity", "Percent", 100),
	]
