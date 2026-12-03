"""Check-in, breaks, check-out and daily totals (mDesk Work Day + Frappe HR Employee Checkin)."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate

from mdesk.exceptions import AgentError
from mdesk.services import network, shift
from mdesk.services.events import log_event
from mdesk.services.settings import effective, get_settings
from mdesk.utils import (
	ACTIVE_STATUSES,
	CHECKED_OUT,
	NOT_CHECKED_IN,
	ON_BREAK,
	WORKING,
	now,
	work_day_name,
)

DOCTYPE = "mDesk Work Day"


# --------------------------------------------------------------------------- lookups


def active_work_day(employee: str) -> str | None:
	return frappe.db.get_value(
		DOCTYPE,
		{"employee": employee, "status": ("in", ACTIVE_STATUSES)},
		"name",
		order_by="date desc",
	)


def current_work_day(employee: str, at=None) -> str | None:
	"""The day the agent should show: the open one, else today's (shift date) record."""
	at = at or now()
	name = active_work_day(employee)
	if name:
		return name
	s = shift.current_shift(employee, at)
	day = s.start.date() if s else at.date()
	name = work_day_name(employee, day)
	return name if frappe.db.exists(DOCTYPE, name) else None


def get_or_create(employee: str, on_date, shift_info=None, for_update: bool = False):
	name = work_day_name(employee, on_date)
	if frappe.db.exists(DOCTYPE, name):
		return frappe.get_doc(DOCTYPE, name, for_update=for_update)
	doc = frappe.new_doc(DOCTYPE)
	doc.employee = employee
	doc.date = getdate(on_date)
	doc.status = NOT_CHECKED_IN
	if shift_info:
		doc.shift_type = shift_info.name
		doc.shift_start = shift_info.start
		doc.shift_end = shift_info.end
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		return frappe.get_doc(DOCTYPE, name, for_update=for_update)
	return doc


def _save(doc):
	doc.flags.mdesk_action = True
	try:
		doc.save(ignore_permissions=True)
	finally:
		doc.flags.mdesk_action = False


def _employee_checkin(employee, log_type, at, device, work_day, action):
	"""Write the Frappe HR Employee Checkin so HR auto-attendance keeps working."""
	try:
		frappe.get_doc(
			{
				"doctype": "Employee Checkin",
				"employee": employee,
				"log_type": log_type,
				"time": at,
				"device_id": device or "mDesk",
				"mdesk_work_day": work_day,
				"mdesk_action": action,
			}
		).insert(ignore_permissions=True)
	except frappe.ValidationError:
		frappe.log_error(title=f"mDesk: Employee Checkin not created for {employee}")


# --------------------------------------------------------------------------- actions


def _guard_device(device, eff):
	settings = get_settings()
	if eff.employee_status != "Active":
		raise AgentError("employee_inactive", _("Your employee record is not active."))
	if not eff.enabled:
		raise AgentError("monitoring_disabled", _("mDesk is not enabled for you. Contact your admin."))
	if device.status != "Approved":
		raise AgentError("device_not_approved", _("This computer is waiting for approval from your admin."))
	if not device.policy_accepted_on:
		raise AgentError("policy_not_accepted", _("Please accept the monitoring policy first."))
	if cint(settings.block_if_monitoring_unavailable) and not cint(device.monitoring_ok):
		raise AgentError(
			"monitoring_unavailable",
			_("Monitoring can't run on this computer: {0}").format(
				device.monitoring_issues or _("unknown issue")
			),
		)


def check_in(device, ip: str, at=None) -> frappe._dict:
	at = at or now()
	employee = device.employee
	eff = effective(employee, device)
	_guard_device(device, eff)

	if active_work_day(employee):
		raise AgentError("already_checked_in", _("You are already checked in."))

	s = shift.current_shift(employee, at)
	if not s and cint(get_settings().require_shift):
		code, message = shift.explain_no_shift(employee, at)
		raise AgentError(code, message)
	day = s.start.date() if s else at.date()

	existing = work_day_name(employee, day)
	if frappe.db.get_value(DOCTYPE, existing, "status") == CHECKED_OUT:
		raise AgentError(
			"already_checked_out",
			_("You already checked out today. Ask your manager if you need to reopen the day."),
		)

	net = network.check(eff, ip, day)
	if not net.ok:
		log_event(
			"Check-in Blocked",
			employee=employee,
			device=device.name,
			ip=ip,
			at=at,
			details={"reason": "outside_network"},
		)
		raise AgentError(
			"outside_network",
			_("You are not on an allowed network (your IP: {0}). Connect to the office network.").format(ip),
		)

	wd = get_or_create(employee, day, s, for_update=True)
	if wd.status in ACTIVE_STATUSES:
		raise AgentError("already_checked_in", _("You are already checked in."))
	wd.status = WORKING
	wd.check_in = at
	wd.check_in_ip = ip
	wd.check_in_device = device.name
	wd.work_from_home = 1 if net.work_from_home else 0
	if s:
		wd.shift_type, wd.shift_start, wd.shift_end = s.name, s.start, s.end
		wd.late_entry = int(s.late_grace is not None and at > s.start + timedelta(minutes=s.late_grace))
	_save(wd)
	_employee_checkin(employee, "IN", at, device.name, wd.name, "Check In")
	recompute(wd.name, at)
	message = _("Checked in at {0}.").format(at.strftime("%H:%M"))
	if wd.late_entry:
		message += " " + _("Marked late.")
	return frappe._dict(work_day=wd.name, message=message)


