// Day View: one employee's day — attendance, timeline, apps and screenshots.

frappe.pages["mdesk-day"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Day View"),
		single_column: true,
	});
	wrapper.mdesk_day = new MDeskDayView(page, wrapper);
};

frappe.pages["mdesk-day"].on_page_show = function (wrapper) {
	wrapper.mdesk_day && wrapper.mdesk_day.apply_route_options();
};

class MDeskDayView {
	constructor(page, wrapper) {
		this.page = page;
		this.$body = $(`<div class="mdesk-page"></div>`).appendTo(page.main);
		this.employee = page.add_field({
			fieldname: "employee",
			label: __("Employee"),
			fieldtype: "Link",
			options: "Employee",
			change: () => this.refresh(),
		});
		this.date = page.add_field({
			fieldname: "date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			change: () => this.refresh(),
		});
		page.add_inner_button("‹ " + __("Previous day"), () => this.shift_day(-1));
		page.add_inner_button(__("Next day") + " ›", () => this.shift_day(1));
		frappe.call("mdesk.api.desk.me").then((r) => {
			this.me = r.message;
			page.set_secondary_action(__("Connect a computer"), () => mdesk.connect_computer());
			if (!this.apply_route_options() && this.me.employee && !this.employee.get_value()) {
				this.employee.set_value(this.me.employee);
			} else {
				this.refresh();
			}
		});
	}

	apply_route_options() {
		const opts = frappe.route_options;
		if (!opts || !opts.employee) return false;
		frappe.route_options = null;
		this._silent = true;
		if (opts.date) this.date.set_value(opts.date);
		this._silent = false;
		this.employee.set_value(opts.employee);
		return true;
	}

	shift_day(n) {
		const d = this.date.get_value() || frappe.datetime.get_today();
		this.date.set_value(frappe.datetime.add_days(d, n));
	}

	refresh() {
		if (this._silent || !this.me) return;
		const employee = this.employee.get_value();
		if (!employee) {
			this.$body.html(`<div class="mdesk-empty"><div class="big">${__("Pick an employee")}</div>
				<div>${__("Your user is not linked to an employee record.")}</div></div>`);
			return;
		}
		frappe
			.call({
				method: "mdesk.api.desk.day_view",
				args: { employee, date: this.date.get_value() },
				freeze: true,
				error: () => {
					this.$body.html(`<div class="mdesk-empty"><div class="big">${__("Timeline not available")}</div>
					<div>${__("Your admin has turned off this view, or you don't have access to this employee.")}</div></div>`);
				},
			})
			.then((r) => r.message && this.render(r.message));
	}

