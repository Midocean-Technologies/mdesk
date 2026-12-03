"""Demo data for showing mDesk on a developer / demo site. Never run on a real site.

bench --site <site> execute mdesk.setup.demo.make_demo --kwargs "{'confirm': 1}"

Creates a shift, an office network, app rules, 8 employees with approved devices, and a week of
attendance, activity and screenshots through the real services (check-in, breaks, ingest).
"""

import base64
import random
import uuid
from datetime import datetime, time, timedelta
from io import BytesIO

import frappe
from frappe.utils import add_days, get_datetime, getdate

from mdesk.services import activity, devices, jobs, screenshots, workday
from mdesk.services.events import log_event
from mdesk.utils import now, to_epoch

COMPANY_FALLBACK = None
SHIFT = "General"
NETWORK = "Head Office"
IP = "127.0.0.1"

PROFILES = {
	"dev": [
		("Code", "", "workday.py — mdesk", 30),
		("Google Chrome", "github.com", "Pull requests · acme/platform", 14),
		("Terminal", "", "zsh — ~/projects", 10),
		("Slack", "", "#engineering", 8),
		("Google Chrome", "stackoverflow.com", "python - How do I … - Stack Overflow", 6),
		("Google Chrome", "docs.google.com", "Sprint plan — Google Docs", 4),
		("zoom.us", "", "Daily stand-up", 5),
		("Google Chrome", "youtube.com", "YouTube", 3),
		("Google Chrome", "news.ycombinator.com", "Hacker News", 2),
		("Google Chrome", "notion.so", "Sprint notes — Notion", 3),
	],
	"sales": [
		("Google Chrome", "linkedin.com", "LinkedIn Sales Navigator", 18),
		("Google Chrome", "mail.google.com", "Inbox — Gmail", 14),
		("Microsoft Excel", "", "Pipeline Q4.xlsx", 10),
		("Slack", "", "#sales", 8),
		("zoom.us", "", "Demo call — Northwind", 12),
		("WhatsApp", "", "WhatsApp", 6),
		("Google Chrome", "facebook.com", "Facebook", 4),
		("Google Chrome", "cricbuzz.com", "Live score — Cricbuzz", 2),
	],
	"marketing": [
		("Figma", "", "Campaign — November", 18),
		("Google Chrome", "canva.com", "Social post — Canva", 10),
		("Google Chrome", "linkedin.com", "Company page", 6),
		("Slack", "", "#marketing", 8),
		("Google Chrome", "docs.google.com", "Content calendar", 8),
		("Google Chrome", "instagram.com", "Instagram", 6),
		("Google Chrome", "youtube.com", "YouTube", 6),
		("Google Chrome", "trello.com", "Content board — Trello", 4),
	],
	"support": [
		("Google Chrome", "support.example.com", "Ticket #4821 — Support", 26),
		("Slack", "", "#support", 10),
		("Google Chrome", "mail.google.com", "Inbox — Gmail", 10),
		("zoom.us", "", "Customer call", 6),
		("Google Chrome", "docs.google.com", "Knowledge base", 6),
		("Google Chrome", "netflix.com", "Netflix", 2),
		("Google Chrome", "chatgpt.com", "ChatGPT", 3),
	],
	"accounts": [
		("Microsoft Excel", "", "GST reconciliation.xlsx", 25),
		("Google Chrome", "mail.google.com", "Inbox — Gmail", 10),
		("Google Chrome", "incometax.gov.in", "e-Filing", 6),
		("Slack", "", "#finance", 5),
		("Finder", "", "Invoices", 4),
		("Google Chrome", "youtube.com", "YouTube", 3),
	],
}

PEOPLE = [
	# name, department, profile, gender, ownership, extra
	("Priya Sharma", "Management", "sales", "Female", "Company", {"manager": True}),
	("Arjun Mehta", "Research & Development", "dev", "Male", "Company", {"user": "employee"}),
	("Neha Kapoor", "Research & Development", "dev", "Female", "Company", {}),
	("Rahul Verma", "Sales", "sales", "Male", "Company", {}),
	("Ananya Iyer", "Marketing", "marketing", "Female", "Company", {}),
	("Vikram Singh", "Customer Service", "support", "Male", "Company", {}),
	("Sara Thomas", "Accounts", "accounts", "Female", "Company", {}),
	("Karan Patel", "Research & Development", "dev", "Male", "Personal", {"no_screenshots_view": True}),
]

