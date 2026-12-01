"""Custom fields mDesk adds to Frappe HR DocTypes. Applied on install and every migrate."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

INHERIT = "Use Global Setting"
YES_NO = f"{INHERIT}\nYes\nNo"


def get_custom_fields() -> dict:
	return {
		"Employee": [
			{
				"fieldname": "mdesk_tab",
				"fieldtype": "Tab Break",
				"label": "mDesk",
				"insert_after": "old_parent",
			},
			{
				"fieldname": "mdesk_enabled",
				"fieldtype": "Check",
				"label": "Monitor with mDesk",
				"default": "1",
				"insert_after": "mdesk_tab",
			},
			{
				"fieldname": "mdesk_tracking_mode",
				"fieldtype": "Select",
				"label": "Tracking window",
				"options": f"{INHERIT}\nCheck-in to Check-out\nShift Hours\nAlways",
				"default": INHERIT,
				"insert_after": "mdesk_enabled",
				"description": "Personal devices always use Check-in to Check-out.",
			},
			{
				"fieldname": "mdesk_pause_on_breaks",
				"fieldtype": "Select",
				"label": "Pause tracking during breaks",
				"options": YES_NO,
				"default": INHERIT,
				"insert_after": "mdesk_tracking_mode",
			},
			{
				"fieldname": "mdesk_column_1",
				"fieldtype": "Column Break",
				"insert_after": "mdesk_pause_on_breaks",
			},
			{
				"fieldname": "mdesk_screenshots",
				"fieldtype": "Select",
				"label": "Screenshots",
				"options": f"{INHERIT}\nCustom Interval\nOff",
				"default": INHERIT,
				"insert_after": "mdesk_column_1",
			},
			{
				"fieldname": "mdesk_screenshot_interval",
				"fieldtype": "Int",
				"label": "Screenshot every (minutes)",
				"depends_on": "eval:doc.mdesk_screenshots=='Custom Interval'",
				"mandatory_depends_on": "eval:doc.mdesk_screenshots=='Custom Interval'",
				"insert_after": "mdesk_screenshots",
			},
			{
				"fieldname": "mdesk_self_view_section",
				"fieldtype": "Section Break",
				"label": "Employee self view",
				"insert_after": "mdesk_screenshot_interval",
			},
			{
				"fieldname": "mdesk_see_timeline",
				"fieldtype": "Select",
				"label": "Can see own timeline",
				"options": YES_NO,
				"default": INHERIT,
				"insert_after": "mdesk_self_view_section",
			},
			{
				"fieldname": "mdesk_column_2",
				"fieldtype": "Column Break",
				"insert_after": "mdesk_see_timeline",
			},
			{
				"fieldname": "mdesk_see_screenshots",
				"fieldtype": "Select",
				"label": "Can see own screenshots",
				"options": YES_NO,
				"default": INHERIT,
				"insert_after": "mdesk_column_2",
			},
			{
				"fieldname": "mdesk_network_section",
				"fieldtype": "Section Break",
				"label": "Check-in networks",
				"insert_after": "mdesk_see_screenshots",
			},
			{
				"fieldname": "mdesk_network_mode",
				"fieldtype": "Select",
				"label": "Allowed networks",
				"options": f"{INHERIT}\nOffice Networks\nSelected Networks\nAnywhere",
				"default": INHERIT,
				"insert_after": "mdesk_network_section",
			},
			{
				"fieldname": "mdesk_networks",
				"fieldtype": "Table MultiSelect",
				"label": "Networks",
				"options": "mDesk Employee Network",
				"depends_on": "eval:doc.mdesk_network_mode=='Selected Networks'",
				"insert_after": "mdesk_network_mode",
			},
		],
		"Employee Checkin": [
			{
				"fieldname": "mdesk_work_day",
				"fieldtype": "Link",
				"label": "mDesk work day",
				"options": "mDesk Work Day",
				"read_only": 1,
				"insert_after": "device_id",
			},
			{
				"fieldname": "mdesk_action",
				"fieldtype": "Data",
				"label": "mDesk action",
				"read_only": 1,
				"insert_after": "mdesk_work_day",
			},
		],
		"Shift Type": [
			{
				"fieldname": "mdesk_breaks_section",
				"fieldtype": "Section Break",
				"label": "mDesk breaks",
				"insert_after": "overtime_type",
				"description": "Breaks allowed in this shift. Leave empty to allow every enabled mDesk Break Type.",
			},
			{
				"fieldname": "mdesk_breaks",
				"fieldtype": "Table",
				"label": "Breaks",
				"options": "mDesk Shift Break",
				"insert_after": "mdesk_breaks_section",
			},
		],
	}


def apply():
	create_custom_fields(get_custom_fields(), ignore_validate=True, update=True)
