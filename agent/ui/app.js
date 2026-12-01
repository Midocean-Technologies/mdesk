// mDesk agent window. Talks only to the Rust side (invoke + "status" event); the Rust side talks
// to the server. Times from the server are unix seconds on the server clock.
"use strict";

const T = window.__TAURI__;
// Outside Tauri (e.g. opened as a plain file for a layout check) fall back to a demo status.
const invoke = T ? T.core.invoke : async () => demoStatus();

const $ = (id) => document.getElementById(id);
let status = null;
let pickerOpen = false;
let busy = false;

const ISSUE_TEXT = {
  screen_recording_missing:
    "Screen recording is off for mDesk. Turn it on in System Settings → Privacy & Security → Screen Recording.",
  accessibility_missing: "Accessibility access is off for mDesk (System Settings → Privacy & Security).",
  wayland_session: "Your Ubuntu session uses Wayland. Log out and choose “Ubuntu on Xorg” on the login screen.",
  agent_outdated: "This mDesk agent is out of date. Ask your admin for the new version.",
};

// ---------- helpers --------------------------------------------------------------------------

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c != null) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

function hms(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function ms(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}

function clock(unix) {
  if (!unix) return "";
  return new Date(unix * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Server clock "now" in unix seconds. */
function serverNow() {
  return Date.now() / 1000 + (status?.server_offset || 0);
}

/** Policy text is HTML from the company's server: keep simple formatting only. */
function sanitize(html) {
  const allowed = new Set(["P", "BR", "B", "STRONG", "I", "EM", "U", "UL", "OL", "LI", "H1", "H2", "H3", "H4", "SMALL", "A", "DIV", "SPAN"]);
  const doc = new DOMParser().parseFromString(`<div>${html || ""}</div>`, "text/html");
  const clean = (node) => {
    const out = document.createDocumentFragment();
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) out.append(child.textContent);
      else if (child.nodeType === Node.ELEMENT_NODE) {
        if (allowed.has(child.tagName)) {
          const tag = child.tagName === "A" ? "span" : child.tagName.toLowerCase();
          const e = document.createElement(tag);
          e.append(clean(child));
          out.append(e);
        } else if (!["SCRIPT", "STYLE", "IFRAME", "OBJECT", "EMBED", "TEMPLATE"].includes(child.tagName)) {
          out.append(clean(child));
        }
      }
    }
    return out;
  };
  return clean(doc.body.firstChild);
}

function show(screen) {
  for (const s of ["enrol", "policy", "main"]) $(`screen-${s}`).hidden = s !== screen;
}

async function run(cmd, args = {}) {
  if (busy) return null;
  busy = true;
  render();
  try {
    const s = await invoke(cmd, args);
    if (s && typeof s === "object") status = s;
    return s;
  } catch (e) {
    return { error: String(e) };
  } finally {
    busy = false;
    render();
  }
}

// ---------- rendering ------------------------------------------------------------------------

function render() {
  if (!status) return;
  const r = status.reply || {};
  const state = r.state || {};

  // footer
  $("foot-device").textContent = [status.device, `v${status.agent_version}`].filter(Boolean).join(" · ");
  const sync = $("foot-sync");
  if (status.connection) {
    sync.textContent = "Offline";
    sync.className = "offline";
    sync.title = status.connection.message || "";
  } else {
    sync.textContent = status.last_sync ? `Synced ${clock(status.last_sync)}` : "";
    sync.className = "";
  }

  if (!status.enrolled) {
    $("badge").hidden = true;
    show("enrol");
    return;
  }
  if (r.policy && r.policy.accepted === false) {
    $("badge").hidden = true;
    const box = $("policy-text");
    const sig = r.policy.text || "";
    if (box.dataset.sig !== sig) {
      box.replaceChildren(sanitize(sig));
      box.dataset.sig = sig;
    }
    $("accept-btn").disabled = busy;
    show("policy");
    return;
  }
  show("main");

  // header
  const pending = r.device_status && r.device_status !== "Approved";
  const badge = $("badge");
  badge.hidden = false;
  const st = pending ? (r.device_status === "Blocked" ? "Blocked" : "Pending approval") : state.status || "Connecting…";
  badge.textContent = st;
  badge.className =
    "badge " +
    ({ Working: "working", "On Break": "break", "Checked Out": "out", "Pending approval": "pending" }[st] || "");

  $("employee-name").textContent = r.employee?.name || status.employee_name || "";
  const sh = r.shift;
  $("shift-line").textContent = sh
    ? `Shift ${sh.name} · ${clock(sh.start)}–${clock(sh.end)}`
    : r.state
      ? "No shift today"
      : "";

  // banners
  const banners = [];
  if (pending) {
    banners.push(
      el("div", { class: "banner" },
        r.device_status === "Blocked"
          ? "This computer has been blocked by your admin."
          : "Waiting for your admin to approve this computer. You can check in once it's approved."),
    );
  }
  for (const issue of r.monitoring?.issues || []) {
    const b = el("div", { class: "banner" }, ISSUE_TEXT[issue] || issue.replaceAll("_", " "));
    if (issue === "screen_recording_missing" || issue === "accessibility_missing") {
      b.append(el("div", {}, el("button", { class: "btn", onclick: () => invoke("open_permission_settings") }, "Open Settings")));
    }
    banners.push(b);
  }
  if (status.connection && status.connection.code !== "offline") {
    banners.push(el("div", { class: "banner error" }, status.connection.message));
  }
  $("banners").replaceChildren(...banners);

  // times
  $("times-line").textContent = [
    state.check_in ? `In ${clock(state.check_in)}` : "",
    state.check_out ? `Out ${clock(state.check_out)}` : "",
    state.break_seconds ? `Breaks ${Math.round(state.break_seconds / 60)} min` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  tick();

  // actions
  const canAct = status.enrolled && !pending && !busy;
  const acts = [];
  const btn = (label, cls, onclick, disabled = false) =>
    el("button", { class: `btn ${cls}`, onclick, disabled: !canAct || disabled }, label);
  const s = state.status || "Not Checked In";
  if (s === "Not Checked In") acts.push(btn("Check In", "primary", () => run("attendance", { action: "check_in" })));
  if (s === "Working") {
    const avail = (r.breaks || []).filter((b) => (b.remaining_today ?? 1) > 0);
    acts.push(btn("Start Break", "warn", () => { pickerOpen = true; render(); }, avail.length === 0));
    acts.push(btn("Check Out", "primary", () => run("attendance", { action: "check_out" })));
  }
  if (s === "On Break") acts.push(btn("End Break", "primary", () => run("attendance", { action: "end_break" })));
  $("actions").replaceChildren(...acts);
  $("actions").hidden = pickerOpen && s === "Working";

  // break picker
  const picker = $("break-picker");
  picker.hidden = !(pickerOpen && s === "Working");
  if (!picker.hidden) {
    const list = (r.breaks || []).map((b) => {
      const left = b.remaining_today ?? 1;
      const win = b.window_start && b.window_end ? ` · ${b.window_start}–${b.window_end}` : "";
      return el("button", {
        class: "btn",
        disabled: busy || left <= 0,
        onclick: async () => {
          pickerOpen = false;
          await run("attendance", { action: "start_break", breakType: b.break_type });
        },
      }, b.break_type, el("span", {}, `${b.max_minutes ? b.max_minutes + " min" : ""}${win}${left <= 0 ? " · used" : ""}`));
    });
    $("break-list").replaceChildren(...list);
  }
  if (s !== "Working") pickerOpen = false;

  // notice
  const n = status.notice;
  const notice = $("notice");
  notice.hidden = !n;
  if (n) {
    notice.textContent = n.text;
    notice.className = `notice ${n.kind === "error" ? "error" : ""}`;
  }
}

/** Live timer: worked seconds at the last sync + time since then while working. */
function tick() {
  if (!status?.reply?.state) return;
  const state = status.reply.state;
  let worked = state.worked_seconds || 0;
  if (state.status === "Working" && status.last_sync) worked += Date.now() / 1000 - status.last_sync;
  $("timer").textContent = hms(worked);

  const line = $("break-line");
  const b = state.current_break;
  line.hidden = !(state.status === "On Break" && b);
  if (!line.hidden) {
    const used = serverNow() - b.started_at;
    const max = (b.max_minutes || 0) * 60;
    line.textContent = `${b.break_type} break · ${ms(used)}${max ? ` of ${b.max_minutes} min` : ""}`;
    line.className = `break-line ${max && used > max ? "over" : ""}`;
  }
}

// ---------- wiring ---------------------------------------------------------------------------

$("enrol-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const err = $("enrol-error");
  err.hidden = true;
  $("enrol-btn").disabled = true;
  try {
    status = await invoke("enroll", { serverUrl: $("server-url").value, code: $("code").value });
    render();
  } catch (e) {
    err.textContent = String(e);
    err.hidden = false;
  } finally {
    $("enrol-btn").disabled = false;
  }
});

$("accept-btn").addEventListener("click", async () => {
  const res = await run("accept_policy");
  const err = $("policy-error");
  err.hidden = !res?.error;
  if (res?.error) err.textContent = res.error;
});

$("break-cancel").addEventListener("click", () => {
  pickerOpen = false;
  render();
});

$("code").addEventListener("input", (e) => {
  e.target.value = e.target.value.toUpperCase();
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && T) invoke("hide_window");
});

