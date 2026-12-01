# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from mdesk.utils import is_admin


class mDeskWorkDay(Document):
	def validate(self):
		if not self.is_new() and self.has_value_changed("status") and not self.flags.mdesk_action:
			frappe.throw(_("A work day's status changes only through check-in, breaks and check-out."))

	@frappe.whitelist(methods=["POST"])
	def recalculate(self):
		if not is_admin():
			frappe.throw(_("Only mDesk admins can do this."), frappe.PermissionError)
		from mdesk.services.workday import recompute

		return recompute(self.name)
