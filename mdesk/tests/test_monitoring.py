"""Activity ingest, productivity rules, totals, screenshots, devices, access and jobs."""

import frappe
from frappe.tests import IntegrationTestCase

from mdesk.exceptions import AgentError
from mdesk.services import activity, devices, jobs, screenshots, workday
from mdesk.services.access import can_view, visible_employees
from mdesk.tests.utils import (
	OFFICE_IP,
	at,
	device_row,
	make_department,
	make_device,
	make_employee,
	make_network,
	make_user,
	reset_caches,
	segment,
	set_settings,
	tiny_jpeg_b64,
)
from mdesk.utils import to_epoch


def rule(rule_type, pattern, category, applies_to="Everyone", department=None, employee=None):
	doc = frappe.get_doc(
		{
			"doctype": "mDesk App Rule",
			"rule_type": rule_type,
			"pattern": pattern,
			"category": category,
			"applies_to": applies_to,
			"department": department,
			"employee": employee,
		}
	)
	doc.flags.skip_reclassify = True
	return doc.insert(ignore_permissions=True)


class MonitoringBase(IntegrationTestCase):
	def setUp(self):
		reset_caches()
		set_settings(
			network_mode="Office Networks",
			require_shift=1,
			block_if_monitoring_unavailable=1,
			screenshot_interval_minutes=10,
			screenshot_retention_days=7,
			capture_titles=1,
			capture_domains=1,
			blur_screenshots=0,
			default_shift=None,
		)
		make_network()
		self.dept = make_department("_Test mDesk Sales")
		self.employee = make_employee("Dev", department=self.dept)
		self.device = make_device(self.employee)

	def tearDown(self):
		frappe.db.rollback()
		reset_caches()
		frappe.set_user("Administrator")


class TestActivity(MonitoringBase):
	def test_rule_precedence(self):
		rule("Website", "videos.test", "Unproductive")
		rule("Website", "videos.test", "Productive", "Department", department=self.dept)
		rule("Application", "_Test Browser", "Neutral")
		rule("Website", "network.test", "Neutral")
		rule("Website", "network.test", "Productive", "Employee", employee=self.employee)
		reset_caches()
		matcher = activity.RuleMatcher(self.employee, self.dept)
		self.assertEqual(matcher.category("_Test Browser", "videos.test"), "Productive")
		self.assertEqual(matcher.category("_Test Browser", "m.videos.test"), "Productive")
		self.assertEqual(matcher.category("_Test Browser", "network.test"), "Productive")
		self.assertEqual(matcher.category("_Test Browser", ""), "Neutral")
		other = activity.RuleMatcher(make_employee("Other"), None)
		self.assertEqual(other.category("_Test Browser", "videos.test"), "Unproductive")
		self.assertEqual(other.category("_Test Browser", "notvideos.test"), "Uncategorised")
		self.assertTrue(
			frappe.db.exists(
				"mDesk App Rule",
				{"pattern": "notvideos.test", "auto_created": 1, "category": "Uncategorised"},
			)
		)
		with self.assertRaises(frappe.ValidationError):
			rule("Website", "videos.test", "Neutral")  # same scope twice

	def test_normalize_domain(self):
		self.assertEqual(activity.normalize_domain("https://www.GitHub.com/acme/repo?x=1"), "github.com")
		self.assertEqual(activity.normalize_domain("localhost"), "")
		self.assertEqual(activity.normalize_domain("evil<script>"), "")

	def test_ingest_totals_and_dedupe(self):
		rule("Application", "_Test Editor", "Productive")
		rule("Website", "videos.test", "Unproductive")
		reset_caches()
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		segs = [
			segment(at(9, 1), app="_Test Editor"),
			segment(at(9, 2), app="_Test Editor", idle=30),
			segment(at(9, 3), app="_Test Browser", domain="videos.test"),
			segment(at(8, 30), app="_Test Editor"),  # before check-in: dropped in check-in mode
			{"id": "bad id!", "start": 0, "end": 1},
			segment(at(9, 4), seconds=600),  # longer than 120 s: rejected
		]
		out = activity.ingest(self.device, segs, at=at(9, 10))
		self.assertEqual(out["accepted"], 3)
		self.assertEqual(out["skipped"], 3)
		again = activity.ingest(self.device, segs[:3], at=at(9, 10))
		self.assertEqual((again["accepted"], again["duplicates"]), (0, 3))

		values = workday.recompute(wd, at(9, 10))
		self.assertEqual(values["active_time"], 150)
		self.assertEqual(values["idle_time"], 30)
		self.assertEqual(values["productive_time"], 90)
		self.assertEqual(values["unproductive_time"], 60)
		self.assertEqual(values["time_at_work"], 600)
		self.assertEqual(values["offline_time"], 600 - 180)
		self.assertEqual(values["productivity_pct"], 60.0)

	def test_segment_straddling_check_in_is_kept(self):
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		out = activity.ingest(self.device, [segment(at(8, 59, 59), seconds=60)], at=at(9, 5))
		self.assertEqual(out["accepted"], 1)

	def test_titles_and_domains_respect_settings(self):
		set_settings(capture_titles=0, capture_domains=0)
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		activity.ingest(
			self.device, [segment(at(9, 1), app="Google Chrome", domain="x.com", title="secret")], at=at(9, 5)
		)
		row = frappe.get_all(
			"mDesk Activity Log", filters={"employee": self.employee}, fields=["title", "domain"]
		)[0]
		self.assertEqual((row.title, row.domain), ("", ""))

	def test_always_mode_keeps_outside_work_separately(self):
		frappe.db.set_value("Employee", self.employee, "mdesk_tracking_mode", "Always")
		out = activity.ingest(self.device, [segment(at(20, 0))], at=at(20, 5))
		self.assertEqual(out["accepted"], 1)
		log = frappe.get_all(
			"mDesk Activity Log", filters={"employee": self.employee}, fields=["outside_work", "work_day"]
		)[0]
		self.assertEqual(log.outside_work, 1)
		self.assertEqual(workday.recompute(log.work_day, at(20, 5))["outside_work_time"], 60)

	def test_rule_change_reclassifies_recent_activity(self):
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		activity.ingest(
			self.device, [segment(at(9, 1), app="_Test Browser", domain="forum.test")], at=at(9, 5)
		)
		learned = frappe.get_doc("mDesk App Rule", {"pattern": "forum.test"})
		self.assertEqual(learned.category, "Uncategorised")
		learned.category = "Unproductive"
		learned.save(ignore_permissions=True)  # in tests the reclassify job runs immediately
		self.assertEqual(
			frappe.db.get_value("mDesk Activity Log", {"domain": "forum.test"}, "category"), "Unproductive"
		)


