# Copyright (c) 2018-2026, XLevel Retail Systems Nigeria Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, nowdate, nowtime

from xcount.count_utils import get_issue, get_item_map, get_scope_item_groups

OPEN_COUNT_STATUSES = ("Counting", "Review")


class StockSheet(Document):
	def validate(self):
		count = self.get_count()
		self.set_defaults(count)
		self.screen_items(count)
		self.validate_qty()
		self.total_qty = sum(flt(d.qty) for d in self.items)

	def before_submit(self):
		count = self.get_count()
		if count.status not in OPEN_COUNT_STATUSES:
			frappe.throw(
				_("Stock Count {0} is {1}. Sheets can only be submitted while it is Counting or in Review.").format(
					count.name, count.status
				)
			)
		if not self.items and not self.exceptions:
			frappe.throw(_("Nothing has been counted on this sheet."))

	def on_submit(self):
		self.get_count().mark_review_stale()

	def before_cancel(self):
		count = self.get_count()
		if count.docstatus == 1 or self.reconciled:
			frappe.throw(
				_("This sheet is part of Stock Count {0}, which has been posted. Cancel the Stock Count first.").format(
					count.name
				)
			)

	def on_cancel(self):
		self.get_count().mark_review_stale()

	# ------------------------------------------------------------------ helpers
	def get_count(self):
		if not getattr(self, "_count", None) or self._count.name != self.stock_count:
			self._count = frappe.get_doc("Stock Count", self.stock_count)
		return self._count

	def set_defaults(self, count):
		if count.docstatus != 0:
			frappe.throw(_("Stock Count {0} is closed. Pick an open count.").format(count.name))
		self.default_warehouse = count.warehouse
		self.company = count.company
		self.counted_by = self.counted_by or frappe.session.user
		self.stock_count_date = self.stock_count_date or nowdate()
		self.stock_count_time = self.stock_count_time or nowtime()
		if not flt(self.barcode_qty):
			self.barcode_qty = 1

	def screen_items(self, count):
		"""Move rows that cannot be counted (disabled, batch/serial tracked, non-stock,
		templates, outside scope) to the exceptions table."""
		item_map = get_item_map([d.item_code for d in self.items])
		scope_groups = get_scope_item_groups(count.item_group)
		keep, moved = [], []
		for row in self.items:
			issue = get_issue(item_map.get(row.item_code), scope_groups, count.brand)
			if issue:
				self.add_exception(row.item_code, item_map.get(row.item_code), issue, row.qty)
				moved.append(f"{row.item_code}: {issue}")
			else:
				keep.append(row)
		if moved:
			self.set("items", keep)
			for i, row in enumerate(self.items, 1):
				row.idx = i
			frappe.msgprint(
				_("These items were moved to 'Items Not Counted On This Sheet':")
				+ "<br>"
				+ "<br>".join(moved[:30])
				+ ("<br>..." if len(moved) > 30 else ""),
				title=_("Items not counted"),
				indicator="orange",
			)

	def add_exception(self, item_code, item, issue, qty):
		for ex in self.exceptions:
			if ex.item_code == item_code and ex.issue == issue:
				ex.qty = flt(ex.qty) + flt(qty)
				return
		self.append(
			"exceptions",
			{
				"item_code": item_code if item else None,
				"item_name": (item or {}).get("item_name") or item_code,
				"issue": issue,
				"qty": flt(qty),
			},
		)

	def validate_qty(self):
		for row in self.items:
			if flt(row.qty) < 0:
				frappe.throw(_("Row {0}: counted qty cannot be negative.").format(row.idx))


# ---------------------------------------------------------------------- API
@frappe.whitelist()
def resolve_item(stock_count, search_value=None, item_code=None):
	"""Find an item from a barcode / item code and say whether it can be counted.

	Returns item_code, item_name, stock_uom, conversion_factor (for pack barcodes),
	barcode and issue (None when the item can be counted)."""
	frappe.has_permission("Stock Sheet", "write", throw=True)
	count = frappe.get_cached_doc("Stock Count", stock_count)
	barcode, uom = None, None

	if not item_code and search_value:
		search_value = search_value.strip()
		hit = frappe.db.get_value(
			"Item Barcode", {"barcode": search_value}, ["parent", "uom"], as_dict=True
		)
		if hit:
			item_code, uom, barcode = hit.parent, hit.uom, search_value
		elif frappe.db.exists("Item", search_value):
			item_code = search_value
		else:
			return {"not_found": 1, "search_value": search_value}

	item = get_item_map([item_code]).get(item_code)
	if not item:
		return {"not_found": 1, "search_value": item_code}

	conversion_factor = 1
	if uom and uom != item.stock_uom:
		conversion_factor = (
			flt(
				frappe.db.get_value(
					"UOM Conversion Detail", {"parent": item_code, "uom": uom}, "conversion_factor"
				)
			)
			or 1
		)

	return {
		"item_code": item_code,
		"item_name": item.item_name,
		"stock_uom": item.stock_uom,
		"uom": uom or item.stock_uom,
		"conversion_factor": conversion_factor,
		"barcode": barcode,
		"issue": get_issue(item, get_scope_item_groups(count.item_group), count.brand),
	}


@frappe.whitelist()
def get_items_for_sheet(stock_count, item_group=None, only_with_stock=1):
	"""Countable items to pre-load on a sheet (qty left blank, so the count stays blind)."""
	frappe.has_permission("Stock Sheet", "write", throw=True)
	from xcount.count_utils import get_balances_at

	count = frappe.get_cached_doc("Stock Count", stock_count)
	scope_groups = get_scope_item_groups(count.item_group)
	narrow = get_scope_item_groups(item_group) if item_group else None

	if int(only_with_stock or 0):
		balances = get_balances_at(count.warehouse, count.posting_date, count.posting_time)
		codes = [c for c, (qty, _rate) in balances.items() if flt(qty) != 0]
	else:
		filters = {"is_stock_item": 1, "disabled": 0, "has_variants": 0}
		if narrow:
			filters["item_group"] = ["in", list(narrow)]
		codes = frappe.get_all("Item", filters=filters, pluck="name")

	item_map = get_item_map(codes)
	out = []
	for code in sorted(item_map):
		item = item_map[code]
		if get_issue(item, scope_groups, count.brand):
			continue
		if narrow is not None and item.item_group not in narrow:
			continue
		out.append({"item_code": code, "item_name": item.item_name, "stock_uom": item.stock_uom})
	return out
