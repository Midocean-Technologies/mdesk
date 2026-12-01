frappe.listview_settings["mDesk Device"] = {
	get_indicator(doc) {
		const colors = { Approved: "green", "Pending Approval": "orange", Blocked: "red", "Waiting for Agent": "gray" };
		return [__(doc.status), colors[doc.status] || "gray", `status,=,${doc.status}`];
	},
	onload(listview) {
		listview.page.add_inner_button(__("Connect a computer"), () => {
			const d = new frappe.ui.Dialog({
				title: __("Connect a computer"),
				fields: [
					{ fieldname: "employee", fieldtype: "Link", options: "Employee", label: __("Employee"), reqd: 1 },
					{ fieldname: "ownership", fieldtype: "Select", label: __("Ownership"), options: ["Company", "Personal"], default: "Company" },
				],
				primary_action_label: __("Create code"),
				primary_action(v) {
					frappe.call({ method: "mdesk.api.desk.create_enrollment_code", args: v, freeze: true }).then((r) => {
						d.hide();
						mdesk.show_code(r.message);
						listview.refresh();
					});
				},
			});
			d.show();
		});
	},
};