class TestScreenshots(MonitoringBase):
	def payload(self, when, **extra):
		import uuid

		return {
			"id": str(uuid.uuid4()),
			"taken_at": to_epoch(when),
			"app": "Code",
			"image": tiny_jpeg_b64(),
			**extra,
		}

	def test_save_and_rules(self):
		with self.assertRaises(AgentError) as ctx:
			screenshots.save(self.device, self.payload(at(8, 0)), at=at(8, 1))
		self.assertEqual(ctx.exception.code, "not_tracking")

		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		out = screenshots.save(self.device, self.payload(at(9, 5)), at=at(9, 6))
		doc = frappe.get_doc("mDesk Screenshot", out["screenshot"])
		self.assertTrue(doc.image.startswith("/private/files/"))
		self.assertTrue(doc.thumbnail.startswith("/private/files/"))

		with self.assertRaises(AgentError) as ctx:
			screenshots.save(self.device, {**self.payload(at(9, 7)), "image": "not-base64!"}, at=at(9, 8))
		self.assertEqual(ctx.exception.code, "bad_request")

		frappe.db.set_value("Employee", self.employee, "mdesk_screenshots", "Off")
		with self.assertRaises(AgentError) as ctx:
			screenshots.save(self.device, self.payload(at(9, 9)), at=at(9, 10))
		self.assertEqual(ctx.exception.code, "screenshots_disabled")
		screenshots.delete([doc.name])

	def test_retention_keeps_marked_screenshots(self):
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		old = screenshots.save(self.device, self.payload(at(9, 5)), at=at(9, 6))["screenshot"]
		kept = screenshots.save(self.device, self.payload(at(9, 15)), at=at(9, 16))["screenshot"]
		frappe.db.set_value("mDesk Screenshot", kept, "keep", 1)
		self.assertGreaterEqual(screenshots.purge_expired(), 1)
		self.assertFalse(frappe.db.exists("mDesk Screenshot", old))
		self.assertTrue(frappe.db.exists("mDesk Screenshot", kept))
		screenshots.delete([kept])


