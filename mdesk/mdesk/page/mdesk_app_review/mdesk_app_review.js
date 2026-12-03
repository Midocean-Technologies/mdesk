// App Review: apps and websites the team used that have no category yet.

frappe.pages["mdesk-app-review"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("App Review"),
		single_column: true,
	});
	new MDeskAppReview(page);
};

class MDeskAppReview {
	constructor(page) {
		this.page = page;
		this.selected = new Set();
		this.$body = $(`<div class="mdesk-page">
			<p class="mdesk-muted">${__(
				"Apps and websites your team used that have no category yet, most used first. Choose a category: it applies to everyone, or only to the department you pick above."
			)}</p>
			<div class="mdesk-bulk"></div>
			<div class="mdesk-card mdesk-suggestions"></div>
			<div class="mdesk-section-title">${__("Recently reviewed")}</div>
			<div class="mdesk-card mdesk-reviewed"></div>
		</div>`).appendTo(page.main);
		this.days = page.add_field({
			fieldname: "days",
			label: __("Usage in the last"),
			fieldtype: "Select",
			options: [
				{ value: "7", label: __("7 days") },
				{ value: "30", label: __("30 days") },
			],
			default: "7",
			change: () => this.load(),
		});
		this.department = page.add_field({
			fieldname: "department",
			label: __("Only for department"),
			fieldtype: "Link",
			options: "Department",
		});
		page.set_secondary_action(__("All rules"), () => frappe.set_route("List", "mDesk App Rule"));
		this.load();
	}

	load() {
		frappe
			.call({ method: "mdesk.api.desk.app_suggestions", args: { days: this.days.get_value() || 7 }, freeze: true })
			.then((r) => {
				this.data = r.message;
				this.selected.clear();
				this.render();
			});
	}

	classify(names, category) {
		const department = this.department.get_value() || null;
		frappe
			.call({
				method: "mdesk.api.desk.classify_apps",
				args: { names, category, department },
				freeze: true,
			})
			.then((r) => {
				frappe.show_alert({
					message: department
						? __("{0} set to {1} for {2}", [r.message, __(category), department])
						: __("{0} set to {1}", [r.message, __(category)]),
					indicator: "green",
				});
				this.load();
			});
	}

	buttons(attr) {
		return `<div class="btn-group">
			<button class="btn btn-xs btn-default mdesk-c-productive" ${attr} data-c="Productive">${__("Productive")}</button>
			<button class="btn btn-xs btn-default mdesk-c-unproductive" ${attr} data-c="Unproductive">${__("Unproductive")}</button>
			<button class="btn btn-xs btn-default" ${attr} data-c="Neutral">${__("Neutral")}</button>
		</div>`;
	}

	render() {
		const esc = mdesk.esc;
		const rows = this.data.suggestions;
		const max = Math.max(1, ...rows.map((r) => r.active_seconds || 0));
		const $s = this.$body.find(".mdesk-suggestions").empty();
		if (!rows.length) {
			$s.html(`<div class="mdesk-empty"><div class="big">${__("Nothing to review")}</div>
				<div>${__("Every app and website your team used has a category.")}</div></div>`);
		} else {
			const body = rows
				.map((r) => {
					const dept = (r.department_rules || [])
						.map((d) => `<span class="mdesk-cat mdesk-cat-${esc(d.category.toLowerCase())}">${esc(d.department)}: ${esc(__(d.category))}</span>`)
						.join(" ");
					return `<tr data-name="${esc(r.name)}">
					<td style="width:28px"><input type="checkbox" class="pick" ${this.selected.has(r.name) ? "checked" : ""}></td>
					<td style="max-width:280px">
						<div class="ellipsis"><b>${esc(r.pattern)}</b>
						<span class="mdesk-muted small">${r.rule_type === "Website" ? __("website") : __("app")}</span></div>
						${r.sample_title ? `<div class="mdesk-muted small ellipsis">${esc(r.sample_title)}</div>` : ""}
						${dept ? `<div style="margin-top:4px">${dept}</div>` : ""}
					</td>
					<td style="width:22%"><div class="bar" style="width:${(100 * (r.active_seconds || 0)) / max}%"></div>
						<div class="mdesk-muted small">${mdesk.fmt.dur(r.active_seconds)} · ${r.people === 1 ? __("1 person") : __("{0} people", [r.people])}</div></td>
					<td class="mdesk-muted small" style="white-space:nowrap">${r.first_seen ? moment(r.first_seen).format("D MMM") : ""}
						${r.first_seen_by ? `<div>${esc(r.first_seen_by)}</div>` : ""}</td>
					<td class="text-right">${this.buttons(`data-one="${esc(r.name)}"`)}</td>
				</tr>`;
				})
				.join("");
			$s.html(`<table class="mdesk-table"><thead><tr><th></th><th>${__("App / website")}</th>
				<th>${__("Used (last {0} days)", [this.data.days])}</th><th>${__("First seen")}</th>
				<th class="text-right">${__("Category")}</th></tr></thead><tbody>${body}</tbody></table>`);
			$s.find("button[data-one]").on("click", (e) => {
				const $b = $(e.currentTarget);
				this.classify([$b.data("one")], $b.data("c"));
			});
			$s.find(".pick").on("change", (e) => {
				const name = $(e.currentTarget).closest("tr").data("name");
				e.currentTarget.checked ? this.selected.add(name) : this.selected.delete(name);
				this.render_bulk();
			});
		}
		this.render_bulk();
		this.render_reviewed();
	}

	render_bulk() {
		const $bar = this.$body.find(".mdesk-bulk").empty();
		if (!this.selected.size) return;
		const $b = $(`<div class="mdesk-bulkbar"><b>${__("{0} selected", [this.selected.size])}</b>
			${this.buttons("data-bulk=1")}
			<button class="btn btn-link btn-xs mdesk-clear">${__("Clear")}</button></div>`).appendTo($bar);
		$b.find("button[data-bulk]").on("click", (e) => this.classify([...this.selected], $(e.currentTarget).data("c")));
		$b.find(".mdesk-clear").on("click", () => {
			this.selected.clear();
			this.render();
		});
	}

	render_reviewed() {
		const esc = mdesk.esc;
		const rows = this.data.reviewed || [];
		const $r = this.$body.find(".mdesk-reviewed");
		if (!rows.length) {
			$r.html(`<div class="mdesk-muted small">${__("Nothing reviewed yet.")}</div>`);
			return;
		}
		const scope = (r) =>
			r.applies_to === "Department" ? esc(r.department) : r.applies_to === "Employee" ? esc(r.employee) : __("Everyone");
		$r.html(`<table class="mdesk-table"><thead><tr><th>${__("App / website")}</th><th>${__("Category")}</th>
			<th>${__("Applies to")}</th><th>${__("Reviewed")}</th></tr></thead><tbody>${rows
				.map(
					(r) => `<tr>
				<td><a href="/desk/mdesk-app-rule/${encodeURIComponent(r.name)}">${esc(r.pattern)}</a></td>
				<td>${mdesk.category_pill(r.category)}</td><td>${scope(r)}</td>
				<td class="mdesk-muted small">${esc(r.reviewed_by || "")} · ${mdesk.fmt.ago(r.reviewed_on)}</td></tr>`
				)
				.join("")}</tbody></table>`);
	}
}
