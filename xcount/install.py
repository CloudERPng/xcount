import frappe

DEFAULT_REASONS = [
	("Damaged", "Damaged or unsaleable stock"),
	("Expired", "Expired stock removed or written off"),
	("Theft / Shrinkage", "Unexplained loss"),
	("Mis-pick / Wrong Item", "Wrong item sold, issued or received"),
	("Unrecorded Receipt", "Stock received but not entered in the system"),
	("Unrecorded Issue", "Stock issued or sold but not entered in the system"),
	("Unit Of Measure Error", "Counted or recorded in the wrong unit"),
	("Counting Error", "Error on the original count, confirmed by recount"),
	("Found Stock", "Stock found that was believed lost or moved"),
]


def after_install():
	create_reason_codes()


def create_reason_codes():
	for reason, description in DEFAULT_REASONS:
		if not frappe.db.exists("Stock Count Reason", reason):
			frappe.get_doc(
				{"doctype": "Stock Count Reason", "reason": reason, "description": description}
			).insert(ignore_permissions=True)
