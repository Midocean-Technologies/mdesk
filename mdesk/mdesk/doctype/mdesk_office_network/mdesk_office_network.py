# Copyright (c) 2026, Midocean and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from mdesk.services.network import parse_ranges


class mDeskOfficeNetwork(Document):
	def validate(self):
		ranges = parse_ranges(self.ip_ranges)
		if not ranges:
			frappe.throw(_("Add at least one IP address or range"))
		self.ip_ranges = "\n".join(str(r) if r.num_addresses > 1 else str(r.network_address) for r in ranges)
