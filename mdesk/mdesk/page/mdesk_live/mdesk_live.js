// Live Board: who is working right now.

frappe.pages["mdesk-live"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Live Board"),
		single_column: true,
	});
	new MDeskLiveBoard(page, wrapper);
};

class MDeskLiveBoard {
	constructor(page, wrapper) {
		this.page = page;
		this.filter_status = null;
		this.$body = $(`<div class="mdesk-page">
			<div class="mdesk-chips"></div>
			<div class="mdesk-grid"></div>
		</div>`).appendTo(page.main);
		this.department = page.add_field({
			fieldname: "department",
			label: __("Department"),
			fieldtype: "Link",
			options: "Department",
			change: () => this.refresh(),
		});
		this.show_all = page.add_field({
			fieldname: "show_all",
			label: __("Include people without a computer"),
			fieldtype: "Check",
			change: () => this.refresh(),
		});
		this.$updated = $(`<span class="text-muted small"></span>`).appendTo(page.page_actions.parent());
		page.set_primary_action(__("Refresh"), () => this.refresh(), "refresh");
		page.set_secondary_action(__("Screenshots"), () => frappe.set_route("mdesk-screenshots"));
		this.refresh();
		this.timer = setInterval(() => {
			if (frappe.get_route_str() === "mdesk-live" && !document.hidden) this.refresh(true);
		}, 30000);
		this.loaded_once = false;
		$(wrapper).on("show", () => {
			if (this.loaded_once) this.refresh(true);
		});
	}

	refresh(silent) {
		frappe
			.call({
				method: "mdesk.api.desk.live_board",
				args: {
					department: this.department.get_value() || null,
					show_all: this.show_all.get_value() ? 1 : 0,
				},
				freeze: !silent,
			})
			.then((r) => {
				this.loaded_once = true;
				this.data = r.message;
				this.render();
				this.$updated.text(__("Updated {0}", [moment().format("HH:mm:ss")]));
			});
	}

	render() {
		const { cards, counts } = this.data;
		const order = ["Active", "Idle", "On Break", "Offline", "On Leave", "Not Checked In", "Checked Out"];
		const $chips = this.$body.find(".mdesk-chips").empty();
		const all = $(`<div class="mdesk-chip ${this.filter_status ? "" : "active"}"><b>${cards.length}</b> ${__("Everyone")}</div>`);
		all.on("click", () => { this.filter_status = null; this.render(); });
		$chips.append(all);
		for (const s of order) {
			const st = mdesk.STATUS[s];
			const $c = $(`<div class="mdesk-chip ${this.filter_status === s ? "active" : ""}">
				<span class="indicator ${st.color}"></span><b>${counts[s] || 0}</b> ${mdesk.esc(st.label)}</div>`);
			$c.on("click", () => { this.filter_status = this.filter_status === s ? null : s; this.render(); });
			$chips.append($c);
		}

		const $grid = this.$body.find(".mdesk-grid").empty();
		const shown = cards.filter((c) => !this.filter_status || c.status === this.filter_status);
		if (!shown.length) {
			$grid.html(`<div class="mdesk-empty" style="grid-column:1/-1">
				<div class="big">${__("Nobody here yet")}</div>
				<div>${__("Employees appear here once they connect a computer (Devices → Connect a computer).")}</div></div>`);
			return;
		}
		for (const c of shown) $grid.append(this.card(c));
	}

	card(c) {
		const esc = mdesk.esc;
		let now = "";
		if (c.status === "On Break" && c.current_break) {
			const mins = Math.round((Date.now() / 1000 - c.current_break.started_at) / 60);
			const over = c.current_break.max_minutes && mins > c.current_break.max_minutes;
			now = `<span class="${over ? "mdesk-warn" : ""}">☕ ${esc(c.current_break.break_type)} · ${__("{0} of {1} min", [mins, c.current_break.max_minutes])}</span>`;
		} else if (c.current_domain || c.current_app) {
			now = `▸ ${esc(c.current_domain || c.current_app)}`;
		} else if (c.status === "Offline") {
			now = `<span class="mdesk-warn">${__("No signal from the computer since {0}", [mdesk.fmt.ago(c.last_seen)])}</span>`;
		} else if (c.status === "Checked Out") {
			now = `${__("Left at {0}", [mdesk.fmt.time(c.check_out)])}`;
		} else if (c.status === "On Leave") {
			now = `<span class="mdesk-leave-text">🌴 ${esc(c.leave.leave_type)}</span>`;
		} else if (c.status === "Not Checked In") {
			now = `<span class="text-muted">${c.device ? __("Not checked in yet") : __("No computer connected")}</span>`;
		}
		const leave = this.leave_badge(c);
		const thumb = c.last_screenshot
			? `<img class="mdesk-thumb" src="${esc(c.last_screenshot)}" alt="" loading="lazy">`
			: `<div class="mdesk-thumb mdesk-thumb-empty">${__("No screenshot yet")}</div>`;
		const issues = c.monitoring_ok === 0 && c.monitoring_issues
			? `<div class="mdesk-warn">⚠ ${esc(c.monitoring_issues)}</div>`
			: "";
		const $card = $(`<div class="mdesk-card mdesk-person">
			<div class="mdesk-person-head">
				${mdesk.avatar(c.employee_name, c.image)}
				<div style="min-width:0"><div class="name">${esc(c.employee_name)}</div>
				<div class="dept">${esc(c.department || "")}</div></div>
				${mdesk.pill(c.status)}
			</div>
			<div class="mdesk-now">${now}</div>
			${leave}
			${thumb}
			<div class="mdesk-meters">
				<div>${__("Activity")} ${mdesk.fmt.pct(c.activity_pct)}<div class="mdesk-meter activity"><span style="width:${Math.min(100, c.activity_pct || 0)}%"></span></div></div>
				<div>${__("Productive")} ${mdesk.fmt.pct(c.productivity_pct)}<div class="mdesk-meter"><span style="width:${Math.min(100, c.productivity_pct || 0)}%"></span></div></div>
			</div>
			${issues}
			<div class="mdesk-foot">
				<span>${c.check_in ? __("In {0}", [mdesk.fmt.time(c.check_in)]) : "&nbsp;"}${c.late_entry ? ` · <span class="mdesk-warn">${__("Late")}</span>` : ""}</span>
				<span>${c.worked_seconds ? __("{0} at work", [mdesk.fmt.dur(c.worked_seconds)]) : ""}</span>
			</div>
		</div>`);
		$card.on("click", () => frappe.set_route("mdesk-day", { employee: c.employee }));
		$card.find(".mdesk-leave a").on("click", (e) => {
			e.stopPropagation();
			frappe.set_route("Form", "Leave Application", c.leave.name);
		});
		return $card;
	}

	/** Approved or applied (waiting) leave covering today, from Frappe HR Leave Applications. */
	leave_badge(c) {
		const l = c.leave;
		if (!l) return "";
		const esc = mdesk.esc;
		const fmt = (d) => moment(d).format("D MMM");
		const range = l.from_date === l.to_date ? fmt(l.from_date) : `${fmt(l.from_date)} – ${fmt(l.to_date)}`;
		let text;
		if (l.approved && l.half_day) text = __("Half-day leave · {0}", [esc(l.leave_type)]);
		else if (l.approved) text = __("On leave · {0}", [range]);
		else text = __("Leave applied · {0} · {1} · waiting for approval", [esc(l.leave_type), range]);
		return `<div class="mdesk-leave ${l.approved ? "approved" : "applied"}"><a>${text}</a></div>`;
	}
}
