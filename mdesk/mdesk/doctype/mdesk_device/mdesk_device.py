# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from mdesk.utils import is_admin


class mDeskDevice(Document):
	def validate(self):
		if not self.is_new() and self.has_value_changed("status") and not self.flags.mdesk_action:
			frappe.throw(_("Use the Approve / Block buttons to change a device's status."))
		if self.is_new():
			self.status = "Waiting for Agent"

	def _set_status(self, status: str):
		if not is_admin():
			frappe.throw(_("Only mDesk admins can do this."), frappe.PermissionError)
		self.flags.mdesk_action = True
		try:
			self.status = status
			self.save()
		finally:
			self.flags.mdesk_action = False

	@frappe.whitelist(methods=["POST"])
	def approve(self):
		if self.status not in ("Pending Approval", "Blocked"):
			frappe.throw(_("Only a device that has enrolled can be approved."))
		self._set_status("Approved")

	@frappe.whitelist(methods=["POST"])
	def block(self):
		self._set_status("Blocked")

	@frappe.whitelist(methods=["POST"])
	def new_enrollment_code(self) -> dict:
		"""Issue a code for (re-)installing the agent. The current agent stops working."""
		from mdesk.services.access import my_employee
		from mdesk.services.devices import new_code

		if not (is_admin() or my_employee() == self.employee):
			frappe.throw(_("Not permitted"), frappe.PermissionError)
		return new_code(self.name)