RULES = [
	("Application", "Code", "Productive", None),
	("Application", "Terminal", "Productive", None),
	("Application", "Slack", "Productive", None),
	("Application", "zoom.us", "Productive", None),
	("Application", "Figma", "Productive", None),
	("Application", "Microsoft Excel", "Productive", None),
	("Application", "WhatsApp", "Neutral", None),
	("Application", "Finder", "Neutral", None),
	("Website", "github.com", "Productive", None),
	("Website", "stackoverflow.com", "Productive", None),
	("Website", "docs.google.com", "Productive", None),
	("Website", "mail.google.com", "Productive", None),
	("Website", "canva.com", "Productive", None),
	("Website", "incometax.gov.in", "Productive", None),
	("Website", "linkedin.com", "Neutral", None),
	("Website", "linkedin.com", "Productive", "Sales"),
	("Website", "linkedin.com", "Productive", "Marketing"),
	("Website", "instagram.com", "Productive", "Marketing"),
	("Website", "instagram.com", "Unproductive", None),
	("Website", "youtube.com", "Unproductive", None),
	("Website", "facebook.com", "Unproductive", None),
	("Website", "netflix.com", "Unproductive", None),
	("Website", "news.ycombinator.com", "Unproductive", None),
]

COLORS = {
	"Code": (30, 41, 59),
	"Terminal": (17, 24, 39),
	"Slack": (74, 21, 75),
	"zoom.us": (37, 99, 235),
	"Figma": (44, 44, 44),
	"Microsoft Excel": (22, 101, 52),
	"Google Chrome": (241, 245, 249),
	"WhatsApp": (18, 140, 126),
	"Finder": (229, 231, 235),
}


# --------------------------------------------------------------------------- masters


def _company():
	return (
		frappe.defaults.get_global_default("company") or frappe.get_all("Company", pluck="name", limit=1)[0]
	)


def _department(label: str, company: str) -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{label} - {abbr}"
	if not frappe.db.exists("Department", name):
		frappe.get_doc(
			{
				"doctype": "Department",
				"department_name": label,
				"company": company,
				"parent_department": "All Departments",
			}
		).insert(ignore_permissions=True)
	return name


def _shift():
	if not frappe.db.exists("Shift Type", SHIFT):
		frappe.get_doc(
			{
				"doctype": "Shift Type",
				"name": SHIFT,
				"start_time": "09:30:00",
				"end_time": "18:30:00",
				"begin_check_in_before_shift_start_time": 60,
				"allow_check_out_after_shift_end_time": 180,
				"enable_late_entry_marking": 1,
				"late_entry_grace_period": 15,
				"enable_early_exit_marking": 1,
				"early_exit_grace_period": 15,
				"determine_check_in_and_check_out": "Strictly based on Log Type in Employee Checkin",
				"working_hours_calculation_based_on": "Every Valid Check-in and Check-out",
				"mdesk_breaks": [
					{"break_type": "Lunch", "window_start": "12:30:00", "window_end": "15:00:00"},
					{"break_type": "Tea"},
				],
			}
		).insert(ignore_permissions=True)


def _network():
	if not frappe.db.exists("mDesk Office Network", NETWORK):
		frappe.get_doc(
			{
				"doctype": "mDesk Office Network",
				"network_name": NETWORK,
				"ip_ranges": "127.0.0.1\n::1\n10.0.0.0/8\n172.16.0.0/12\n192.168.0.0/16",
				"description": "Demo: local and private networks",
			}
		).insert(ignore_permissions=True)


def _rules(company):
	for rule_type, pattern, category, dept in RULES:
		dept_name = _department(dept, company) if dept else None
		filters = {
			"rule_type": rule_type,
			"pattern": pattern,
			"applies_to": "Department" if dept else "Everyone",
			"department": dept_name,
		}
		existing = frappe.db.get_value("mDesk App Rule", filters, "name")
		doc = frappe.get_doc("mDesk App Rule", existing) if existing else frappe.new_doc("mDesk App Rule")
		doc.update({**filters, "category": category, "enabled": 1})
		doc.flags.skip_reclassify = True
		doc.save(ignore_permissions=True)


def _user(email: str, first_name: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": first_name,
				"send_welcome_email": 0,
				"new_password": frappe.generate_hash(length=20),
				"roles": [{"role": r} for r in roles],
			}
		).insert(ignore_permissions=True)
	return email


