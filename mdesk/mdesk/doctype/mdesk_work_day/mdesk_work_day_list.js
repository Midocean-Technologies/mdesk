frappe.listview_settings["mDesk Work Day"] = {
	add_fields: ["status", "late_entry", "early_exit", "break_overrun"],
	get_indicator(doc) {
		const colors = { Working: "green", "On Break": "blue", "Checked Out": "gray", "Not Checked In": "orange" };
		return [__(doc.status), colors[doc.status] || "gray", `status,=,${doc.status}`];
	},
};