def _open_day(employee: str):
	name = active_work_day(employee)
	if not name:
		raise AgentError("not_checked_in", _("You are not checked in."))
	return frappe.get_doc(DOCTYPE, name, for_update=True)


def _shift_of(wd):
	if not wd.shift_type:
		return None
	return shift.shift_by_name(wd.shift_type, get_datetime(wd.shift_start), get_datetime(wd.shift_end))


def start_break(device, ip: str, break_type: str, at=None) -> frappe._dict:
	at = at or now()
	wd = _open_day(device.employee)
	if wd.status == ON_BREAK:
		raise AgentError("on_break", _("You are already on a break."))

	rule = next((r for r in shift.break_rules(_shift_of(wd)) if r.break_type == break_type), None)
	if not rule:
		raise AgentError("break_not_allowed", _("{0} is not allowed in your shift.").format(break_type))
	if not shift.in_window(rule, at):
		raise AgentError(
			"break_window",
			_("{0} is allowed between {1} and {2}.").format(
				break_type, rule.window_start or "00:00", rule.window_end or "23:59"
			),
		)
	usage = shift.break_usage(rule, wd.breaks, at)
	if not usage.remaining_today:
		if rule.allow_multiple:
			raise AgentError(
				"break_limit",
				_("You have used all {0} minutes of {1} today.").format(rule.max_minutes, break_type),
			)
		raise AgentError("break_limit", _("You have already taken your {0} today.").format(break_type))

	wd.append("breaks", {"break_type": break_type, "start": at, "allowed_minutes": usage.allowed_minutes})
	wd.status = ON_BREAK
	_save(wd)
	_employee_checkin(device.employee, "OUT", at, device.name, wd.name, "Break Start")
	recompute(wd.name, at)
	return frappe._dict(
		work_day=wd.name,
		message=_("{0} started. You have {1} minutes.").format(break_type, usage.allowed_minutes),
	)


def _close_break(wd, at) -> bool:
	row = next((b for b in reversed(wd.breaks) if not b.end), None)
	if not row:
		return False
	row.end = at
	row.duration = max(0, (at - get_datetime(row.start)).total_seconds())
	row.overrun = int(bool(row.allowed_minutes) and row.duration > cint(row.allowed_minutes) * 60 + 59)
	if row.overrun:
		wd.break_overrun = 1
	return bool(row.overrun)


def end_break(device, ip: str, at=None) -> frappe._dict:
	at = at or now()
	wd = _open_day(device.employee)
	if wd.status != ON_BREAK:
		raise AgentError("not_on_break", _("You are not on a break."))
	overrun = _close_break(wd, at)
	wd.status = WORKING
	_save(wd)
	_employee_checkin(device.employee, "IN", at, device.name, wd.name, "Break End")
	recompute(wd.name, at)
	message = _("Welcome back.")
	if overrun:
		message += " " + _("Your break went over the limit.")
	return frappe._dict(work_day=wd.name, message=message)


def check_out(device, ip: str | None, at=None, auto_reason: str | None = None) -> frappe._dict:
	at = at or now()
	employee = device.employee if device else None
	wd = _open_day(employee)
	return _do_check_out(wd, device.name if device else None, ip, at, auto_reason)


def _do_check_out(wd, device_name, ip, at, auto_reason=None) -> frappe._dict:
	at = max(at, get_datetime(wd.check_in))
	if wd.status == ON_BREAK:
		_close_break(wd, at)
	wd.status = CHECKED_OUT
	wd.check_out = at
	wd.check_out_ip = ip
	wd.check_out_device = device_name
	s = _shift_of(wd)
	wd.early_exit = int(
		bool(s and s.early_grace is not None and at < s.end - timedelta(minutes=s.early_grace))
	)
	if auto_reason:
		wd.auto_checked_out = 1
	_save(wd)
	_employee_checkin(
		wd.employee, "OUT", at, device_name, wd.name, "Auto Check Out" if auto_reason else "Check Out"
	)
	recompute(wd.name, at)
	if auto_reason:
		log_event(
			"Auto Check-out",
			employee=wd.employee,
			device=device_name,
			work_day=wd.name,
			at=at,
			details={"reason": auto_reason},
		)
	message = _("Checked out at {0}.").format(at.strftime("%H:%M"))
	if wd.early_exit:
		message += " " + _("Marked as early exit.")
	return frappe._dict(work_day=wd.name, message=message)