def _employees(company):
	created = []
	manager = None
	for name, dept, profile, gender, ownership, extra in PEOPLE:
		first, last = name.split(" ", 1)
		emp = frappe.db.get_value("Employee", {"employee_name": name, "company": company}, "name")
		if not emp:
			doc = frappe.get_doc(
				{
					"doctype": "Employee",
					"first_name": first,
					"last_name": last,
					"gender": gender,
					"date_of_birth": "1992-05-14",
					"date_of_joining": "2024-01-01",
					"company": company,
					"department": _department(dept, company),
					"default_shift": SHIFT,
					"status": "Active",
				}
			)
			doc.insert(ignore_permissions=True)
			emp = doc.name
		updates = {"default_shift": SHIFT, "mdesk_enabled": 1}
		if extra.get("manager"):
			updates["user_id"] = _user("manager@example.com", first, ["Employee", "mDesk Manager"])
			manager = emp
		elif manager:
			updates["reports_to"] = manager
		if extra.get("user"):
			updates["user_id"] = _user("employee@example.com", first, ["Employee"])
		if extra.get("no_screenshots_view"):
			updates["mdesk_see_screenshots"] = "No"
		frappe.db.set_value("Employee", emp, updates)
		created.append((emp, name, profile, ownership))
	return created


def _device(emp, name, ownership, index):
	existing = frappe.db.get_value("mDesk Device", {"employee": emp}, "name")
	if existing:
		return frappe._dict(
			frappe.db.get_value("mDesk Device", existing, devices.DEVICE_FIELDS, as_dict=True)
		)
	os_name = "macos" if index % 3 else ("windows" if index % 2 else "linux")
	doc = frappe.get_doc({"doctype": "mDesk Device", "employee": emp, "ownership": ownership})
	doc.insert(ignore_permissions=True)
	doc.update(
		{
			"hostname": f"{name.split()[0].lower()}-{'mbp' if os_name == 'macos' else 'pc'}",
			"os": os_name,
			"os_version": {"macos": "macOS 26.1", "windows": "Windows 11 Pro", "linux": "Ubuntu 24.04"}[
				os_name
			],
			"agent_version": "0.1.0",
			"session_type": {"macos": "aqua", "windows": "windows", "linux": "x11"}[os_name],
			"enrolled_on": now() - timedelta(days=10),
			"policy_accepted_on": now() - timedelta(days=10),
			"monitoring_ok": 1,
			"device_secret": frappe.generate_hash(length=32),
		}
	)
	doc.flags.mdesk_action = True
	doc.status = "Approved"
	doc.save(ignore_permissions=True)
	return frappe._dict(frappe.db.get_value("mDesk Device", doc.name, devices.DEVICE_FIELDS, as_dict=True))


# --------------------------------------------------------------------------- activity


def _pick(profile, rng):
	items = PROFILES[profile]
	return rng.choices(items, weights=[i[3] for i in items])[0]


def _segments(profile, start, end, rng, offline_after=None):
	"""Minute segments between start and end with app dwell, idle stretches and a few gaps."""
	segs = []
	t = start
	app = _pick(profile, rng)
	dwell = rng.randint(2, 14)
	idle_left = gap_left = 0
	while t + timedelta(seconds=60) <= end:
		if offline_after and t >= offline_after:
			break
		if gap_left:
			gap_left -= 1
			t += timedelta(minutes=1)
			continue
		if not idle_left and not gap_left:
			r = rng.random()
			if r < 0.012:
				idle_left = rng.randint(6, 16)
			elif r < 0.016:
				gap_left = rng.randint(8, 20)
				continue
		dwell -= 1
		if dwell <= 0:
			app = _pick(profile, rng)
			dwell = rng.randint(2, 14)
		if idle_left:
			idle_left -= 1
			active = 0 if idle_left < 10 else rng.randint(0, 15)
		else:
			active = rng.randint(38, 60)
		segs.append(
			{
				"id": str(uuid.uuid4()),
				"start": to_epoch(t),
				"end": to_epoch(t + timedelta(seconds=60)),
				"app": app[0],
				"domain": app[1],
				"title": app[2],
				"active_seconds": active,
				"idle_seconds": 60 - active,
			}
		)
		t += timedelta(minutes=1)
	return segs