class TestDevices(MonitoringBase):
	def test_enrolment_code_is_single_use_and_expires(self):
		out = devices.create_device(self.employee, "Personal")
		with self.assertRaises(AgentError) as ctx:
			devices.enroll({"code": "WRONG-CODE"}, OFFICE_IP)
		self.assertEqual(ctx.exception.code, "invalid_code")
		res = devices.enroll({"code": out["code"].lower(), "hostname": "mac", "os": "macos"}, OFFICE_IP)
		self.assertEqual(res["device_status"], "Pending Approval")
		self.assertTrue(res["secret"])
		with self.assertRaises(AgentError):
			devices.enroll({"code": out["code"]}, OFFICE_IP)

		again = devices.new_code(res["device"])
		frappe.db.set_value("mDesk Device", res["device"], "enrollment_expires", at(0, 0))
		with self.assertRaises(AgentError) as ctx:
			devices.enroll({"code": again["code"]}, OFFICE_IP)
		self.assertEqual(ctx.exception.code, "code_expired")

	def test_new_code_revokes_old_secret(self):
		from frappe.utils.password import get_decrypted_password

		self.assertTrue(
			get_decrypted_password("mDesk Device", self.device.name, "device_secret", raise_exception=False)
		)
		devices.new_code(self.device.name)
		self.assertFalse(
			get_decrypted_password("mDesk Device", self.device.name, "device_secret", raise_exception=False)
		)
		self.assertEqual(frappe.db.get_value("mDesk Device", self.device.name, "status"), "Waiting for Agent")

	def test_signature(self):
		sig = devices.signature("s3cret", 1700000000, "heartbeat", b'{"a":1}')
		self.assertEqual(sig, devices.signature("s3cret", "1700000000", "heartbeat", b'{"a":1}'))
		self.assertNotEqual(sig, devices.signature("s3cret", 1700000000, "check_in", b'{"a":1}'))
		self.assertEqual(len(sig), 64)

	def test_heartbeat_issues_raise_events(self):
		frappe.db.set_value("mDesk Device", self.device.name, "last_seen", at(8, 0))
		device = device_row(self.device.name)
		devices.heartbeat(
			device,
			{"permissions": {"screen_recording": False}, "session_type": "aqua"},
			OFFICE_IP,
			at=at(9, 0),
		)
		row = device_row(self.device.name)
		self.assertEqual(row.monitoring_ok, 0)
		self.assertIn("Screen recording", row.monitoring_issues)
		self.assertTrue(
			frappe.db.exists(
				"mDesk Agent Event", {"device": self.device.name, "event_type": "Permission Missing"}
			)
		)
		devices.heartbeat(device_row(self.device.name), {"session_type": "wayland"}, OFFICE_IP, at=at(9, 1))
		row = device_row(self.device.name)
		self.assertIn("Wayland", row.monitoring_issues)
		self.assertEqual(row.monitoring_issue_codes, "wayland_session")

	def test_agent_gets_issue_codes_and_accessibility_never_blocks(self):
		from mdesk.api.agent import _full_state

		hb = {"permissions": {"screen_recording": True, "accessibility": False}, "session_type": "aqua"}
		device = devices.heartbeat(device_row(self.device.name), hb, OFFICE_IP, at=at(9, 0))
		self.assertEqual(device.monitoring_ok, 1)
		self.assertEqual(
			_full_state(device_row(self.device.name))["monitoring"],
			{"ok": True, "issues": [], "warnings": []},
		)

		hb = {"permissions": {"screen_recording": False}, "session_type": "wayland"}
		devices.heartbeat(device_row(self.device.name), hb, OFFICE_IP, at=at(9, 1))
		monitoring = _full_state(device_row(self.device.name))["monitoring"]
		self.assertEqual(
			monitoring,
			{"ok": False, "issues": ["screen_recording_missing", "wayland_session"], "warnings": []},
		)

	def test_status_changes_only_through_actions(self):
		doc = frappe.get_doc("mDesk Device", self.device.name)
		doc.status = "Blocked"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		doc.reload()
		doc.block()
		self.assertEqual(frappe.db.get_value("mDesk Device", doc.name, "status"), "Blocked")


