"""IP restriction for check-in: office networks, per-employee networks, work-from-home requests."""

import ipaddress

import frappe
from frappe import _
from frappe.utils import cint


def parse_ranges(text: str | None) -> list:
	"""Parse one IP or CIDR per line. Raises frappe.ValidationError on a bad line."""
	networks = []
	for raw in (text or "").splitlines():
		line = raw.split("#", 1)[0].strip()
		if not line:
			continue
		try:
			networks.append(ipaddress.ip_network(line, strict=False))
		except ValueError:
			frappe.throw(_("{0} is not a valid IP address or range").format(frappe.bold(line)))
	return networks


def client_ip() -> str:
	"""IP of the caller as the server sees it.

	Behind a proxy that *appends* to X-Forwarded-For, set site config `mdesk_proxy_hops` to the
	number of trusted proxies so the client can't spoof its address with its own header.
	"""
	hops = cint(frappe.conf.get("mdesk_proxy_hops"))
	if hops > 0 and frappe.request:
		forwarded = frappe.get_request_header("X-Forwarded-For") or ""
		parts = [p.strip() for p in forwarded.split(",") if p.strip()]
		if len(parts) >= hops:
			return parts[-hops]
	return getattr(frappe.local, "request_ip", None) or ""


def has_work_from_home_request(employee: str, on_date) -> bool:
	return bool(
		frappe.db.exists(
			"Attendance Request",
			{
				"employee": employee,
				"docstatus": 1,
				"reason": "Work From Home",
				"from_date": ("<=", on_date),
				"to_date": (">=", on_date),
			},
		)
	)


def _networks(names: list[str] | None):
	filters = {"enabled": 1}
	if names is not None:
		filters["name"] = ("in", names or [""])
	for row in frappe.get_all("mDesk Office Network", filters=filters, fields=["name", "ip_ranges"]):
		yield row.name, parse_ranges(row.ip_ranges)


def check(eff, ip: str, on_date) -> frappe._dict:
	"""Is `ip` allowed for this employee today? Returns {ok, work_from_home, network}."""
	if eff.network_mode == "Anywhere":
		return frappe._dict(ok=True, work_from_home=False, network=None)

	settings = frappe.get_cached_doc("mDesk Settings")
	if cint(settings.wfh_allows_anywhere) and has_work_from_home_request(eff.employee, on_date):
		return frappe._dict(ok=True, work_from_home=True, network=None)

	try:
		address = ipaddress.ip_address(ip)
	except ValueError:
		return frappe._dict(ok=False, work_from_home=False, network=None)

	names = eff.networks if eff.network_mode == "Selected Networks" else None
	for name, ranges in _networks(names):
		if any(address in r for r in ranges if r.version == address.version):
			return frappe._dict(ok=True, work_from_home=False, network=name)
	return frappe._dict(ok=False, work_from_home=False, network=None)
