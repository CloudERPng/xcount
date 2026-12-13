import frappe
from frappe import _

from xcount.count_utils import combine, get_scope_item_groups, in_scope


def check_count_freeze(doc, method=None):
	"""Stop stock moving in a warehouse that is being counted with 'Freeze Warehouse'
	ticked, for entries dated after the count's cut-off."""
	if doc.get("is_cancelled") or not doc.warehouse:
		return

	counts = frappe.get_all(
		"Stock Count",
		filters={
			"warehouse": doc.warehouse,
			"docstatus": 0,
			"status": ["in", ["Counting", "Review"]],
			"freeze_warehouse": 1,
		},
		fields=["name", "posting_date", "posting_time", "item_group", "brand"],
	)
	if not counts:
		return

	entry_at = combine(doc.posting_date, doc.posting_time)
	item = None
	for count in counts:
		if entry_at <= combine(count.posting_date, count.posting_time):
			continue
		if count.item_group or count.brand:
			item = item or frappe.get_cached_value("Item", doc.item_code, ["item_group", "brand"], as_dict=True)
			if not in_scope(item, get_scope_item_groups(count.item_group), count.brand):
				continue
		frappe.throw(
			_(
				"{0} is being counted (Stock Count {1}). Stock movements in it dated after the cut-off "
				"are blocked until the count is posted or cancelled."
			).format(doc.warehouse, count.name),
			title=_("Warehouse frozen for stock count"),
		)