class TestJobs(MonitoringBase):
	def test_offline_alert_and_auto_check_out(self):
		set_settings(offline_alert_minutes=10, auto_check_out_offline_minutes=0)
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		frappe.db.set_value("mDesk Device", self.device.name, "last_seen", at(9, 30))
		jobs.check_offline(at=at(9, 35))
		self.assertFalse(
			frappe.db.exists("mDesk Agent Event", {"work_day": wd, "event_type": "Agent Offline"})
		)
		jobs.check_offline(at=at(9, 45))
		self.assertTrue(
			frappe.db.exists("mDesk Agent Event", {"work_day": wd, "event_type": "Agent Offline"})
		)
		jobs.check_offline(at=at(9, 50))
		self.assertEqual(
			frappe.db.count("mDesk Agent Event", {"work_day": wd, "event_type": "Agent Offline"}), 1
		)

		devices.heartbeat(device_row(self.device.name), {}, OFFICE_IP, at=at(9, 55))
		self.assertTrue(
			frappe.db.exists("mDesk Agent Event", {"work_day": wd, "event_type": "Agent Back Online"})
		)

		set_settings(auto_check_out_offline_minutes=30)
		jobs.check_offline(at=at(10, 30))
		doc = frappe.get_doc("mDesk Work Day", wd)
		self.assertEqual((doc.status, doc.auto_checked_out), ("Checked Out", 1))
		self.assertEqual(str(doc.check_out), str(at(9, 55)))

	def test_forgotten_check_out(self):
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		frappe.db.set_value("mDesk Device", self.device.name, "last_seen", at(17, 20))
		jobs.auto_check_out(at=at(19, 0))  # before 18:00 + 120 min
		self.assertEqual(frappe.db.get_value("mDesk Work Day", wd, "status"), "Working")
		jobs.auto_check_out(at=at(20, 5))
		doc = frappe.get_doc("mDesk Work Day", wd)
		self.assertEqual((doc.status, doc.auto_checked_out), ("Checked Out", 1))
		self.assertEqual(str(doc.check_out), str(at(17, 20)))


class TestAccess(MonitoringBase):
	def test_manager_sees_team_and_employee_sees_self_when_allowed(self):
		manager_user = make_user("_test_mdesk_mgr@example.com", ("Employee", "mDesk Manager"))
		staff_user = make_user("_test_mdesk_staff@example.com", ("Employee",))
		manager = make_employee("Mgr", user=manager_user)
		staff = make_employee("Staff", reports_to=manager, user=staff_user)
		deep = make_employee("Deep", reports_to=staff)
		set_settings(employee_can_see_timeline=1, employee_can_see_screenshots=1)

		frappe.set_user(manager_user)
		# the manager's own timeline is visible too, because self view is on
		self.assertEqual(set(visible_employees(what="timeline")), {manager, staff, deep})
		self.assertFalse(can_view(self.employee))

		frappe.set_user(staff_user)
		self.assertEqual(visible_employees(what="timeline"), [staff])
		self.assertEqual(visible_employees(what="screenshots"), [staff])
		frappe.set_user("Administrator")
		frappe.db.set_value("Employee", staff, "mdesk_see_screenshots", "No")
		frappe.set_user(staff_user)
		self.assertEqual(visible_employees(what="screenshots"), [])
		self.assertEqual(visible_employees(what="devices"), [staff])

		frappe.set_user("Administrator")
		set_settings(employee_can_see_timeline=0)
		frappe.set_user(staff_user)
		self.assertEqual(visible_employees(what="timeline"), [])
		self.assertIsNone(visible_employees("Administrator"))

	def test_desk_permission_hooks_filter_lists(self):
		staff_user = make_user("_test_mdesk_staff2@example.com", ("Employee",))
		staff = make_employee("Staff2", user=staff_user)
		workday.check_in(make_device(staff), OFFICE_IP, at(9, 0))
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		set_settings(employee_can_see_timeline=1)
		frappe.set_user(staff_user)
		names = frappe.get_list("mDesk Work Day", pluck="employee")
		self.assertEqual(set(names), {staff})


