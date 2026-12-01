frappe.listview_settings["mDesk App Rule"] = {
	get_indicator(doc) {
		const colors = { Productive: "green", Unproductive: "red", Neutral: "gray", Uncategorised: "orange" };
		return [__(doc.category), colors[doc.category] || "gray", `category,=,${doc.category}`];
	},
};
