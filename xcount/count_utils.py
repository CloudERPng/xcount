"""Shared helpers for Stock Sheet and Stock Count.

XCount covers items that are NOT batch or serial tracked. Batch and serial
items are screened out on sheets and listed as exceptions on the count.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, get_datetime, getdate

ISSUE_DISABLED = "Disabled item"
ISSUE_BATCH = "Batch tracked (not covered)"
ISSUE_SERIAL = "Serial tracked (not covered)"
ISSUE_NON_STOCK = "Not a stock item"
ISSUE_TEMPLATE = "Item template (count the variants)"
ISSUE_SCOPE = "Outside the count scope"

ITEM_FIELDS = [
	"name",
	"item_name",
	"item_group",
	"brand",
	"stock_uom",
	"disabled",
	"is_stock_item",
	"has_batch_no",
	"has_serial_no",
	"has_variants",
	"last_purchase_rate",
	"valuation_rate",
	"standard_rate",
]


def combine(posting_date, posting_time):
	"""Date + time (time may be a str or timedelta) as a datetime."""
	t = cstr(posting_time or "00:00:00")
	if "day" in t:  # timedelta of a day or more, should not happen for a time field
		t = "23:59:59"
	return get_datetime(f"{getdate(posting_date)} {t}")


def get_scope_item_groups(item_group):
	"""The item group and all of its descendants."""
	if not item_group:
		return None
	lft, rgt = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"])
	return set(
		frappe.get_all(
			"Item Group", filters={"lft": [">=", lft], "rgt": ["<=", rgt]}, pluck="name"
		)
	)


def in_scope(item, scope_groups=None, brand=None):
	if scope_groups is not None and item.get("item_group") not in scope_groups:
		return False
	if brand and item.get("brand") != brand:
		return False
	return True


def get_issue(item, scope_groups=None, brand=None):
	"""Why an item cannot be counted on this count, or None if it can."""
	if not item:
		return _("Item not found")
	if item.get("has_variants"):
		return ISSUE_TEMPLATE
	if not item.get("is_stock_item"):
		return ISSUE_NON_STOCK
	if item.get("has_batch_no"):
		return ISSUE_BATCH
	if item.get("has_serial_no"):
		return ISSUE_SERIAL
	if item.get("disabled"):
		return ISSUE_DISABLED
	if not in_scope(item, scope_groups, brand):
		return ISSUE_SCOPE
	return None


def get_item_map(item_codes):
	item_codes = list({c for c in item_codes if c})
	out = {}
	for chunk in _chunks(item_codes, 1000):
		for row in frappe.get_all("Item", filters={"name": ["in", chunk]}, fields=ITEM_FIELDS):
			out[row.name] = row
	return out


def get_balances_at(warehouse, posting_date, posting_time):
	"""{item_code: (qty, valuation_rate)} for every item with a ledger entry in
	the warehouse at or before the cut-off. One query for the whole warehouse."""
	rows = frappe.db.sql(
		"""
		select item_code, qty_after_transaction, valuation_rate from (
			select item_code, qty_after_transaction, valuation_rate,
				row_number() over (
					partition by item_code
					order by posting_date desc, posting_time desc, creation desc
				) as rn
			from `tabStock Ledger Entry`
			where warehouse = %(warehouse)s
				and is_cancelled = 0
				and timestamp(posting_date, posting_time) <= %(cutoff)s
		) t
		where rn = 1
		""",
		{"warehouse": warehouse, "cutoff": combine(posting_date, posting_time)},
	)
	return {r[0]: (flt(r[1]), flt(r[2])) for r in rows}


def get_movements_after(warehouse, posting_date, posting_time):
	"""{item_code: net qty moved} for entries dated after the cut-off."""
	rows = frappe.db.sql(
		"""
		select item_code, sum(actual_qty)
		from `tabStock Ledger Entry`
		where warehouse = %(warehouse)s
			and is_cancelled = 0
			and timestamp(posting_date, posting_time) > %(cutoff)s
		group by item_code
		""",
		{"warehouse": warehouse, "cutoff": combine(posting_date, posting_time)},
	)
	return {r[0]: flt(r[1]) for r in rows}


def suggested_rate(item):
	return flt(item.get("last_purchase_rate")) or flt(item.get("valuation_rate")) or flt(
		item.get("standard_rate")
	)


def _chunks(seq, size):
	for i in range(0, len(seq), size):
		yield seq[i : i + size]
