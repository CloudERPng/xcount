# Copyright (c) 2026, XLevel Retail Systems Nigeria Ltd and contributors
# For license information, please see license.txt
"""How often each counter's first count held up.

An item a counter counted (in the first round) is 'overturned' when a recount
changed the figure. Accuracy = items not overturned / items counted. Where an
item was split across several counters, each of them shares the result.
"""

import frappe
from frappe import _


def execute(filters=None):
	filters = frappe._dict(filters or {})
	conditions = ["sc.docstatus = 1", "ss.docstatus = 1", "ifnull(ss.recount_round, 0) = 0"]
	for field in ("company", "warehouse"):
		if filters.get(field):
			conditions.append(f"sc.{field} = %({field})s")
	if filters.get("stock_count"):
		conditions.append("sc.name = %(stock_count)s")
	if filters.get("from_date"):
		conditions.append("sc.posting_date >= %(from_date)s")
	if filters.get("to_date"):
		conditions.append("sc.posting_date <= %(to_date)s")

	rows = frappe.db.sql(
		f"""
		select ss.counted_by,
			count(distinct ss.name) as sheets,
			count(distinct sc.name) as counts,
			count(distinct concat(sc.name, '::', ssi.item_code)) as items_counted,
			count(distinct case when sci.recounted = 1
				then concat(sc.name, '::', ssi.item_code) end) as recounted,
			count(distinct case when sci.recounted = 1 and abs(sci.counted_qty - sci.original_qty) > 0.000001
				then concat(sc.name, '::', ssi.item_code) end) as overturned,
			count(distinct case when sci.flagged = 1 or abs(sci.variance_qty) > 0.000001
				then concat(sc.name, '::', ssi.item_code) end) as with_variance
		from `tabStock Sheet` ss
		join `tabStock Count` sc on sc.name = ss.stock_count
		join `tabStock Sheet Item` ssi on ssi.parent = ss.name and ssi.parenttype = 'Stock Sheet'
		left join `tabStock Count Item` sci on sci.parent = sc.name and sci.item_code = ssi.item_code
		where {' and '.join(conditions)}
		group by ss.counted_by
		order by ss.counted_by
		""",
		filters,
		as_dict=True,
	)
	for r in rows:
		r.accuracy = round(100.0 * (r.items_counted - r.overturned) / r.items_counted, 1) if r.items_counted else None

	columns = [
		{"label": _("Counter"), "fieldname": "counted_by", "fieldtype": "Link", "options": "User", "width": 200},
		{"label": _("Counts"), "fieldname": "counts", "fieldtype": "Int", "width": 80},
		{"label": _("Sheets"), "fieldname": "sheets", "fieldtype": "Int", "width": 80},
		{"label": _("Items Counted"), "fieldname": "items_counted", "fieldtype": "Int", "width": 110},
		{"label": _("Items With Variance"), "fieldname": "with_variance", "fieldtype": "Int", "width": 130},
		{"label": _("Recounted"), "fieldname": "recounted", "fieldtype": "Int", "width": 100},
		{"label": _("Overturned By Recount"), "fieldname": "overturned", "fieldtype": "Int", "width": 150},
		{"label": _("Accuracy %"), "fieldname": "accuracy", "fieldtype": "Percent", "width": 100},
	]
	return columns, rows
