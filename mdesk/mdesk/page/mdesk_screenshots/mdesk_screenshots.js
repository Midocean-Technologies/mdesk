// Screenshots: browse, keep and delete screenshots.

frappe.pages["mdesk-screenshots"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Screenshots"),
		single_column: true,
	});
	new MDeskScreenshots(page);
};

class MDeskScreenshots {
	constructor(page) {
		this.page = page;
		this.items = [];
		this.selected = new Set();
		this.page_length = 60;
		this.$body = $(`<div class="mdesk-page">
			<div class="mdesk-note mdesk-muted small" style="margin-bottom:12px"></div>
			<div class="mdesk-bulk"></div>
			<div class="mdesk-list"></div>
			<div class="text-center" style="margin-top:16px"><button class="btn btn-default btn-sm mdesk-more" hidden>${__("Load more")}</button></div>
		</div>`).appendTo(page.main);
		this.$body.find(".mdesk-more").on("click", () => this.load(true));

		const field = (opts) => page.add_field({ ...opts, change: () => this.load() });
		this.employee = field({ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" });
		this.date = field({ fieldname: "date", label: __("Date"), fieldtype: "Date", default: frappe.datetime.get_today() });
		this.department = field({ fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department" });
		this.kept = field({ fieldname: "kept_only", label: __("Kept only"), fieldtype: "Check" });
		this.load();
	}

	args(start) {
		return {
			employee: this.employee.get_value() || null,
			date: this.date.get_value() || null,
			department: this.department.get_value() || null,
			kept_only: this.kept.get_value() ? 1 : 0,
			start,
			page_length: this.page_length,
		};
	}

	load(more) {
		const start = more ? this.items.length : 0;
		frappe.call({ method: "mdesk.api.desk.screenshot_list", args: this.args(start), freeze: !more }).then((r) => {
			const out = r.message;
			this.can_manage = out.can_manage;
			this.items = more ? this.items.concat(out.screenshots) : out.screenshots;
			if (!more) this.selected.clear();
			this.$body.find(".mdesk-more").prop("hidden", out.screenshots.length < this.page_length);
			const settings = this.can_manage
				? ` <a href="/desk/mdesk-settings">${__("Change")}</a>`
				: "";
			this.$body.find(".mdesk-note").html(
				__("Screenshots are kept for {0} days, then deleted automatically unless marked Keep.", [out.retention_days]) + settings
			);
			this.render();
		});
	}

	render() {
		const esc = mdesk.esc;
		const $list = this.$body.find(".mdesk-list").empty();
		this.render_bulk();
		if (!this.items.length) {
			$list.html(`<div class="mdesk-card mdesk-empty"><div class="big">${__("No screenshots")}</div>
				<div>${__("Try another date or employee.")}</div></div>`);
			return;
		}
		const groups = {};
		this.items.forEach((s, i) => {
			const key = `${s.date}|${s.employee}`;
			(groups[key] = groups[key] || { s, rows: [] }).rows.push(i);
		});
		for (const key of Object.keys(groups)) {
			const g = groups[key];
			const $title = $(`<div class="mdesk-group-title">${esc(g.s.employee_name)}
				<span class="mdesk-muted">${moment(g.s.date).format("ddd D MMM")} · ${g.rows.length}</span>
				<a class="small mdesk-open-day" style="margin-left:auto">${__("Open day")} →</a></div>`);
			$title.find(".mdesk-open-day").on("click", () => frappe.set_route("mdesk-day", { employee: g.s.employee, date: g.s.date }));
			$list.append($title);
			const $grid = $(`<div class="mdesk-shots"></div>`).appendTo($list);
			for (const i of g.rows) {
				const s = this.items[i];
				const picked = this.selected.has(s.name);
				const $s = $(`<div class="mdesk-shot ${picked ? "selected" : ""}">
					${this.can_manage ? `<input type="checkbox" class="pick" ${picked ? "checked" : ""}>` : ""}
					<img src="${esc(s.thumbnail)}" alt="" loading="lazy">
					<span class="act">${mdesk.fmt.pct(s.activity_pct)}</span>
					${s.keep ? `<span class="kept">${__("Kept")}</span>` : ""}
					<div class="meta"><b>${esc(s.domain || s.app || "")}</b><span>${mdesk.fmt.time(s.taken_at)}</span></div>
				</div>`);
				$s.find(".pick").on("click", (e) => {
					e.stopPropagation();
					picked ? this.selected.delete(s.name) : this.selected.add(s.name);
					this.render();
				});
				$s.on("click", () =>
					mdesk.show_screenshots(this.items, i, { can_manage: this.can_manage, on_change: () => this.load() })
				);
				$grid.append($s);
			}
		}
	}

	render_bulk() {
		const $bar = this.$body.find(".mdesk-bulk").empty();
		if (!this.can_manage || !this.selected.size) return;
		const names = [...this.selected];
		const $b = $(`<div class="mdesk-bulkbar"><b>${__("{0} selected", [names.length])}</b>
			<button class="btn btn-default btn-xs" data-a="keep">${__("Keep")}</button>
			<button class="btn btn-default btn-xs" data-a="unkeep">${__("Don't keep")}</button>
			<button class="btn btn-danger btn-xs" data-a="delete">${__("Delete")}</button>
			<button class="btn btn-link btn-xs" data-a="clear">${__("Clear")}</button></div>`).appendTo($bar);
		$b.find("button").on("click", (e) => {
			const a = $(e.currentTarget).data("a");
			if (a === "clear") {
				this.selected.clear();
				return this.render();
			}
			if (a === "delete") {
				return frappe.confirm(__("Delete {0} screenshots permanently?", [names.length]), () =>
					frappe.call("mdesk.api.desk.delete_screenshots", { names }).then(() => this.load())
				);
			}
			frappe.call("mdesk.api.desk.set_keep", { names, keep: a === "keep" ? 1 : 0 }).then(() => this.load());
		});
	}
}