# --------------------------------------------------------------------------- totals


def _work_window(wd, at):
	if not wd.check_in:
		return None, None
	end = get_datetime(wd.check_out) if wd.check_out else at
	return get_datetime(wd.check_in), max(end, get_datetime(wd.check_in))


def break_seconds(wd, at) -> float:
	total = 0.0
	for b in wd.breaks:
		start = get_datetime(b.start)
		end = get_datetime(b.end) if b.end else at
		total += max(0.0, (end - start).total_seconds())
	return total


def totals(name: str, at=None, wd=None) -> dict:
	"""Totals for a work day from its activity logs and screenshots (read-only)."""
	at = at or now()
	wd = wd or frappe.get_doc(DOCTYPE, name)
	start, end = _work_window(wd, at)
	at_work = breaks = 0.0
	if start:
		breaks = break_seconds(wd, at)
		at_work = max(0.0, (end - start).total_seconds() - breaks)

	log = frappe.qb.DocType("mDesk Activity Log")
	from frappe.query_builder.functions import Count, Max, Sum

	rows = (
		frappe.qb.from_(log)
		.select(log.category, log.outside_work, Sum(log.active_seconds), Sum(log.idle_seconds), Max(log.end))
		.where(log.work_day == name)
		.groupby(log.category, log.outside_work)
	).run()
	active = idle = outside = productive = unproductive = neutral = 0.0
	last = None
	for category, outside_work, act, idl, last_end in rows:
		act, idl = flt(act), flt(idl)
		if cint(outside_work):
			outside += act + idl
		else:
			active += act
			idle += idl
			if category == "Productive":
				productive += act
			elif category == "Unproductive":
				unproductive += act
			else:
				neutral += act
		if last_end and (not last or last_end > last):
			last = last_end

	shots = frappe.qb.DocType("mDesk Screenshot")
	screenshot_count = (frappe.qb.from_(shots).select(Count(shots.name)).where(shots.work_day == name)).run()[
		0
	][0]

	return {
		"time_at_work": at_work,
		"break_time": breaks,
		"active_time": active,
		"idle_time": idle,
		"offline_time": max(0.0, at_work - active - idle),
		"productive_time": productive,
		"unproductive_time": unproductive,
		"neutral_time": neutral,
		"outside_work_time": outside,
		"activity_pct": round(min(100.0, active * 100 / at_work), 1) if at_work else 0,
		"productivity_pct": round(productive * 100 / active, 1) if active else 0,
		"screenshot_count": screenshot_count,
		"last_activity": last,
	}


def recompute(name: str, at=None):
	"""Recalculate and store the totals on a work day."""
	values = totals(name, at)
	frappe.db.set_value(DOCTYPE, name, values, update_modified=False)
	return values


def live(wd, at=None):
	"""The work day as a dict with totals brought up to `at` (no database writes)."""
	data = wd.as_dict()
	if wd.status in ACTIVE_STATUSES:
		data.update(totals(wd.name, at, wd))
	return data


# --------------------------------------------------------------------------- agent state


def state(employee: str, at=None) -> dict:
	at = at or now()
	name = current_work_day(employee, at)
	if not name:
		return {
			"status": NOT_CHECKED_IN,
			"work_day": None,
			"check_in": None,
			"check_out": None,
			"current_break": None,
			"worked_seconds": 0,
			"break_seconds": 0,
		}
	from mdesk.utils import to_epoch

	wd = frappe.get_doc(DOCTYPE, name)
	start, end = _work_window(wd, at)
	breaks = break_seconds(wd, at)
	worked = max(0.0, (end - start).total_seconds() - breaks) if start else 0
	current = None
	if wd.status == ON_BREAK:
		row = next((b for b in reversed(wd.breaks) if not b.end), None)
		if row:
			current = {
				"break_type": row.break_type,
				"started_at": to_epoch(row.start),
				"max_minutes": cint(row.allowed_minutes),
			}
	return {
		"status": wd.status,
		"work_day": wd.name,
		"check_in": to_epoch(wd.check_in),
		"check_out": to_epoch(wd.check_out),
		"current_break": current,
		"worked_seconds": int(worked),
		"break_seconds": int(breaks),
	}


def is_tracking_time(employee: str, eff, at) -> bool:
	"""Should activity be recorded for `employee` at `at` under the tracking mode?"""
	from mdesk.utils import TRACK_ALWAYS, TRACK_SHIFT

	if not eff.enabled:
		return False
	name = active_work_day(employee)
	if name:
		status = frappe.db.get_value(DOCTYPE, name, "status")
		if status == WORKING or (status == ON_BREAK and not eff.pause_on_breaks):
			return True
	if eff.tracking_mode == TRACK_ALWAYS:
		return True
	if eff.tracking_mode == TRACK_SHIFT:
		s = shift.current_shift(employee, at)
		return bool(s and s.start <= at <= s.end)
	return False
