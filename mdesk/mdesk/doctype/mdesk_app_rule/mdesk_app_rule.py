# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class mDeskAppRule(Document):
	def validate(self):
		from mdesk.services.activity import normalize_domain

		self.pattern = (self.pattern or "").strip()
		if self.rule_type == "Website":
			domain = normalize_domain(self.pattern)
			if not domain:
				frappe.throw(_("Enter a website domain such as youtube.com"))
			self.pattern = domain
		if self.applies_to != "Department":
			self.department = None
		if self.applies_to != "Employee":
			self.employee = None
		duplicate = frappe.db.exists(
			"mDesk App Rule",
			{
				"name": ("!=", self.name),
				"rule_type": self.rule_type,
				"pattern": self.pattern,
				"applies_to": self.applies_to,
				"department": self.department,
				"employee": self.employee,
			},
		)
		if duplicate:
			frappe.throw(
				_("A rule for {0} with the same scope already exists: {1}").format(self.pattern, duplicate)
			)
		if self.category != "Uncategorised" and (self.is_new() or self.has_value_changed("category")):
			self.reviewed_by = frappe.session.user
			self.reviewed_on = frappe.utils.now_datetime()

	def on_update(self):
		from mdesk.services.activity import clear_rules_cache

		clear_rules_cache()
		if self.flags.skip_reclassify:
			return
		if self.is_new() or self.has_value_changed("category") or self.has_value_changed("enabled"):
			self._reclassify()

	def on_trash(self):
		from mdesk.services.activity import clear_rules_cache

		clear_rules_cache()
		self._reclassify()

	def _reclassify(self):
		frappe.enqueue(
			"mdesk.services.activity.reclassify",
			rule_type=self.rule_type,
			pattern=self.pattern,
			enqueue_after_commit=True,
			now=frappe.flags.in_test,
		)
