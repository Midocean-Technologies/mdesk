frappe.listview_settings["mDesk Agent Event"] = {
	get_indicator(doc) {
		const colors = { Alert: "red", Warning: "orange", Info: "gray" };
		return [__(doc.severity), colors[doc.severity] || "gray", `severity,=,${doc.severity}`];
	},
};