def _fake_screen(app, domain, title, who, when, rng):
	from PIL import Image, ImageDraw, ImageFont

	w, h = 1280, 800
	bg = COLORS.get(app, (226, 232, 240))
	img = Image.new("RGB", (w, h), (24, 32, 48))
	d = ImageDraw.Draw(img)
	d.rectangle([0, 0, w, 28], fill=(236, 239, 244))
	try:
		font = ImageFont.load_default(size=20)
		small = ImageFont.load_default(size=15)
	except TypeError:
		font = small = ImageFont.load_default()
	d.text((12, 5), f"{app}   {when:%a %d %b  %H:%M}", fill=(40, 40, 40), font=small)
	d.rounded_rectangle([60, 70, w - 60, h - 60], radius=12, fill=bg)
	dark = sum(bg) < 300
	ink = (230, 236, 245) if dark else (40, 48, 60)
	d.rectangle([60, 70, w - 60, 112], fill=tuple(max(0, c - 18) for c in bg))
	d.text((80, 80), (domain or app) + "  —  " + title, fill=ink, font=font)
	y = 140
	for _ in range(rng.randint(10, 16)):
		width = rng.randint(200, w - 260)
		d.rounded_rectangle(
			[90, y, 90 + width, y + 14],
			radius=6,
			fill=tuple(min(255, c + 25) if dark else max(0, c - 30) for c in bg),
		)
		y += 34
	d.text((w - 260, h - 40), f"demo · {who}", fill=(160, 170, 185), font=small)
	out = BytesIO()
	img.save(out, format="JPEG", quality=60)
	return base64.b64encode(out.getvalue()).decode()


def _shots(device, profile, who, periods, rng, every=10):
	for start, end in periods:
		t = start
		while t + timedelta(minutes=every) <= end:
			at = t + timedelta(seconds=rng.randint(30, every * 60 - 30))
			app = _pick(profile, rng)
			screenshots.save(
				device,
				{
					"id": str(uuid.uuid4()),
					"taken_at": to_epoch(at),
					"monitor": 0,
					"app": app[0],
					"domain": app[1],
					"title": app[2],
					"activity_pct": rng.randint(45, 100),
					"image": _fake_screen(app[0], app[1], app[2], who, at, rng),
				},
				at=at + timedelta(seconds=5),
			)
			t += timedelta(minutes=every)


def _at(day, hh, mm, jitter, rng):
	base = datetime.combine(day, time(hh, mm))
	return base + timedelta(minutes=rng.randint(-jitter, jitter), seconds=rng.randint(0, 59))


def _simulate_day(device, emp, who, profile, day, rng, today_mode=None, screenshots_on=False):
	"""Run one day through the real services. today_mode controls the live state for today."""
	current = now()
	if today_mode == "absent":
		return
	late = rng.random() < 0.2 or today_mode == "late"
	check_in = _at(day, 9, 50 if late else 9, 8 if late else 18, rng)
	if today_mode == "late":
		check_in = datetime.combine(day, time(10, 4))
	workday.check_in(device, IP, at=check_in)

	lunch_start = _at(day, 13, 10, 10, rng)
	lunch_end = lunch_start + timedelta(minutes=rng.choice([35, 40, 44, 50, 58]))
	tea_start = _at(day, 16, 15, 15, rng)
	tea_end = tea_start + timedelta(minutes=rng.randint(9, 19))
	early = rng.random() < 0.1
	check_out = _at(day, 17 if early else 18, 50 if early else 45, 20, rng)

	if today_mode:
		periods, end_live, offline_after = [], current - timedelta(minutes=1), None
		if today_mode == "break":
			tea_now = current - timedelta(minutes=11)
			periods = [(check_in, tea_now)]
			workday.start_break(device, IP, "Tea", at=tea_now)
			end_live = tea_now
		elif today_mode == "offline":
			offline_after = current - timedelta(minutes=42)
			periods = [(check_in, offline_after)]
			end_live = offline_after
		else:
			periods = [(check_in, end_live)]
		segs = []
		for a, b in periods:
			segs += _segments(profile, a, b, rng, offline_after)
		_ingest(device, segs, current)
		if screenshots_on:
			_shots(device, profile, who, periods, rng)
		return end_live

	workday.start_break(device, IP, "Lunch", at=lunch_start)
	workday.end_break(device, IP, at=lunch_end)
	workday.start_break(device, IP, "Tea", at=tea_start)
	workday.end_break(device, IP, at=tea_end)
	workday.check_out(device, IP, at=check_out)
	periods = [(check_in, lunch_start), (lunch_end, tea_start), (tea_end, check_out)]
	segs = []
	for a, b in periods:
		segs += _segments(profile, a, b, rng)
	_ingest(device, segs, check_out + timedelta(minutes=1))
	if screenshots_on:
		_shots(device, profile, who, periods, rng)
	return check_out