class TestDeskApi(MonitoringBase):
	def test_live_board_and_day_view(self):
		from mdesk.api import desk

		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		activity.ingest(self.device, [segment(at(9, 1), app="Code")], at=at(9, 5))
		no_device = make_employee("NoDevice", department=self.dept)
		board = desk.live_board()
		self.assertNotIn(no_device, [c["employee"] for c in board["cards"]])
		self.assertIn(no_device, [c["employee"] for c in desk.live_board(show_all=1)["cards"]])
		card = next(c for c in board["cards"] if c["employee"] == self.employee)
		# An open day shows even when it started on an earlier date; no heartbeat yet → Offline.
		self.assertEqual(card["status"], "Offline")
		day = desk.day_view(self.employee, str(at(9, 0).date()))
		self.assertEqual(day["work_day"]["status"], "Working")
		self.assertEqual(day["apps"][0]["app"], "Code")

	def test_employee_can_create_code_for_own_computer_only(self):
		from mdesk.api import desk

		staff_user = make_user("_test_mdesk_staff3@example.com", ("Employee",))
		staff = make_employee("Staff3", user=staff_user)
		frappe.set_user(staff_user)
		out = desk.create_enrollment_code()
		self.assertEqual(frappe.db.get_value("mDesk Device", out["device"], "ownership"), "Personal")
		self.assertEqual(frappe.db.get_value("mDesk Device", out["device"], "employee"), staff)
		with self.assertRaises(frappe.PermissionError):
			desk.create_enrollment_code(employee=self.employee)
		with self.assertRaises(frappe.PermissionError):
			desk.live_board()

	def test_wayland_capabilities_give_warnings_not_blocks(self):
		from mdesk.api.agent import _full_state

		hb = {
			"session_type": "wayland",
			"permissions": {"screen_recording": True},
			"capabilities": {"screenshots": True, "active_window": False, "idle": True},
		}
		device = devices.heartbeat(device_row(self.device.name), hb, OFFICE_IP, at=at(9, 0))
		self.assertEqual(device.monitoring_ok, 1)
		monitoring = _full_state(device_row(self.device.name))["monitoring"]
		self.assertEqual(monitoring, {"ok": True, "issues": [], "warnings": ["active_window_unavailable"]})

		old_agent = {"session_type": "wayland", "permissions": {"screen_recording": False}}
		devices.heartbeat(device_row(self.device.name), old_agent, OFFICE_IP, at=at(9, 1))
		monitoring = _full_state(device_row(self.device.name))["monitoring"]
		self.assertEqual(monitoring["issues"], ["screen_recording_missing", "wayland_session"])
		self.assertFalse(monitoring["ok"])

	def test_breaks_payload_shows_minutes_left(self):
		from mdesk.api.agent import _breaks_payload

		frappe.db.set_value("mDesk Break Type", "Tea", {"allow_multiple": 1, "max_minutes": 30})
		wd = workday.check_in(self.device, OFFICE_IP, at(9, 0)).work_day
		workday.start_break(self.device, OFFICE_IP, "Tea", at(10, 0))
		workday.end_break(self.device, OFFICE_IP, at(10, 12))
		payload = _breaks_payload(self.employee, {"work_day": wd}, None, at(10, 30))
		tea = next(b for b in payload if b["break_type"] == "Tea")
		self.assertEqual(
			(tea["allow_multiple"], tea["remaining_today"], tea["remaining_minutes"]), (True, 1, 18)
		)
		lunch = next(b for b in payload if b["break_type"] == "Lunch")
		self.assertEqual(
			(lunch["allow_multiple"], lunch["remaining_today"], lunch["remaining_minutes"]), (False, 1, 45)
		)


