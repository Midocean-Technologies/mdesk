"""Activity segments from the agent: where they belong, how they're classified, and storage."""

import re
from datetime import timedelta

import frappe
from frappe.utils import cint, get_datetime

from mdesk.exceptions import AgentError
from mdesk.services import workday
from mdesk.services.settings import effective
from mdesk.utils import TRACK_CHECKIN, from_epoch, now

RULES_CACHE_KEY = "mdesk:app_rules"
MAX_SEGMENTS = 500
MAX_SEGMENT_SECONDS = 120
_DOMAIN_RE = re.compile(r"^[a-z0-9.-]{1,253}$")
_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def normalize_domain(value: str | None) -> str:
	value = (value or "").strip().lower()
	value = re.sub(r"^[a-z]+://", "", value).split("/", 1)[0].split(":", 1)[0]
	if value.startswith("www."):
		value = value[4:]
	return value if _DOMAIN_RE.match(value) and "." in value else ""


def valid_id(value) -> bool:
	return isinstance(value, str) and bool(_ID_RE.match(value))


# --------------------------------------------------------------------------- rules


def get_rules() -> list[dict]:
	def load():
		return frappe.get_all(
			"mDesk App Rule",
			filters={"enabled": 1},
			fields=["name", "rule_type", "pattern", "category", "applies_to", "department", "employee"],
		)

	return frappe.cache.get_value(RULES_CACHE_KEY, load)


def clear_rules_cache():
	frappe.cache.delete_value(RULES_CACHE_KEY)


class RuleMatcher:
	"""Finds the category for an app/domain. Employee rules beat department rules beat everyone
	rules; for websites the most specific domain wins. Unknown apps and domains are added as
	*Uncategorised* rules so an admin can classify them once."""

	def __init__(self, employee: str, department: str | None):
		self.employee = employee
		self.department = department
		self.rules = get_rules()
		self._created = False

	def _scope_rank(self, rule) -> int:
		if rule.applies_to == "Employee":
			return 3 if rule.employee == self.employee else -1
		if rule.applies_to == "Department":
			return 2 if self.department and rule.department == self.department else -1
		return 1

	def _best(self, rule_type: str, value: str):
		best, best_key = None, None
		for rule in self.rules:
			if rule.rule_type != rule_type:
				continue
			pattern = (rule.pattern or "").strip().lower()
			if rule_type == "Website":
				pattern = normalize_domain(pattern) or pattern
				if not (value == pattern or value.endswith("." + pattern)):
					continue
			elif value != pattern:
				continue
			rank = self._scope_rank(rule)
			if rank < 0:
				continue
			key = (rank, len(pattern))
			if best_key is None or key > best_key:
				best, best_key = rule, key
		return best

	def category(self, app: str, domain: str) -> str:
		if domain:
			rule = self._best("Website", domain)
			if rule:
				return rule.category
			self._learn("Website", domain)
			return "Uncategorised"
		if app:
			rule = self._best("Application", app.strip().lower())
			if rule:
				return rule.category
			self._learn("Application", app.strip())
			return "Uncategorised"
		return "Neutral"

	def _learn(self, rule_type: str, pattern: str):
		pattern = pattern[:140]
		if not pattern:
			return
		exists = frappe.db.exists(
			"mDesk App Rule", {"rule_type": rule_type, "pattern": pattern, "applies_to": "Everyone"}
		)
		if exists:
			return
		doc = frappe.get_doc(
			{
				"doctype": "mDesk App Rule",
				"rule_type": rule_type,
				"pattern": pattern,
				"category": "Uncategorised",
				"applies_to": "Everyone",
				"auto_created": 1,
				"first_seen": now(),
				"first_seen_by": self.employee,
			}
		)
		doc.flags.skip_reclassify = True
		doc.insert(ignore_permissions=True)
		self.rules.append(
			frappe._dict(
				name=doc.name,
				rule_type=rule_type,
				pattern=pattern,
				category="Uncategorised",
				applies_to="Everyone",
				department=None,
				employee=None,
			)
		)


# --------------------------------------------------------------------------- placement


class Locator:
	"""Finds the work day for a moment in time and whether it is inside work time."""

	def __init__(self, employee: str):
		self.employee = employee
		self._days = {}

	def _candidates(self, at):
		key = at.date()
		if key not in self._days:
			self._days[key] = [
				frappe.get_doc("mDesk Work Day", n)
				for n in frappe.get_all(
					"mDesk Work Day",
					filters={
						"employee": self.employee,
						"date": ("between", [key - timedelta(days=1), key]),
						"check_in": ("is", "set"),
					},
					order_by="check_in desc",
					pluck="name",
				)
			]
		return self._days[key]

	def locate(self, at, current=None) -> tuple[str, bool]:
		"""Returns (work_day_name, outside_work)."""
		current = current or now()
		for wd in self._candidates(at):
			start = get_datetime(wd.check_in)
			end = get_datetime(wd.check_out) if wd.check_out else current
			if start <= at <= end:
				for b in wd.breaks:
					b_end = get_datetime(b.end) if b.end else current
					if get_datetime(b.start) <= at <= b_end:
						return wd.name, True
				return wd.name, False
		wd = workday.get_or_create(self.employee, at.date())
		return wd.name, True


