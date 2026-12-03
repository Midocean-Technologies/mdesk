"""Shift timing (from Frappe HR Shift Assignment / default shift) and break rules."""

from datetime import timedelta

import frappe
from frappe.utils import cint, get_time


def _hrms_shift(employee: str, at, direction: str | None = None):
	"""Shift Assignment → the Employee's Default Shift → mDesk Settings' Default shift."""
	from hrms.hr.doctype.shift_assignment.shift_assignment import get_employee_shift, get_shift_details

	details = get_employee_shift(employee, at, consider_default_shift=True, next_shift_direction=direction)
	if not details:
		fallback = frappe.get_cached_doc("mDesk Settings").get("default_shift")
		if fallback and frappe.db.exists("Shift Type", fallback):
			details = get_shift_details(fallback, at)
	return details


def _describe(details) -> frappe._dict | None:
	if not details:
		return None
	st = frappe.get_cached_doc("Shift Type", details.shift_type.name)
	return frappe._dict(
		name=st.name,
		start=details.start_datetime,
		end=details.end_datetime,
		actual_start=details.actual_start,
		actual_end=details.actual_end or details.end_datetime,
		late_grace=cint(st.late_entry_grace_period) if cint(st.enable_late_entry_marking) else None,
		early_grace=cint(st.early_exit_grace_period) if cint(st.enable_early_exit_marking) else None,
		breaks=[row.as_dict() for row in (st.get("mdesk_breaks") or [])],
	)


def _in_window(s, at) -> bool:
	return bool(s and s.actual_start and s.actual_end and s.actual_start <= at <= s.actual_end)


def current_shift(employee: str, at) -> frappe._dict | None:
	"""The shift whose check-in window (actual start → actual end) contains `at`.

	Frappe HR returns the employee's default shift for any time of the day, so the window is
	checked here.
	"""
	s = _describe(_hrms_shift(employee, at))
	return s if _in_window(s, at) else None


def shift_by_name(shift_type: str, start, end) -> frappe._dict | None:
	"""Rebuild shift info for a stored work day (used for breaks and early-exit checks)."""
	if not shift_type:
		return None
	st = frappe.get_cached_doc("Shift Type", shift_type)
	return frappe._dict(
		name=st.name,
		start=start,
		end=end,
		actual_start=start - timedelta(minutes=cint(st.begin_check_in_before_shift_start_time)),
		actual_end=end + timedelta(minutes=cint(st.allow_check_out_after_shift_end_time)),
		late_grace=cint(st.late_entry_grace_period) if cint(st.enable_late_entry_marking) else None,
		early_grace=cint(st.early_exit_grace_period) if cint(st.enable_early_exit_marking) else None,
		breaks=[row.as_dict() for row in (st.get("mdesk_breaks") or [])],
	)


def explain_no_shift(employee: str, at) -> tuple[str, str]:
	"""Why can't the employee check in now? Returns (error_code, message)."""
	today = _describe(_hrms_shift(employee, at))
	if today and today.actual_start and at < today.actual_start and today.actual_start.date() == at.date():
		return "check_in_not_open", frappe._("Check-in opens at {0}.").format(
			today.actual_start.strftime("%H:%M")
		)
	if today and today.actual_end and at > today.actual_end and today.actual_end.date() == at.date():
		return "check_in_closed", frappe._("Check-in for today's shift closed at {0}.").format(
			today.actual_end.strftime("%H:%M")
		)
	nxt = _describe(_hrms_shift(employee, at, "forward"))
	if nxt and nxt.actual_start and nxt.actual_start.date() == at.date() and nxt.actual_start > at:
		return "check_in_not_open", frappe._("Check-in opens at {0}.").format(
			nxt.actual_start.strftime("%H:%M")
		)
	prev = _describe(_hrms_shift(employee, at, "reverse"))
	if prev and prev.actual_end and prev.actual_end.date() == at.date() and prev.actual_end < at:
		return "check_in_closed", frappe._("Check-in for today's shift closed at {0}.").format(
			prev.actual_end.strftime("%H:%M")
		)
	return "no_shift", frappe._("You have no shift today. Ask your manager to assign one.")


def _hhmm(value) -> str | None:
	return get_time(value).strftime("%H:%M") if value not in (None, "") else None


def break_rules(shift: frappe._dict | None) -> list[frappe._dict]:
	"""Breaks allowed in `shift`: the shift's own list, else every enabled break type."""
	types = {
		t.name: t
		for t in frappe.get_all(
			"mDesk Break Type",
			filters={"enabled": 1},
			fields=[
				"name",
				"max_minutes",
				"times_per_day",
				"allow_multiple",
				"window_start",
				"window_end",
				"paid",
			],
		)
	}
	rows = (shift or {}).get("breaks") or []
	rules = []
	if rows:
		for row in rows:
			t = types.get(row.get("break_type"))
			if not t:
				continue
			rules.append(
				frappe._dict(
					break_type=t.name,
					max_minutes=cint(row.get("max_minutes")) or cint(t.max_minutes),
					times_per_day=max(1, cint(t.times_per_day)),
					allow_multiple=cint(t.allow_multiple),
					window_start=_hhmm(row.get("window_start") or t.window_start),
					window_end=_hhmm(row.get("window_end") or t.window_end),
					paid=cint(t.paid),
				)
			)
	else:
		for t in types.values():
			rules.append(
				frappe._dict(
					break_type=t.name,
					max_minutes=cint(t.max_minutes),
					times_per_day=max(1, cint(t.times_per_day)),
					allow_multiple=cint(t.allow_multiple),
					window_start=_hhmm(t.window_start),
					window_end=_hhmm(t.window_end),
					paid=cint(t.paid),
				)
			)
	return sorted(rules, key=lambda r: r.break_type)


def in_window(rule, at) -> bool:
	t = at.strftime("%H:%M")
	if rule.window_start and t < rule.window_start:
		return False
	if rule.window_end and t > rule.window_end:
		return False
	return True


def break_usage(rule, breaks, at) -> frappe._dict:
	"""What is left of `rule` today given the work day's `breaks` rows (open break counted to `at`).

	Normal break types: `times_per_day` breaks of up to `max_minutes` each.
	Multi-use break types (`allow_multiple`): any number of breaks, `max_minutes` in total.
	"""
	from frappe.utils import get_datetime

	rows = [b for b in breaks if b.break_type == rule.break_type]
	if rule.allow_multiple:
		used = 0.0
		for b in rows:
			end = get_datetime(b.end) if b.end else at
			used += max(0.0, (end - get_datetime(b.start)).total_seconds())
		left = max(0, int(rule.max_minutes * 60 - used))
		return frappe._dict(
			remaining_today=1 if left >= 60 else 0,
			remaining_minutes=left // 60,
			allowed_minutes=-(-left // 60),
		)
	remaining = max(0, rule.times_per_day - len(rows))
	return frappe._dict(
		remaining_today=remaining,
		remaining_minutes=rule.max_minutes if remaining else 0,
		allowed_minutes=rule.max_minutes,
	)