class TestAppReview(MonitoringBase):
	def setUp(self):
		super().setUp()
		self.manager_user = make_user("_test_mdesk_reviewer@example.com", ("Employee", "mDesk Manager"))
		manager = make_employee("Reviewer", user=self.manager_user)
		frappe.db.set_value("Employee", self.employee, "reports_to", manager)
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		activity.ingest(
			self.device,
			[segment(at(9, 1), app="_Test Browser", domain="newtool.test", title="New tool — dashboard")],
			at=at(9, 5),
		)

	def test_suggestion_is_created_with_who_and_usage(self):
		from mdesk.api import desk

		rule = frappe.get_doc("mDesk App Rule", {"pattern": "newtool.test"})
		self.assertEqual(
			(rule.category, rule.auto_created, rule.first_seen_by), ("Uncategorised", 1, self.employee)
		)
		frappe.set_user(self.manager_user)
		out = desk.app_suggestions(days=90)
		row = next(r for r in out["suggestions"] if r["pattern"] == "newtool.test")
		self.assertEqual((row["active_seconds"], row["people"]), (60, 1))
		self.assertIn("New tool", row["sample_title"])

	def test_manager_classifies_for_everyone_or_a_department(self):
		from mdesk.api import desk

		rule = frappe.get_doc("mDesk App Rule", {"pattern": "newtool.test"})
		frappe.set_user(self.manager_user)
		desk.classify_apps([rule.name], "Productive", department=self.dept)
		dept_rule = frappe.get_doc(
			"mDesk App Rule", {"pattern": "newtool.test", "applies_to": "Department", "department": self.dept}
		)
		self.assertEqual((dept_rule.category, dept_rule.reviewed_by), ("Productive", self.manager_user))
		self.assertEqual(frappe.db.get_value("mDesk App Rule", rule.name, "category"), "Uncategorised")
		# the employee is in that department, so their activity is now productive
		self.assertEqual(
			frappe.db.get_value("mDesk Activity Log", {"domain": "newtool.test"}, "category"), "Productive"
		)

		desk.classify_apps([rule.name], "Unproductive")
		rule.reload()
		self.assertEqual((rule.category, rule.reviewed_by), ("Unproductive", self.manager_user))
		self.assertTrue(rule.reviewed_on)
		self.assertNotIn("newtool.test", [r["pattern"] for r in desk.app_suggestions(days=90)["suggestions"]])
		with self.assertRaises(frappe.ValidationError):
			desk.classify_apps([rule.name], "Uncategorised")

	def test_employees_cannot_review(self):
		from mdesk.api import desk

		staff = make_user("_test_mdesk_staff9@example.com", ("Employee",))
		frappe.set_user(staff)
		with self.assertRaises(frappe.PermissionError):
			desk.app_suggestions()
		with self.assertRaises(frappe.PermissionError):
			desk.classify_apps([], "Productive")

	def test_daily_notification_for_new_suggestions(self):
		frappe.db.set_value("mDesk App Rule", {"pattern": "newtool.test"}, "first_seen", at(9, 5))
		sent = jobs.notify_new_suggestions(at=at(18, 0))
		self.assertGreaterEqual(sent, 1)
		self.assertTrue(
			frappe.db.exists(
				"Notification Log", {"for_user": self.manager_user, "link": "/desk/mdesk-app-review"}
			)
		)


class TestLiveBoardLeave(MonitoringBase):
	def leave(self, employee, status, docstatus, from_date=None, to_date=None, half_day=0):
		from frappe.utils import today

		doc = frappe.get_doc(
			{
				"doctype": "Leave Application",
				"employee": employee,
				"leave_type": "Casual Leave",
				"from_date": from_date or today(),
				"to_date": to_date or today(),
				"half_day": half_day,
				"half_day_date": (from_date or today()) if half_day else None,
				"status": status,
				"posting_date": today(),
				"company": frappe.db.get_value("Employee", employee, "company"),
			}
		)
		doc.name = f"_T-LAP-{frappe.generate_hash(length=8)}"
		doc.docstatus = docstatus
		doc.db_insert()
		return doc.name

	def card(self, employee):
		from mdesk.api import desk

		return next(c for c in desk.live_board()["cards"] if c["employee"] == employee)

	def test_approved_leave_shows_on_leave(self):
		if not frappe.db.exists("Leave Type", "Casual Leave"):
			frappe.get_doc({"doctype": "Leave Type", "leave_type_name": "Casual Leave"}).insert()
		name = self.leave(self.employee, "Approved", 1)
		card = self.card(self.employee)
		self.assertEqual(card["status"], "On Leave")
		self.assertEqual((card["leave"]["name"], card["leave"]["approved"]), (name, True))

	def test_applied_leave_is_a_badge_not_a_status(self):
		if not frappe.db.exists("Leave Type", "Casual Leave"):
			frappe.get_doc({"doctype": "Leave Type", "leave_type_name": "Casual Leave"}).insert()
		self.leave(self.employee, "Open", 0)
		card = self.card(self.employee)
		self.assertEqual(card["status"], "Not Checked In")
		self.assertFalse(card["leave"]["approved"])

	def test_half_day_rejected_and_other_days(self):
		from frappe.utils import add_days, today

		from mdesk.api.desk import leaves_on

		if not frappe.db.exists("Leave Type", "Casual Leave"):
			frappe.get_doc({"doctype": "Leave Type", "leave_type_name": "Casual Leave"}).insert()
		other = make_employee("Leaver")
		third = make_employee("Rejected")
		make_device(other)
		self.leave(self.employee, "Approved", 1, half_day=1)
		self.leave(other, "Approved", 1, from_date=add_days(today(), 1), to_date=add_days(today(), 3))
		self.leave(third, "Rejected", 1)
		found = leaves_on([self.employee, other, third], frappe.utils.getdate(today()))
		self.assertEqual(set(found), {self.employee})
		self.assertTrue(found[self.employee]["half_day"])
		# a half day off doesn't replace the status
		self.assertEqual(self.card(self.employee)["status"], "Not Checked In")