# --------------------------------------------------------------------------- ingest


def ingest(device, segments, at=None) -> dict:
	at = at or now()
	if not isinstance(segments, list):
		raise AgentError("bad_request", "segments must be a list")
	if len(segments) > MAX_SEGMENTS:
		raise AgentError("bad_request", f"at most {MAX_SEGMENTS} segments per call")

	eff = effective(device.employee, device)
	ids = [s.get("id") for s in segments if isinstance(s, dict) and valid_id(s.get("id"))]
	existing = set(frappe.get_all("mDesk Activity Log", filters={"name": ("in", ids or [""])}, pluck="name"))
	rules = RuleMatcher(device.employee, eff.department)
	locator = Locator(device.employee)
	rows, touched, skipped = [], set(), 0
	seen = set()

	for seg in segments:
		if not isinstance(seg, dict) or not valid_id(seg.get("id")):
			skipped += 1
			continue
		sid = seg["id"]
		if sid in existing or sid in seen:
			continue
		try:
			start, end = float(seg["start"]), float(seg["end"])
			active, idle = max(0, cint(seg.get("active_seconds"))), max(0, cint(seg.get("idle_seconds")))
		except (KeyError, TypeError, ValueError):
			skipped += 1
			continue
		span = end - start
		if span < 0 or span > MAX_SEGMENT_SECONDS or active + idle > span + 10:
			skipped += 1
			continue
		st, en = from_epoch(start), from_epoch(end)
		if st > at + timedelta(minutes=5):
			skipped += 1
			continue

		# Judge a segment by its midpoint: agent clocks and sample boundaries can put its first
		# second just before check-in or the end of a break.
		work_day_name, outside = locator.locate(from_epoch((start + end) / 2), at)
		if outside and eff.tracking_mode == TRACK_CHECKIN:
			# Never keep activity outside work time in check-in mode (privacy; personal devices).
			skipped += 1
			continue
		app = (seg.get("app") or "").strip()[:140]
		title = (seg.get("title") or "").strip()[:255] if eff.capture_titles else ""
		domain = normalize_domain(seg.get("domain")) if eff.capture_domains else ""
		category = rules.category(app, domain)
		seen.add(sid)
		touched.add(work_day_name)
		rows.append(
			(
				sid,
				at,
				at,
				"Administrator",
				"Administrator",
				device.employee,
				device.name,
				work_day_name,
				st.date(),
				st,
				en,
				app,
				title,
				domain,
				active,
				idle,
				category,
				int(outside),
			)
		)

	if rows:
		frappe.db.bulk_insert(
			"mDesk Activity Log",
			fields=[
				"name",
				"creation",
				"modified",
				"owner",
				"modified_by",
				"employee",
				"device",
				"work_day",
				"date",
				"start",
				"end",
				"app",
				"title",
				"domain",
				"active_seconds",
				"idle_seconds",
				"category",
				"outside_work",
			],
			values=rows,
			ignore_duplicates=True,
		)
	for name in touched:
		workday.recompute(name, at)
	return {"accepted": len(rows), "duplicates": len(existing), "skipped": skipped}


# --------------------------------------------------------------------------- reclassify


def reclassify(rule_type: str, pattern: str, days: int = 30):
	"""Re-apply rules to recent activity that matches `pattern` (after a rule changes)."""
	pattern = (pattern or "").strip().lower()
	if not pattern:
		return
	clear_rules_cache()
	log = frappe.qb.DocType("mDesk Activity Log")
	since = now().date() - timedelta(days=days)
	q = frappe.qb.from_(log).select(log.employee, log.app, log.domain).distinct().where(log.date >= since)
	if rule_type == "Website":
		q = q.where((log.domain == pattern) | log.domain.like(f"%.{pattern}"))
	else:
		q = q.where((log.app == pattern) & (log.domain == ""))
	combos = q.run(as_dict=True)
	touched = set()
	matchers = {}
	for row in combos:
		if row.employee not in matchers:
			dept = frappe.db.get_value("Employee", row.employee, "department")
			matchers[row.employee] = RuleMatcher(row.employee, dept)
		category = matchers[row.employee].category(row.app or "", row.domain or "")
		filters = {"employee": row.employee, "app": row.app, "domain": row.domain, "date": (">=", since)}
		frappe.db.set_value("mDesk Activity Log", filters, "category", category, update_modified=False)
		touched.update(frappe.get_all("mDesk Activity Log", filters=filters, pluck="work_day", distinct=True))
	for name in touched:
		if name:
			workday.recompute(name)
