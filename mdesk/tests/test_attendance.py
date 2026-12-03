"""Check-in, breaks, check-out: device gates, IP rules, shift rules, HR Employee Checkin."""

import frappe
from frappe.tests import IntegrationTestCase

from mdesk.exceptions import AgentError
from mdesk.services import network, workday
from mdesk.services.settings import effective
from mdesk.tests.utils import (
	DAY,
	HOME_IP,
	OFFICE_IP,
	SHIFT,
	at,
	make_device,
	make_employee,
	make_network,
	reset_caches,
	set_settings,
)


class TestAttendance(IntegrationTestCase):
	def setUp(self):
		reset_caches()
		set_settings(
			network_mode="Office Networks",
			require_shift=1,
			block_if_monitoring_unavailable=1,
			default_shift=None,
		)
		make_network()
		self.employee = make_employee("Asha")
		self.device = make_device(self.employee)

	def tearDown(self):
		frappe.db.rollback()
		reset_caches()

	def code(self, fn, *args, **kwargs):
		with self.assertRaises(AgentError) as ctx:
			fn(*args, **kwargs)
		return ctx.exception.code

	# ----------------------------------------------------------------- device gates

	def test_device_must_be_approved_and_policy_accepted(self):
		pending = make_device(self.employee, approved=False)
		self.assertEqual(self.code(workday.check_in, pending, OFFICE_IP, at(9, 0)), "device_not_approved")
		no_policy = make_device(self.employee, policy=False)
		self.assertEqual(self.code(workday.check_in, no_policy, OFFICE_IP, at(9, 0)), "policy_not_accepted")

	def test_monitoring_problem_blocks_check_in_only_when_setting_on(self):
		broken = make_device(self.employee, monitoring_ok=False)
		self.assertEqual(self.code(workday.check_in, broken, OFFICE_IP, at(9, 0)), "monitoring_unavailable")
		set_settings(block_if_monitoring_unavailable=0)
		self.assertTrue(workday.check_in(broken, OFFICE_IP, at(9, 0)).work_day)

	def test_disabled_employee_cannot_check_in(self):
		frappe.db.set_value("Employee", self.employee, "mdesk_enabled", 0)
		self.assertEqual(self.code(workday.check_in, self.device, OFFICE_IP, at(9, 0)), "monitoring_disabled")

	# ----------------------------------------------------------------- network

	def test_ip_must_be_on_an_office_network(self):
		self.assertEqual(self.code(workday.check_in, self.device, HOME_IP, at(9, 0)), "outside_network")
		self.assertTrue(
			frappe.db.exists(
				"mDesk Agent Event", {"employee": self.employee, "event_type": "Check-in Blocked"}
			)
		)
		self.assertTrue(workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day)

	def test_employee_network_overrides(self):
		frappe.db.set_value("Employee", self.employee, "mdesk_network_mode", "Anywhere")
		self.assertTrue(network.check(effective(self.employee), HOME_IP, DAY).ok)

		other = frappe.get_doc(
			{"doctype": "mDesk Office Network", "network_name": "_Test Home", "ip_ranges": HOME_IP}
		).insert()
		employee = frappe.get_doc("Employee", self.employee)
		employee.mdesk_network_mode = "Selected Networks"
		employee.set("mdesk_networks", [{"network": other.name}])
		employee.save(ignore_permissions=True)
		eff = effective(self.employee)
		self.assertTrue(network.check(eff, HOME_IP, DAY).ok)
		self.assertFalse(network.check(eff, OFFICE_IP, DAY).ok)

	def test_work_from_home_request_allows_any_network(self):
		request = frappe.get_doc(
			{
				"doctype": "Attendance Request",
				"employee": self.employee,
				"company": frappe.db.get_value("Employee", self.employee, "company"),
				"from_date": DAY,
				"to_date": DAY,
				"reason": "Work From Home",
			}
		)
		request.docstatus = 1
		request.db_insert()
		result = workday.check_in(self.device, HOME_IP, at(9, 0))
		self.assertTrue(frappe.db.get_value("mDesk Work Day", result.work_day, "work_from_home"))
		set_settings(wfh_allows_anywhere=0)
		self.assertFalse(network.check(effective(self.employee), HOME_IP, DAY).ok)

	def test_parse_ranges_rejects_garbage(self):
		self.assertEqual(len(network.parse_ranges("10.0.0.0/8\n# comment\n\n::1")), 2)
		with self.assertRaises(frappe.ValidationError):
			network.parse_ranges("10.0.0.300")

	# ----------------------------------------------------------------- shift

	def test_shift_window_and_late_entry(self):
		self.assertEqual(self.code(workday.check_in, self.device, OFFICE_IP, at(7, 30)), "check_in_not_open")
		on_time = workday.check_in(self.device, OFFICE_IP, at(9, 5))
		self.assertEqual(frappe.db.get_value("mDesk Work Day", on_time.work_day, "late_entry"), 0)

		other = make_device(make_employee("Bina"))
		late = workday.check_in(other, OFFICE_IP, at(9, 25))
		self.assertEqual(frappe.db.get_value("mDesk Work Day", late.work_day, "late_entry"), 1)

	def test_no_shift(self):
		employee = make_employee("Chitra", default_shift=None)
		device = make_device(employee)
		self.assertEqual(self.code(workday.check_in, device, OFFICE_IP, at(9, 0)), "no_shift")
		set_settings(require_shift=0)
		self.assertTrue(workday.check_in(device, OFFICE_IP, at(9, 0)).work_day)

	def test_default_shift_from_settings(self):
		employee = make_employee("Divya", default_shift=None)
		device = make_device(employee)
		set_settings(require_shift=1, default_shift=SHIFT)
		self.assertEqual(self.code(workday.check_in, device, OFFICE_IP, at(7, 30)), "check_in_not_open")
		wd = workday.check_in(device, OFFICE_IP, at(9, 20)).work_day
		doc = frappe.get_doc("mDesk Work Day", wd)
		self.assertEqual((doc.shift_type, doc.late_entry), (SHIFT, 1))
		set_settings(default_shift=None)

	def test_employee_shift_beats_the_settings_default(self):
		frappe.get_doc(
			{
				"doctype": "Shift Type",
				"name": "_Test mDesk Late Shift",
				"start_time": "12:00:00",
				"end_time": "20:00:00",
			}
		).insert(ignore_permissions=True)
		set_settings(default_shift="_Test mDesk Late Shift")
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 5)).work_day
		self.assertEqual(frappe.db.get_value("mDesk Work Day", wd, "shift_type"), SHIFT)
		set_settings(default_shift=None)

	# ----------------------------------------------------------------- full day

	def test_full_day_with_breaks(self):
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		self.assertEqual(self.code(workday.check_in, self.device, OFFICE_IP, at(9, 1)), "already_checked_in")

		self.assertEqual(
			self.code(workday.start_break, self.device, OFFICE_IP, "Coffee", at(11, 0)), "break_not_allowed"
		)
		self.assertEqual(
			self.code(workday.start_break, self.device, OFFICE_IP, "Lunch", at(12, 0)), "break_window"
		)
		self.assertEqual(self.code(workday.end_break, self.device, OFFICE_IP, at(12, 0)), "not_on_break")

		workday.start_break(self.device, OFFICE_IP, "Lunch", at(13, 0))
		self.assertEqual(self.code(workday.start_break, self.device, OFFICE_IP, "Tea", at(13, 5)), "on_break")
		workday.end_break(self.device, OFFICE_IP, at(13, 50))  # 50 min > 45 allowed
		self.assertEqual(
			self.code(workday.start_break, self.device, OFFICE_IP, "Lunch", at(14, 0)), "break_limit"
		)

		workday.start_break(self.device, OFFICE_IP, "Tea", at(16, 0))
		workday.end_break(self.device, OFFICE_IP, at(16, 10))
		workday.check_out(self.device, OFFICE_IP, at(17, 30))  # before 18:00 - 10 min grace

		doc = frappe.get_doc("mDesk Work Day", wd)
		self.assertEqual(doc.status, "Checked Out")
		self.assertEqual(doc.break_overrun, 1)
		self.assertEqual(doc.early_exit, 1)
		self.assertEqual([b.overrun for b in doc.breaks], [1, 0])
		# 09:00 → 17:30 is 8h30m; breaks 50m + 10m → 7h30m at work
		self.assertEqual(int(doc.time_at_work), 7 * 3600 + 30 * 60)
		self.assertEqual(int(doc.break_time), 60 * 60)

		checkins = frappe.get_all(
			"Employee Checkin",
			filters={"employee": self.employee},
			fields=["log_type", "mdesk_action"],
			order_by="time asc",
		)
		self.assertEqual(
			[(c.log_type, c.mdesk_action) for c in checkins],
			[
				("IN", "Check In"),
				("OUT", "Break Start"),
				("IN", "Break End"),
				("OUT", "Break Start"),
				("IN", "Break End"),
				("OUT", "Check Out"),
			],
		)
		self.assertEqual(
			self.code(workday.check_in, self.device, OFFICE_IP, at(17, 40)), "already_checked_out"
		)

	def test_multiple_breaks_share_a_daily_total(self):
		frappe.db.set_value("mDesk Break Type", "Tea", {"allow_multiple": 1, "max_minutes": 30})
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		for start, end in ((at(10, 0), at(10, 10)), (at(11, 0), at(11, 5)), (at(15, 0), at(15, 5))):
			workday.start_break(self.device, OFFICE_IP, "Tea", start)
			workday.end_break(self.device, OFFICE_IP, end)
		# 20 of 30 minutes used: the next break may last 10 minutes
		out = workday.start_break(self.device, OFFICE_IP, "Tea", at(16, 0))
		self.assertIn("10 minutes", out.message)
		workday.end_break(self.device, OFFICE_IP, at(16, 15))  # 5 minutes over what was left
		doc = frappe.get_doc("mDesk Work Day", wd)
		self.assertEqual([b.allowed_minutes for b in doc.breaks], [30, 20, 15, 10])
		self.assertEqual(doc.breaks[-1].overrun, 1)
		self.assertEqual(doc.break_overrun, 1)
		self.assertEqual(
			self.code(workday.start_break, self.device, OFFICE_IP, "Tea", at(16, 30)), "break_limit"
		)

		from mdesk.services import shift as shift_service

		rule = next(r for r in shift_service.break_rules(workday._shift_of(doc)) if r.break_type == "Tea")
		usage = shift_service.break_usage(rule, doc.breaks, at(16, 30))
		self.assertEqual((usage.remaining_today, usage.remaining_minutes), (0, 0))

	def test_check_out_during_break_closes_the_break(self):
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		workday.start_break(self.device, OFFICE_IP, "Tea", at(17, 50))
		workday.check_out(self.device, OFFICE_IP, at(18, 0))
		doc = frappe.get_doc("mDesk Work Day", wd)
		self.assertEqual(doc.status, "Checked Out")
		self.assertTrue(doc.breaks[0].end)
		self.assertEqual(doc.early_exit, 0)

	def test_status_cannot_be_edited_directly(self):
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		doc = frappe.get_doc("mDesk Work Day", wd)
		doc.status = "Checked Out"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_state_payload(self):
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		workday.start_break(self.device, OFFICE_IP, "Tea", at(11, 0))
		state = workday.state(self.employee, at(11, 5))
		self.assertEqual(state["status"], "On Break")
		self.assertEqual(state["current_break"]["break_type"], "Tea")
		self.assertEqual(state["worked_seconds"], 2 * 3600)
		self.assertEqual(state["break_seconds"], 5 * 60)

	def test_tracking_window_modes(self):
		eff = effective(self.employee, self.device)
		self.assertFalse(workday.is_tracking_time(self.employee, eff, at(9, 30)))
		frappe.db.set_value("Employee", self.employee, "mdesk_tracking_mode", "Shift Hours")
		eff = effective(self.employee, self.device)
		self.assertTrue(workday.is_tracking_time(self.employee, eff, at(9, 30)))
		self.assertFalse(workday.is_tracking_time(self.employee, eff, at(20, 0)))
		frappe.db.set_value("Employee", self.employee, "mdesk_tracking_mode", "Always")
		self.assertTrue(
			workday.is_tracking_time(self.employee, effective(self.employee, self.device), at(22, 0))
		)

		# Personal devices are always limited to check-in → check-out.
		personal = make_device(self.employee, ownership="Personal")
		eff = effective(self.employee, personal)
		self.assertEqual(eff.tracking_mode, "Check-in to Check-out")
		self.assertFalse(workday.is_tracking_time(self.employee, eff, at(22, 0)))
		workday.check_in(personal, OFFICE_IP, at(9, 0))
		self.assertTrue(workday.is_tracking_time(self.employee, eff, at(9, 30)))
		workday.start_break(personal, OFFICE_IP, "Tea", at(10, 0))
		self.assertFalse(workday.is_tracking_time(self.employee, eff, at(10, 5)))
		frappe.db.set_value("Employee", self.employee, "mdesk_pause_on_breaks", "No")
		self.assertTrue(
			workday.is_tracking_time(self.employee, effective(self.employee, personal), at(10, 5))
		)

	def test_effective_settings_overrides(self):
		set_settings(
			screenshot_interval_minutes=10, employee_can_see_timeline=1, employee_can_see_screenshots=1
		)
		eff = effective(self.employee)
		self.assertEqual(eff.screenshot_interval_seconds, 600)
		self.assertTrue(eff.see_screenshots)
		frappe.db.set_value(
			"Employee",
			self.employee,
			{
				"mdesk_screenshots": "Custom Interval",
				"mdesk_screenshot_interval": 3,
				"mdesk_see_screenshots": "No",
			},
		)
		eff = effective(self.employee)
		self.assertEqual(eff.screenshot_interval_seconds, 180)
		self.assertFalse(eff.see_screenshots)
		self.assertTrue(eff.see_timeline)
		frappe.db.set_value("Employee", self.employee, "mdesk_screenshots", "Off")
		self.assertEqual(effective(self.employee).screenshot_interval_seconds, 0)
		set_settings(employee_can_see_timeline=0)
		self.assertFalse(effective(self.employee).see_timeline)
		frappe.db.set_value("Employee", self.employee, "mdesk_see_timeline", "Yes")
		self.assertTrue(effective(self.employee).see_timeline)
