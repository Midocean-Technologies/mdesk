# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class mDeskSettings(Document):
	def validate(self):
		for field in (
			"idle_threshold_minutes",
			"screenshot_interval_minutes",
			"offline_alert_minutes",
			"auto_check_out_offline_minutes",
		):
			if cint(self.get(field)) < 0:
				frappe.throw(_("{0} can't be negative").format(self.meta.get_label(field)))
		if cint(self.idle_threshold_minutes) < 1:
			self.idle_threshold_minutes = 1
		if cint(self.screenshot_retention_days) < 1:
			frappe.throw(_("Keep screenshots for at least 1 day"))
		if cint(self.activity_retention_days) < 7:
			frappe.throw(_("Keep activity details for at least 7 days"))
