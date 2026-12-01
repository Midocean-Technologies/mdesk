# Copyright (c) 2026, Midocean and Contributors
# See license.txt

# import frappe
from frappe.tests import IntegrationTestCase

# On IntegrationTestCase, the doctype test records and all
# link-field test record dependencies are recursively loaded
# Use these module variables to add/remove to/from that list
EXTRA_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]
# mDesk tests create their own records (mdesk/tests/utils.py); ERPNext test records need a
# fully set-up company we do not create.
IGNORE_TEST_RECORD_DEPENDENCIES = ["Employee", "Department", "Company", "Shift Type", "User", "File"]


class IntegrationTestmDeskOfficeNetwork(IntegrationTestCase):
	"""
	Integration tests for mDeskOfficeNetwork.
	Use this class for testing interactions between multiple components.
	"""

	pass