async function init() {
  status = await invoke("get_status");
  render();
  if (T) {
    T.event.listen("status", (ev) => {
      status = ev.payload;
      render();
    });
  }
  setInterval(tick, 1000);
  // Footer "Synced" and banners also age; refresh the full status now and then.
  setInterval(async () => {
    status = await invoke("get_status");
    render();
  }, 15000);
}

// Demo data so the layout can be checked in a normal browser (never used inside the agent).
const DEMO_STATUS = {
  enrolled: true,
  device: "MDEV-00001",
  employee_name: "Asha Rao",
  agent_version: "0.1.0",
  server_offset: 0,
  last_sync: Date.now() / 1000,
  connection: null,
  notice: { kind: "info", text: "Checked in at 09:32. Have a good day!" },
  reply: {
    device_status: "Approved",
    employee: { id: "HR-EMP-00001", name: "Asha Rao" },
    policy: { accepted: true, text: "" },
    monitoring: { ok: false, issues: ["screen_recording_missing"] },
    state: {
      status: "Working",
      check_in: Date.now() / 1000 - 9000,
      worked_seconds: 8100,
      break_seconds: 900,
      current_break: null,
    },
    shift: { name: "General", start: Date.now() / 1000 - 9600, end: Date.now() / 1000 + 21000 },
    breaks: [
      { break_type: "Lunch", max_minutes: 45, remaining_today: 1, window_start: "13:00", window_end: "14:30" },
      { break_type: "Tea", max_minutes: 15, remaining_today: 0 },
    ],
  },
};

/** Outside Tauri only: `index.html?demo=enrol|policy|break|pending` picks a demo screen. */
function demoStatus() {
  const mode = new URLSearchParams(location.search).get("demo") || "working";
  const s = structuredClone(DEMO_STATUS);
  if (mode === "enrol") s.enrolled = false;
  if (mode === "policy") s.reply.policy = { accepted: false, text: "<p>Your company uses <b>mDesk</b> while you are checked in.</p><ul><li>Active and idle time, app and website</li><li>Screenshots at random moments, kept 7 days</li></ul><script>alert(1)</script>" };
  if (mode === "pending") s.reply.device_status = "Pending Approval";
  if (mode === "break") {
    s.reply.state.status = "On Break";
    s.reply.state.current_break = { break_type: "Lunch", started_at: Date.now() / 1000 - 2950, max_minutes: 45 };
    s.notice = { kind: "info", text: "Lunch break started." };
  }
  return s;
}

init();