class TestServerClockInUTC(MonitoringBase):
	"""Frappe Cloud servers run in UTC while the site uses another timezone (e.g. Asia/Kolkata)."""

	def test_agent_sees_real_time_when_server_os_is_utc(self):
		import os
		import time as time_module

		from mdesk.api.agent import _respond
		from mdesk.utils import from_epoch, now_epoch

		old_tz = os.environ.get("TZ")
		os.environ["TZ"] = "UTC"
		time_module.tzset()
		try:
			self.assertLess(abs(now_epoch() - time_module.time()), 1)
			self.assertEqual(from_epoch(to_epoch(at(10, 0))), at(10, 0))
			reply = _respond(lambda device, payload, ip: {}, None, auth=False)
			# before the fix this was 5.5 hours ahead on an Asia/Kolkata site
			self.assertLess(abs(reply["server_time"] - time_module.time()), 5)

			workday.check_in(self.device, OFFICE_IP, at(9, 0))
			out = activity.ingest(self.device, [segment(at(9, 1))], at=at(9, 5))
			self.assertEqual(out["accepted"], 1)
		finally:
			if old_tz is None:
				os.environ.pop("TZ", None)
			else:
				os.environ["TZ"] = old_tz
			time_module.tzset()


class TestIpChangeNoise(MonitoringBase):
	def test_ip_changes_logged_at_most_hourly(self):
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		frappe.db.set_value("mDesk Device", self.device.name, "last_ip", "203.0.113.1")
		for minute, ip in ((1, "203.0.113.2"), (2, "203.0.113.3"), (30, "203.0.113.4")):
			devices.heartbeat(device_row(self.device.name), {}, ip, at=at(9, minute))
		self.assertEqual(
			frappe.db.count("mDesk Agent Event", {"device": self.device.name, "event_type": "IP Changed"}), 1
		)
		devices.heartbeat(device_row(self.device.name), {}, "203.0.113.9", at=at(10, 5))
		self.assertEqual(
			frappe.db.count("mDesk Agent Event", {"device": self.device.name, "event_type": "IP Changed"}), 2
		)


class TestScreenshotCompression(MonitoringBase):
	def test_stored_as_webp_at_the_chosen_size(self):
		import base64
		import uuid
		from io import BytesIO

		from PIL import Image

		from mdesk.api.agent import _full_state

		set_settings(screenshot_quality="Low")
		big = BytesIO()
		Image.new("RGB", (2400, 1500), (40, 90, 160)).save(big, format="JPEG", quality=90)
		workday.check_in(self.device, OFFICE_IP, at(9, 0))
		out = screenshots.save(
			self.device,
			{
				"id": str(uuid.uuid4()),
				"taken_at": to_epoch(at(9, 5)),
				"app": "Code",
				"image": base64.b64encode(big.getvalue()).decode(),
			},
			at=at(9, 6),
		)
		doc = frappe.get_doc("mDesk Screenshot", out["screenshot"])
		self.assertTrue(doc.image.endswith(".webp"))
		file = frappe.get_doc("File", {"file_url": doc.image})
		with Image.open(BytesIO(file.get_content())) as img:
			self.assertEqual(max(img.size), 1280)
		config = _full_state(device_row(self.device.name))["config"]
		self.assertEqual((config["screenshot_max_side"], config["screenshot_quality"]), (1280, 45))
		set_settings(screenshot_quality="Medium")
		screenshots.delete([doc.name])