def _ingest(device, segs, at):
	for i in range(0, len(segs), 400):
		activity.ingest(device, segs[i : i + 400], at=at)


def make_demo(confirm: int = 0, days: int = 6):
	if not (frappe.conf.developer_mode and int(confirm)):
		frappe.throw("Demo data is only for developer sites. Pass confirm=1.")
	rng = random.Random(42)
	company = _company()
	_shift()
	_network()
	_rules(company)
	people = _employees(company)
	today = now().date()

	past = []
	d = today
	while len(past) < days:
		d = add_days(d, -1)
		if getdate(d).weekday() < 5:
			past.append(getdate(d))
	past.reverse()

	today_modes = {
		"Priya Sharma": "working",
		"Arjun Mehta": "working",
		"Neha Kapoor": "late",
		"Rahul Verma": "break",
		"Ananya Iyer": "working",
		"Vikram Singh": "offline",
		"Sara Thomas": "absent",
		"Karan Patel": "late",
	}
	for index, (emp, who, profile, ownership) in enumerate(people):
		if frappe.db.exists("mDesk Work Day", {"employee": emp}):
			continue
		device = _device(emp, who, ownership, index)
		for day in past:
			_simulate_day(device, emp, who, profile, day, rng, screenshots_on=(day == past[-1]))
			frappe.db.commit()
		mode = today_modes.get(who, "working")
		last = _simulate_day(device, emp, who, profile, today, rng, today_mode=mode, screenshots_on=True)
		if mode != "absent":
			app = _pick(profile, rng)
			device = devices.heartbeat(
				device,
				{
					"agent_version": "0.1.0",
					"session_type": "aqua",
					"permissions": {"screen_recording": True, "accessibility": True},
					"idle_seconds": 420 if who == "Ananya Iyer" else rng.randint(0, 40),
					"current": {"app": app[0], "domain": app[1], "title": app[2]},
					"tracking": mode not in ("break", "offline"),
				},
				IP,
				at=last if mode == "offline" else now(),
			)
		frappe.db.commit()
		print("demo:", who)

	frappe.db.set_value("mDesk Device", {"employee": people[4][0]}, "monitoring_ok", 1)
	log_event(
		"Permission Missing",
		employee=people[4][0],
		at=now() - timedelta(days=2, hours=3),
		details={"issues": ["screen_recording_missing"]},
	)
	log_event("Permission Restored", employee=people[4][0], at=now() - timedelta(days=2, hours=2, minutes=40))
	log_event(
		"Clock Changed",
		employee=people[2][0],
		at=now() - timedelta(days=1, hours=5),
		details={"skew_seconds": 640},
	)
	jobs.check_offline()
	frappe.db.commit()
	print("demo ready")


def refresh_live(confirm: int = 0):
	"""Bring today's demo up to now: new activity, screenshots and heartbeats for the demo people
	who are working, so the Live Board looks live. Vikram stays offline, Rahul stays on break."""
	if not (frappe.conf.developer_mode and int(confirm)):
		frappe.throw("Demo data is only for developer sites. Pass confirm=1.")
	rng = random.Random()
	current = now()
	profiles = {name: profile for name, _d, profile, *_rest in PEOPLE}
	for name, profile in profiles.items():
		emp = frappe.db.get_value("Employee", {"employee_name": name}, "name")
		wd_name = emp and workday.active_work_day(emp)
		if not wd_name or name == "Vikram Singh":
			continue
		dev_name = frappe.db.get_value("mDesk Device", {"employee": emp, "status": "Approved"}, "name")
		if not dev_name:
			continue
		device = frappe._dict(
			frappe.db.get_value("mDesk Device", dev_name, devices.DEVICE_FIELDS, as_dict=True)
		)
		wd = frappe.get_doc("mDesk Work Day", wd_name)
		app = _pick(profile, rng)
		if wd.status == "Working":
			last = frappe.get_all(
				"mDesk Activity Log", filters={"work_day": wd_name}, pluck="end", order_by="end desc", limit=1
			)
			last = last[0] if last else None
			start = max(get_datetime(last or wd.check_in), current - timedelta(hours=3))
			end = current - timedelta(seconds=30)
			if end - start > timedelta(minutes=1):
				_ingest(device, _segments(profile, start, end, rng), current)
				last_shot = frappe.db.get_value(
					"mDesk Screenshot", {"work_day": wd_name}, "taken_at", order_by="taken_at desc"
				)
				if not last_shot or current - get_datetime(last_shot) > timedelta(minutes=10):
					_shots(device, profile, name, [(max(start, current - timedelta(minutes=30)), end)], rng)
		devices.heartbeat(
			device,
			{
				"agent_version": device.agent_version or "0.1.0",
				"session_type": "aqua",
				"permissions": {"screen_recording": True, "accessibility": True},
				"idle_seconds": 420 if name == "Ananya Iyer" else rng.randint(0, 40),
				"current": {"app": app[0], "domain": app[1], "title": app[2]},
				"tracking": wd.status == "Working",
			},
			IP,
			at=current,
		)
		frappe.db.commit()
		print("refreshed:", name)


