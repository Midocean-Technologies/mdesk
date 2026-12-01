# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_time


class mDeskBreakType(Document):
	def validate(self):
		if cint(self.max_minutes) <= 0:
			frappe.throw(_("Max minutes must be more than 0"))
		if cint(self.times_per_day) < 1:
			self.times_per_day = 1
		if self.window_start and self.window_end and get_time(self.window_start) >= get_time(self.window_end):
			frappe.throw(_("'Allowed from' must be before 'Allowed until'"))
