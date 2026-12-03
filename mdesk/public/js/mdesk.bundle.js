// mDesk shared desk helpers: formatting, timeline, screenshot viewer, enrolment dialog.

frappe.provide("mdesk");

const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

mdesk.esc = esc;

mdesk.STATUS = {
	Active: { color: "green", label: __("Active") },
	Idle: { color: "orange", label: __("Idle") },
	"On Break": { color: "blue", label: __("On break") },
	Offline: { color: "red", label: __("Offline") },
	"On Leave": { color: "purple", label: __("On leave") },
	"Not Checked In": { color: "gray", label: __("Not checked in") },
	"Checked Out": { color: "darkgrey", label: __("Checked out") },
	Working: { color: "green", label: __("Working") },
};

mdesk.KINDS = {
	productive: __("Productive"),
	unproductive: __("Unproductive"),
	neutral: __("Neutral"),
	idle: __("Idle"),
	break: __("Break"),
	offline: __("Offline"),
	outside: __("Outside work time"),
};

mdesk.fmt = {
	dur(seconds) {
		const s = Math.max(0, Math.round(seconds || 0));
		const h = Math.floor(s / 3600);
		const m = Math.floor((s % 3600) / 60);
		if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
		return `${m}m`;
	},
	time(dt) {
		return dt ? moment(dt).format("HH:mm") : "—";
	},
	pct(v) {
		return `${Math.round(v || 0)}%`;
	},
	ago(dt) {
		if (!dt) return __("never");
		return moment(dt).fromNow();
	},
};

mdesk.pill = (status) => {
	const s = mdesk.STATUS[status] || { color: "gray", label: status };
	return `<span class="indicator-pill ${s.color} mdesk-pill">${esc(s.label)}</span>`;
};

mdesk.category_pill = (category) => {
	const c = (category || "Neutral").toLowerCase();
	return `<span class="mdesk-cat mdesk-cat-${esc(c)}">${esc(__(category || "Neutral"))}</span>`;
};

mdesk.avatar = (name, image) => frappe.avatar(null, "avatar-medium", name, image, false);

// ------------------------------------------------------------------ timeline

mdesk.render_timeline = function ($el, data) {
	const parse = (d) => (d ? moment(d) : null);
	const wd = data.work_day || {};
	const now = moment(data.server_time);
	const bars = (data.bars || []).map((b) => ({ ...b, s: parse(b.start), e: parse(b.end) }));
	const check_in = parse(wd.check_in);
	const check_out = parse(wd.check_out) || (check_in && ["Working", "On Break"].includes(wd.status) ? now : null);
	const points = [check_in, check_out, parse(wd.shift_start), parse(wd.shift_end)]
		.concat(bars.map((b) => b.s), bars.map((b) => b.e))
		.filter(Boolean);
	let start, end;
	if (points.length) {
		start = moment.min(points).clone().startOf("hour");
		end = moment.max(points).clone().endOf("hour").add(1, "second");
	} else {
		start = moment(data.date).hour(8);
		end = moment(data.date).hour(20);
	}
	if (end.diff(start, "hours") < 4) end = start.clone().add(4, "hours");
	const span = end.diff(start, "seconds");
	const pos = (m) => (Math.max(0, Math.min(span, m.diff(start, "seconds"))) / span) * 100;
	const block = (s, e, cls, title) => {
		const left = pos(s);
		const width = Math.max(0.15, pos(e) - left);
		return `<div class="mdesk-tl-seg ${cls}" style="left:${left}%;width:${width}%" title="${esc(title)}"></div>`;
	};

	let html = `<div class="mdesk-tl"><div class="mdesk-tl-track">`;
	if (check_in && check_out) {
		html += block(check_in, check_out, "mdesk-k-offline", `${__("Checked in, no activity received")}`);
	}
	for (const b of bars) {
		const label = `${mdesk.KINDS[b.kind] || b.kind} · ${b.s.format("HH:mm")}–${b.e.format("HH:mm")}${
			b.top && b.top.length ? " · " + b.top.join(", ") : ""
		}`;
		html += block(b.s, b.e, `mdesk-k-${b.kind}`, label);
	}
	for (const br of wd.breaks || []) {
		const s = parse(br.start);
		const e = parse(br.end) || now;
		html += block(s, e, "mdesk-k-break", `${br.break_type} · ${s.format("HH:mm")}–${e.format("HH:mm")}`);
	}
	html += `</div><div class="mdesk-tl-axis">`;
	const hours = end.diff(start, "hours");
	const step = hours > 14 ? 2 : 1;
	for (let h = 0; h <= hours; h += step) {
		const t = start.clone().add(h, "hours");
		html += `<span style="left:${pos(t)}%">${t.format("HH:mm")}</span>`;
	}
	html += `</div><div class="mdesk-tl-legend">`;
	for (const k of ["productive", "unproductive", "neutral", "idle", "break", "offline", "outside"]) {
		html += `<span><i class="mdesk-k-${k}"></i>${esc(mdesk.KINDS[k])}</span>`;
	}
	html += `</div></div>`;
	$el.html(html);
};

