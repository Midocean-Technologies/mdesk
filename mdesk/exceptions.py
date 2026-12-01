import frappe


class AgentError(frappe.ValidationError):
	"""A business error returned to the desktop agent as {"ok": false, "error": {code, message}}."""

	def __init__(self, code: str, message: str, http_status: int = 200, **extra):
		super().__init__(message)
		self.code = code
		self.message = message
		self.http_status = http_status
		self.extra = extra
