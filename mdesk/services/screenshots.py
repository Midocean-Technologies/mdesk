"""Screenshot upload (thumbnail, optional blur, private files) and retention."""

import base64
import binascii
from io import BytesIO

import frappe
from frappe.utils import add_days, cint, flt, today

from mdesk.exceptions import AgentError
from mdesk.services import workday
from mdesk.services.activity import Locator, RuleMatcher, normalize_domain, valid_id
from mdesk.services.settings import effective, get_settings
from mdesk.utils import TRACK_CHECKIN, from_epoch, now, to_epoch

MAX_BYTES = 4 * 1024 * 1024
MAX_SIDE = 1920
THUMB_SIDE = 360

# Screenshot quality setting → (longest side in px, quality). The agent encodes JPEG at these values
# before upload; the server stores WebP (about a third smaller than JPEG at the same quality).
QUALITY = {"Low": (1280, 45), "Medium": (1600, 55), "High": (1920, 70)}


def quality_for(setting: str | None) -> tuple[int, int]:
	return QUALITY.get(setting or "Medium", QUALITY["Medium"])


def _encode(img, quality: int) -> tuple[bytes, str]:
	"""WebP when Pillow supports it, else JPEG. Returns (bytes, file extension)."""
	from PIL import features

	out = BytesIO()
	if features.check("webp"):
		img.save(out, format="WEBP", quality=quality, method=4)
		return out.getvalue(), "webp"
	img.save(out, format="JPEG", quality=quality, optimize=True)
	return out.getvalue(), "jpg"


def _attach(doc_name: str, field: str, content: bytes, file_name: str) -> str:
	f = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"content": content,
			"is_private": 1,
			"attached_to_doctype": "mDesk Screenshot",
			"attached_to_name": doc_name,
			"attached_to_field": field,
		}
	)
	f.flags.ignore_file_validate = True
	f.insert(ignore_permissions=True)
	return f.file_url


def save(device, payload: dict, at=None) -> dict:
	from PIL import Image, ImageFilter, UnidentifiedImageError

	at = at or now()
	eff = effective(device.employee, device)
	if not eff.screenshot_interval_seconds:
		raise AgentError("screenshots_disabled", "Screenshots are turned off for you.")
	sid = payload.get("id")
	if not valid_id(sid):
		raise AgentError("bad_request", "invalid id")
	if frappe.db.exists("mDesk Screenshot", sid):
		return {"duplicate": True}

	raw = payload.get("image") or ""
	if len(raw) > MAX_BYTES * 4 // 3 + 16:
		raise AgentError("too_large", "Screenshot is larger than 4 MB.")
	try:
		data = base64.b64decode(raw, validate=True)
		img = Image.open(BytesIO(data))
		img.load()
	except (binascii.Error, ValueError, UnidentifiedImageError, OSError):
		raise AgentError("bad_request", "image must be a base64 JPEG or PNG")
	if len(data) > MAX_BYTES:
		raise AgentError("too_large", "Screenshot is larger than 4 MB.")

	taken = from_epoch(flt(payload.get("taken_at")) or to_epoch(at))
	work_day_name, outside = Locator(device.employee).locate(taken, at)
	if outside and eff.tracking_mode == TRACK_CHECKIN:
		raise AgentError("not_tracking", "Screenshots are taken only while you are checked in.")

	img = img.convert("RGB")
	max_side, quality = quality_for(get_settings().get("screenshot_quality"))
	img.thumbnail((max_side, max_side))
	if eff.blur:
		img = img.filter(ImageFilter.GaussianBlur(radius=max(6, img.width // 160)))
	thumb = img.copy()
	thumb.thumbnail((THUMB_SIDE, THUMB_SIDE))

	app = (payload.get("app") or "").strip()[:140]
	domain = normalize_domain(payload.get("domain")) if eff.capture_domains else ""
	category = RuleMatcher(device.employee, eff.department).category(app, domain)

	doc = frappe.get_doc(
		{
			"doctype": "mDesk Screenshot",
			"employee": device.employee,
			"device": device.name,
			"work_day": work_day_name,
			"date": taken.date(),
			"taken_at": taken,
			"monitor": cint(payload.get("monitor")),
			"app": app,
			"title": (payload.get("title") or "").strip()[:255] if eff.capture_titles else "",
			"domain": domain,
			"activity_pct": max(0, min(100, flt(payload.get("activity_pct")))),
			"category": category,
			"blurred": int(eff.blur),
		}
	)
	doc.insert(ignore_permissions=True, set_name=sid)
	stamp = taken.strftime("%Y%m%d-%H%M%S")
	full, ext = _encode(img, quality)
	small, small_ext = _encode(thumb, max(40, quality - 10))
	base = f"{device.employee}-{stamp}-{doc.monitor}"
	doc.db_set(
		{
			"image": _attach(doc.name, "image", full, f"{base}.{ext}"),
			"thumbnail": _attach(doc.name, "thumbnail", small, f"{base}-t.{small_ext}"),
		},
		update_modified=False,
	)
	workday.recompute(work_day_name, at)
	return {"screenshot": doc.name}


def delete(names: list[str]) -> int:
	count = 0
	for name in names:
		if frappe.db.exists("mDesk Screenshot", name):
			frappe.delete_doc("mDesk Screenshot", name, ignore_permissions=True, force=True)
			count += 1
	return count


def purge_expired(batch: int = 500) -> int:
	"""Delete screenshots older than the retention period, except those marked Keep."""
	days = cint(get_settings().screenshot_retention_days) or 7
	cutoff = add_days(today(), -days)
	total = 0
	while True:
		names = frappe.get_all(
			"mDesk Screenshot",
			filters={"date": ("<", cutoff), "keep": 0},
			pluck="name",
			limit=batch,
		)
		if not names:
			break
		total += delete(names)
		if not frappe.flags.in_test:
			frappe.db.commit()  # nosemgrep: keep progress on large purges
	return total
