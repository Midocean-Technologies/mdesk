// Copyright (c) 2026, Midocean and contributors
// For license information, please see license.txt

frappe.ui.form.on("mDesk Work Day", {
	refresh(frm) {
		frm.add_custom_button(__("Open Day View"), () =>
			frappe.set_route("mdesk-day", { employee: frm.doc.employee, date: frm.doc.date })
		);
		if (frappe.user.has_role(["System Manager", "mDesk Admin"])) {
			frm.add_custom_button(__("Recalculate"), () =>
				frm.call({ method: "recalculate", doc: frm.doc, freeze: true }).then(() => frm.reload_doc())
			);
		}
	},
});