def make_today(confirm: int = 0):
	"""Add today's demo day (live states) for the demo team, a computer waiting for approval and the
	0.2 options (multi-use Tea break, default shift). For screenshots and demos; developer sites only."""
	if not (frappe.conf.developer_mode and int(confirm)):
		frappe.throw("Demo data is only for developer sites. Pass confirm=1.")
	rng = random.Random()
	today = now().date()
	jobs.auto_check_out()  # close earlier days left open (the scheduler doesn't run on dev sites)
	frappe.db.commit()
	frappe.db.set_value("mDesk Break Type", "Tea", {"allow_multiple": 1, "max_minutes": 30})
	frappe.db.set_single_value("mDesk Settings", "default_shift", SHIFT)
	frappe.clear_document_cache("mDesk Settings", "mDesk Settings")
	modes = {
		"Priya Sharma": "working",
		"Arjun Mehta": "working",
		"Neha Kapoor": "late",
		"Rahul Verma": "break",
		"Ananya Iyer": "working",
		"Vikram Singh": "offline",
		"Sara Thomas": "absent",
		"Karan Patel": "working",
	}
	for name, _dept, profile, *_rest in PEOPLE:
		emp = frappe.db.get_value("Employee", {"employee_name": name}, "name")
		if not emp or frappe.db.exists("mDesk Work Day", {"employee": emp, "date": today}):
			continue
		dev = frappe.db.get_value("mDesk Device", {"employee": emp, "status": "Approved"}, "name")
		if not dev:
			continue
		device = frappe._dict(frappe.db.get_value("mDesk Device", dev, devices.DEVICE_FIELDS, as_dict=True))
		_simulate_day(device, emp, name, profile, today, rng, today_mode=modes[name], screenshots_on=True)
		frappe.db.commit()
		print("today:", name)

	sara = frappe.db.get_value("Employee", {"employee_name": "Sara Thomas"}, "name")
	if sara and not frappe.db.exists("mDesk Device", {"employee": sara, "status": "Pending Approval"}):
		out = devices.create_device(sara, "Personal")
		devices.enroll(
			{
				"code": out["code"],
				"hostname": "sara-home-pc",
				"os": "windows",
				"os_version": "Windows 11 Home",
				"agent_version": "0.2.0",
			},
			"192.168.1.20",
		)
	_demo_leave("Sara Thomas", "Approved", 1)
	_demo_leave("Rohan Das", "Open", 0)
	frappe.db.commit()
	refresh_live(confirm=1)


def _demo_leave(employee_name: str, status: str, docstatus: int):
	"""A Leave Application covering today (demo only: skips leave allocation checks)."""
	emp = frappe.db.get_value("Employee", {"employee_name": employee_name}, "name")
	day = now().date()
	if not emp or frappe.db.exists(
		"Leave Application", {"employee": emp, "from_date": ("<=", day), "to_date": (">=", day)}
	):
		return
	leave_type = "Casual Leave" if status == "Approved" else "Sick Leave"
	if not frappe.db.exists("Leave Type", leave_type):
		return
	doc = frappe.get_doc(
		{
			"doctype": "Leave Application",
			"employee": emp,
			"employee_name": employee_name,
			"leave_type": leave_type,
			"from_date": day,
			"to_date": add_days(day, 1),
			"status": status,
			"posting_date": day,
			"company": frappe.db.get_value("Employee", emp, "company"),
			"description": "Demo leave",
		}
	)
	doc.name = f"HR-LAP-DEMO-{emp}"
	doc.docstatus = docstatus
	doc.db_insert()
