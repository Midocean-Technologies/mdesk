// Copyright (c) 2026, Midocean and contributors
// For license information, please see license.txt

frappe.ui.form.on("mDesk Office Network", {
	refresh(frm) {
		frm.add_custom_button(__("Add my current IP"), () => {
			frappe.call("mdesk.api.desk.my_ip").then((r) => {
				const ip = r.message;
				if (!ip) return;
				const lines = (frm.doc.ip_ranges || "").split("\n").map((l) => l.trim()).filter(Boolean);
				if (lines.includes(ip)) {
					frappe.show_alert({ message: __("{0} is already in the list", [ip]), indicator: "blue" });
					return;
				}
				frm.set_value("ip_ranges", lines.concat(ip).join("\n"));
				frappe.show_alert({
					message: __("Added {0}. This is your public IP as the server sees it.", [ip]),
					indicator: "green",
				});
			});
		});
	},
});