// ------------------------------------------------------------------ screenshot viewer

mdesk.show_screenshots = function (items, index, opts = {}) {
	let i = index || 0;
	const d = new frappe.ui.Dialog({ title: __("Screenshot"), size: "extra-large" });
	const $body = $(d.body).addClass("mdesk-viewer");

	const render = () => {
		const s = items[i];
		if (!s) return d.hide();
		d.set_title(`${s.employee_name ? esc(s.employee_name) + " · " : ""}${moment(s.taken_at).format("ddd D MMM, HH:mm")}`);
		$body.html(`
			<div class="mdesk-viewer-img">
				<button class="btn btn-default btn-sm mdesk-prev" ${i === 0 ? "disabled" : ""}>‹</button>
				<a href="${esc(s.image)}" target="_blank" rel="noopener"><img src="${esc(s.image)}" alt=""></a>
				<button class="btn btn-default btn-sm mdesk-next" ${i >= items.length - 1 ? "disabled" : ""}>›</button>
			</div>
			<div class="mdesk-viewer-meta">
				<div><b>${esc(s.domain || s.app || __("Unknown app"))}</b> ${mdesk.category_pill(s.category)}
				${s.keep ? `<span class="indicator-pill blue">${__("Kept")}</span>` : ""}</div>
				<div class="text-muted small">${esc(s.title || "")}</div>
				<div class="text-muted small">${__("Activity")}: ${mdesk.fmt.pct(s.activity_pct)} · ${__("Monitor")} ${(s.monitor || 0) + 1} · ${i + 1} / ${items.length}</div>
			</div>`);
		$body.find(".mdesk-prev").on("click", () => { i -= 1; render(); });
		$body.find(".mdesk-next").on("click", () => { i += 1; render(); });
		if (opts.can_manage) {
			d.set_primary_action(s.keep ? __("Don't keep") : __("Keep"), () => {
				frappe.call("mdesk.api.desk.set_keep", { names: [s.name], keep: s.keep ? 0 : 1 }).then(() => {
					s.keep = s.keep ? 0 : 1;
					render();
					opts.on_change && opts.on_change();
				});
			});
			d.set_secondary_action_label(__("Delete"));
			d.set_secondary_action(() => {
				frappe.confirm(__("Delete this screenshot permanently?"), () => {
					frappe.call("mdesk.api.desk.delete_screenshots", { names: [s.name] }).then(() => {
						items.splice(i, 1);
						if (i >= items.length) i = items.length - 1;
						opts.on_change && opts.on_change();
						items.length ? render() : d.hide();
					});
				});
			});
		}
	};
	d.$wrapper.on("keydown", (e) => {
		if (e.key === "ArrowLeft" && i > 0) { i -= 1; render(); }
		if (e.key === "ArrowRight" && i < items.length - 1) { i += 1; render(); }
	});
	render();
	d.show();
};

// ------------------------------------------------------------------ enrolment

mdesk.show_code = function (out) {
	const d = new frappe.ui.Dialog({
		title: __("Connect a computer"),
		fields: [{ fieldtype: "HTML", fieldname: "html" }],
	});
	d.fields_dict.html.$wrapper.html(`
		<ol class="mdesk-steps">
			<li>${__("Install the mDesk app on the computer.")}</li>
			<li>${__("Open mDesk and enter the server address:")}<div class="mdesk-code-box mdesk-mono">${esc(out.server_url)}</div></li>
			<li>${__("Enter this code:")}<div class="mdesk-code-box mdesk-code">${esc(out.code)}</div>
				<div class="text-muted small">${__("Single use. Expires at {0}.", [mdesk.fmt.time(out.expires)])}</div></li>
		</ol>
		<p class="text-muted small">${__("Device")}: ${esc(out.device)}</p>`);
	d.set_primary_action(__("Done"), () => d.hide());
	d.show();
	return d;
};

mdesk.connect_computer = function (employee) {
	const d = new frappe.ui.Dialog({
		title: __("Connect a computer"),
		fields: [
			{
				fieldname: "ownership",
				fieldtype: "Select",
				label: __("Whose computer is it?"),
				options: [
					{ value: "Personal", label: __("My own computer") },
					{ value: "Company", label: __("Company computer") },
				],
				default: "Personal",
				description: __("Personal computers are tracked only between check-in and check-out."),
			},
		],
		primary_action_label: __("Create code"),
		primary_action(values) {
			frappe
				.call({
					method: "mdesk.api.desk.create_enrollment_code",
					args: { employee: employee || null, ownership: values.ownership },
					freeze: true,
				})
				.then((r) => {
					d.hide();
					mdesk.show_code(r.message);
				});
		},
	});
	d.show();
};
