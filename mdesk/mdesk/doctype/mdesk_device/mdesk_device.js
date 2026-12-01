// Copyright (c) 2026, Midocean and contributors
// For license information, please see license.txt

frappe.ui.form.on("mDesk Device", {
	refresh(frm) {
		if (frm.is_new()) return;
		const admin = frappe.user.has_role(["System Manager", "mDesk Admin"]);
		const call = (method, msg) =>
			frm.call({ method, doc: frm.doc, freeze: true }).then((r) => {
				frm.reload_doc();
				if (msg) frappe.show_alert({ message: msg, indicator: "green" });
				return r;
			});
		if (admin && ["Pending Approval", "Blocked"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Approve"), () => call("approve", __("Device approved")));
			frm.change_custom_button_type(__("Approve"), null, "primary");
		}
		if (admin && frm.doc.status !== "Blocked") {
			frm.add_custom_button(__("Block"), () =>
				frappe.confirm(__("Block this computer? Its agent stops working at once."), () =>
					call("block", __("Device blocked"))
				)
			);
		}
		frm.add_custom_button(
			frm.doc.status === "Waiting for Agent" ? __("Create enrolment code") : __("Re-install (new code)"),
			() => {
				const go = () =>
					frm.call({ method: "new_enrollment_code", doc: frm.doc, freeze: true }).then((r) => {
						mdesk.show_code({ ...r.message, server_url: frappe.urllib.get_base_url() });
						frm.reload_doc();
					});
				frm.doc.status === "Waiting for Agent"
					? go()
					: frappe.confirm(__("The agent on this computer stops working until it is enrolled again. Continue?"), go);
			}
		);
		if (frm.doc.status === "Pending Approval") {
			frm.dashboard.set_headline(__("This computer enrolled and is waiting for approval."), "orange");
		}
		if (frm.doc.status === "Approved" && !frm.doc.monitoring_ok && frm.doc.monitoring_issues) {
			frm.dashboard.set_headline(__("Monitoring problem: {0}", [frm.doc.monitoring_issues]), "red");
		}
	},
});