	render(data) {
		const esc = mdesk.esc;
		const wd = data.work_day;
		this.data = data;
		const status = wd ? wd.status : "Not Checked In";
		const flags = [];
		if (wd) {
			if (wd.late_entry) flags.push(["orange", __("Late")]);
			if (wd.early_exit) flags.push(["orange", __("Early exit")]);
			if (wd.break_overrun) flags.push(["red", __("Long break")]);
			if (wd.auto_checked_out) flags.push(["red", __("Auto check-out")]);
			if (wd.work_from_home) flags.push(["blue", __("Work from home")]);
		}
		const shift = wd && wd.shift_type
			? `${esc(wd.shift_type)} · ${mdesk.fmt.time(wd.shift_start)}–${mdesk.fmt.time(wd.shift_end)}`
			: __("No shift");
		const tile = (label, value, sub) =>
			`<div class="mdesk-tile"><div class="label">${label}</div><div class="value">${value}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
		const active = wd ? wd.active_time : 0;
		const split = (v) => (active ? (100 * (v || 0)) / active : 0);

		let html = `
		<div class="mdesk-card">
			<div class="mdesk-day-head">
				${mdesk.avatar(data.employee_name, data.image)}
				<div><div class="title">${esc(data.employee_name)}</div>
				<div class="mdesk-muted small">${esc(data.department || "")} · ${moment(data.date).format("dddd, D MMMM YYYY")} · ${shift}</div></div>
				${mdesk.pill(status === "Working" ? "Active" : status)}
				<div class="mdesk-flags">${flags.map(([c, t]) => `<span class="indicator-pill ${c}">${t}</span>`).join("")}</div>
			</div>
			<div class="mdesk-tiles">
				${tile(__("Check-in"), wd ? mdesk.fmt.time(wd.check_in) : "—", wd && wd.check_in_ip ? esc(wd.check_in_ip) : "")}
				${tile(__("Check-out"), wd ? mdesk.fmt.time(wd.check_out) : "—", wd && wd.check_out_ip ? esc(wd.check_out_ip) : "")}
				${tile(__("At work"), mdesk.fmt.dur(wd && wd.time_at_work))}
				${tile(__("Active"), mdesk.fmt.dur(active), wd ? __("{0} activity", [mdesk.fmt.pct(wd.activity_pct)]) : "")}
				${tile(__("Idle"), mdesk.fmt.dur(wd && wd.idle_time))}
				${tile(__("Offline"), mdesk.fmt.dur(wd && wd.offline_time))}
				${tile(__("Breaks"), mdesk.fmt.dur(wd && wd.break_time), wd ? __("{0} taken", [(wd.breaks || []).length]) : "")}
				${tile(__("Productivity"), mdesk.fmt.pct(wd && wd.productivity_pct), mdesk.fmt.dur(wd && wd.productive_time) + " " + __("productive"))}
			</div>
			<div class="mdesk-split" title="${__("Productive / unproductive / neutral share of active time")}">
				<span class="mdesk-k-productive" style="width:${split(wd && wd.productive_time)}%"></span>
				<span class="mdesk-k-unproductive" style="width:${split(wd && wd.unproductive_time)}%"></span>
				<span class="mdesk-k-neutral" style="width:${split(wd && wd.neutral_time)}%"></span>
			</div>
		</div>
		<div class="mdesk-section-title">${__("Timeline")}</div>
		<div class="mdesk-card"><div class="mdesk-timeline"></div></div>
		<div class="mdesk-two">
			<div><div class="mdesk-section-title">${__("Apps and websites")}</div><div class="mdesk-card mdesk-apps"></div></div>
			<div><div class="mdesk-section-title">${__("Breaks and alerts")}</div><div class="mdesk-card mdesk-side"></div></div>
		</div>
		<div class="mdesk-section-title">${__("Screenshots")} <span class="mdesk-muted">(${data.screenshots.length})</span></div>
		<div class="mdesk-shots-wrap"></div>`;
		this.$body.html(html);

		mdesk.render_timeline(this.$body.find(".mdesk-timeline"), data);
		this.render_apps(data);
		this.render_side(data);
		this.render_shots(data);
	}

	render_apps(data) {
		const esc = mdesk.esc;
		const $el = this.$body.find(".mdesk-apps");
		if (!data.apps.length) {
			$el.html(`<div class="mdesk-empty">${__("No activity recorded.")}</div>`);
			return;
		}
		const max = Math.max(...data.apps.map((a) => a.active || 0), 1);
		const color = { Productive: "var(--mdesk-productive)", Unproductive: "var(--mdesk-unproductive)" };
		let rows = data.apps
			.map(
				(a) => `<tr>
				<td style="max-width:260px"><div class="ellipsis"><b>${esc(a.domain || a.app || __("Unknown"))}</b></div>
					${a.domain ? `<div class="mdesk-muted small ellipsis">${esc(a.app)}</div>` : ""}</td>
				<td>${mdesk.category_pill(a.category)}</td>
				<td style="width:30%"><div class="bar" style="width:${(100 * (a.active || 0)) / max}%;background:${color[a.category] || "var(--mdesk-neutral)"}"></div></td>
				<td class="text-right mdesk-mono">${mdesk.fmt.dur(a.active)}</td></tr>`
			)
			.join("");
		const manage = this.me.is_admin || this.me.is_manager
			? `<div class="small" style="margin-top:8px"><a href="/desk/mdesk-app-review">${__("Review apps without a category")} →</a></div>`
			: "";
		$el.html(`<table class="mdesk-table"><thead><tr><th>${__("App / website")}</th><th>${__("Category")}</th><th></th><th class="text-right">${__("Active")}</th></tr></thead><tbody>${rows}</tbody></table>${manage}`);
	}

	render_side(data) {
		const esc = mdesk.esc;
		const wd = data.work_day;
		let html = "";
		const breaks = (wd && wd.breaks) || [];
		if (breaks.length) {
			html += `<table class="mdesk-table"><thead><tr><th>${__("Break")}</th><th>${__("Time")}</th><th class="text-right">${__("Length")}</th></tr></thead><tbody>`;
			for (const b of breaks) {
				html += `<tr><td>${esc(b.break_type)}</td><td>${mdesk.fmt.time(b.start)}–${b.end ? mdesk.fmt.time(b.end) : __("now")}</td>
				<td class="text-right ${b.overrun ? "mdesk-warn" : ""}">${b.end ? mdesk.fmt.dur(b.duration) : "…"} / ${b.allowed_minutes}m</td></tr>`;
			}
			html += `</tbody></table>`;
		} else {
			html += `<div class="mdesk-muted small">${__("No breaks.")}</div>`;
		}
		if (data.events.length) {
			html += `<div class="mdesk-section-title" style="margin-top:12px">${__("Alerts")}</div><table class="mdesk-table"><tbody>`;
			for (const e of data.events) {
				const c = e.severity === "Alert" ? "red" : e.severity === "Warning" ? "orange" : "gray";
				html += `<tr><td class="mdesk-mono" style="width:60px">${mdesk.fmt.time(e.occurred_at)}</td><td><span class="indicator ${c}"></span> ${esc(__(e.event_type))}</td></tr>`;
			}
			html += `</tbody></table>`;
		}
		this.$body.find(".mdesk-side").html(html);
	}

	render_shots(data) {
		const $el = this.$body.find(".mdesk-shots-wrap");
		if (!data.screenshots.length) {
			$el.html(`<div class="mdesk-card mdesk-empty">${__("No screenshots for this day.")}</div>`);
			return;
		}
		const items = data.screenshots.map((s) => ({ ...s, employee_name: data.employee_name }));
		const $grid = $(`<div class="mdesk-shots"></div>`).appendTo($el.empty());
		items.forEach((s, i) => {
			const $s = $(`<div class="mdesk-shot">
				<img src="${mdesk.esc(s.thumbnail)}" alt="" loading="lazy">
				<span class="act">${mdesk.fmt.pct(s.activity_pct)}</span>
				${s.keep ? `<span class="kept" style="left:6px">${__("Kept")}</span>` : ""}
				<div class="meta"><b>${mdesk.esc(s.domain || s.app || "")}</b><span>${mdesk.fmt.time(s.taken_at)}</span></div>
			</div>`);
			$s.on("click", () =>
				mdesk.show_screenshots(items, i, {
					can_manage: data.can_manage_screenshots,
					on_change: () => this.refresh(),
				})
			);
			$grid.append($s);
		});
	}
}
