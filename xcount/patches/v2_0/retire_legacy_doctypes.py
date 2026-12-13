"""Remove the v11-era parts of xcount.

- The custom fields xcount added to Stock Reconciliation and its child table.
- Inventory Reconciliation (+ its child tables). If a site ever submitted one,
  its ledger entries still point at it, so the doctype is kept as a read-only
  custom doctype instead of being deleted.
"""

import frappe

SR_CUSTOM_FIELDS = ("stock_sheets", "section_break_15", "make_uncounted_items_zero")
LEGACY = ("Inventory Reconciliation", "Inventory Reconciliation Item", "Stock Sheet Record")


def execute():
	remove_stock_reconciliation_customisation()
	retire_inventory_reconciliation()
	frappe.clear_cache()


def remove_stock_reconciliation_customisation():
	for fieldname in SR_CUSTOM_FIELDS:
		name = frappe.db.get_value("Custom Field", {"dt": "Stock Reconciliation", "fieldname": fieldname})
		if name:
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
	frappe.db.delete(
		"Property Setter",
		{"doc_type": "Stock Reconciliation Item", "field_name": "barcode", "property": "hidden"},
	)
	if frappe.db.exists("DocType", "Stock Reconciliation Stock Sheet"):
		frappe.delete_doc("DocType", "Stock Reconciliation Stock Sheet", ignore_permissions=True, force=True)


def retire_inventory_reconciliation():
	if not frappe.db.exists("DocType", "Inventory Reconciliation"):
		return

	in_use = frappe.db.count("Inventory Reconciliation") or frappe.db.exists(
		"Stock Ledger Entry", {"voucher_type": "Inventory Reconciliation"}
	)

	if not in_use:
		for doctype in LEGACY:
			if frappe.db.exists("DocType", doctype):
				frappe.delete_doc("DocType", doctype, ignore_permissions=True, force=True)
			frappe.db.sql_ddl(f"drop table if exists `tab{doctype}`")
		return

	# keep the records readable: custom doctypes need no controller files
	for doctype in LEGACY:
		if frappe.db.exists("DocType", doctype):
			frappe.db.set_value("DocType", doctype, "custom", 1, update_modified=False)
	frappe.db.sql(
		"""update `tabDocPerm` set `create`=0, `write`=0, `delete`=0, submit=0, cancel=0, amend=0
		where parent='Inventory Reconciliation'"""
	)
