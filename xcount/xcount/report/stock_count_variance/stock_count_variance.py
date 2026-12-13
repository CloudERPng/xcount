# Copyright (c) 2026, XLevel Retail Systems Nigeria Ltd and contributors
# For license information, please see license.txt
"""Variance and shrinkage across posted Stock Counts.

Group By = Item gives the line detail. Any other grouping gives the shrinkage
summary: expected value, gains, losses, net and shrinkage % of expected value.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt

GROUP_FIELD = {
	"Item Group": "sci.item_group",
	"Reason": "ifnull(sci.reason_code, '')",
	"Stock Count": "sc.name",
	"Warehouse": "sc.warehouse",
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	group_by = filters.get("group_by") or "Item"
	rows = get_rows(filters)

	if group_by == "Item":
		columns, data = item_columns(), rows
	else:
		columns, data = group_columns(group_by), summarise(rows, group_by)

	return columns, data, None, get_chart(data, group_by), get_summary(rows)


def get_rows(filters):
	conditions = ["sc.docstatus = 1"]
	for field in ("company", "warehouse"):
		if filters.get(field):
			conditions.append(f"sc.{field} = %({field})s")
	if filters.get("stock_count"):
		conditions.append("sc.name = %(stock_count)s")
	if filters.get("from_date"):
		conditions.append("sc.posting_date >= %(from_date)s")
	if filters.get("to_date"):
		conditions.append("sc.posting_date <= %(to_date)s")
	if filters.get("item_group"):
		lft, rgt = frappe.db.get_value("Item Group", filters.item_group, ["lft", "rgt"])
		filters.ig_lft, filters.ig_rgt = lft, rgt
		conditions.append(
			"sci.item_group in (select name from `tabItem Group` where lft >= %(ig_lft)s and rgt <= %(ig_rgt)s)"
		)
	if filters.get("only_variances"):
		conditions.append("abs(sci.variance_qty) > 0")

	return frappe.db.sql(
		f"""
		select sc.name as stock_count, sc.posting_date, sc.warehouse,
			sci.item_code, sci.item_name, sci.item_group, sci.stock_uom,
			sci.expected_qty, sci.counted_qty, sci.variance_qty,
			sci.valuation_rate, sci.expected_value, sci.counted_value, sci.variance_value,
			ifnull(sci.reason_code, '') as reason_code, sci.counted, sci.recounted,
			case when sci.expected_qty = 0 then null
				else round(sci.variance_qty * 100 / abs(sci.expected_qty), 2) end as variance_pct
		from `tabStock Count` sc
		join `tabStock Count Item` sci on sci.parent = sc.name and sci.parenttype = 'Stock Count'
		where {' and '.join(conditions)}
		order by sc.posting_date desc, sc.name, abs(sci.variance_value) desc
		""",
		filters,
		as_dict=True,
	)


def summarise(rows, group_by):
	key_field = {
		"Item Group": "item_group",
		"Reason": "reason_code",
		"Stock Count": "stock_count",
		"Warehouse": "warehouse",
	}[group_by]
	groups = OrderedDict()
	for r in rows:
		key = r.get(key_field) or _("(none)")
		g = groups.setdefault(
			key,
			frappe._dict(
				group=key, lines=0, variance_lines=0, expected_value=0.0, counted_value=0.0, gain_value=0.0, loss_value=0.0
			),
		)
		g.lines += 1
		g.variance_lines += 1 if flt(r.variance_qty) else 0
		g.expected_value += flt(r.expected_value)
		g.counted_value += flt(r.counted_value)
		if flt(r.variance_value) > 0:
			g.gain_value += flt(r.variance_value)
		else:
			g.loss_value += flt(r.variance_value)
	out = []
	for g in groups.values():
		g.net_variance = g.gain_value + g.loss_value
		g.shrinkage_pct = round(-g.net_variance * 100 / g.expected_value, 2) if g.expected_value else None
		out.append(g)
	out.sort(key=lambda g: g.net_variance)
	return out


def item_columns():
	cur = {"fieldtype": "Currency", "width": 120}
	return [
		{"label": _("Stock Count"), "fieldname": "stock_count", "fieldtype": "Link", "options": "Stock Count", "width": 120},
		{"label": _("Cut-off"), "fieldname": "posting_date", "fieldtype": "Date", "width": 95},
		{"label": _("Warehouse"), "fieldname": "warehouse", "fieldtype": "Link", "options": "Warehouse", "width": 130},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 120},
		{"label": _("Item Name"), "fieldname": "item_name", "fieldtype": "Data", "width": 160},
		{"label": _("Item Group"), "fieldname": "item_group", "fieldtype": "Link", "options": "Item Group", "width": 110},
		{"label": _("Expected"), "fieldname": "expected_qty", "fieldtype": "Float", "width": 90},
		{"label": _("Counted"), "fieldname": "counted_qty", "fieldtype": "Float", "width": 90},
		{"label": _("Variance"), "fieldname": "variance_qty", "fieldtype": "Float", "width": 90},
		{"label": _("Variance %"), "fieldname": "variance_pct", "fieldtype": "Percent", "width": 90},
		dict(cur, label=_("Rate"), fieldname="valuation_rate"),
		dict(cur, label=_("Expected Value"), fieldname="expected_value"),
		dict(cur, label=_("Counted Value"), fieldname="counted_value"),
		dict(cur, label=_("Variance Value"), fieldname="variance_value"),
		{"label": _("Reason"), "fieldname": "reason_code", "fieldtype": "Link", "options": "Stock Count Reason", "width": 140},
		{"label": _("Counted"), "fieldname": "counted", "fieldtype": "Check", "width": 70},
		{"label": _("Recounted"), "fieldname": "recounted", "fieldtype": "Check", "width": 80},
	]


def group_columns(group_by):
	cur = {"fieldtype": "Currency", "width": 130}
	return [
		{"label": _(group_by), "fieldname": "group", "fieldtype": "Data", "width": 200},
		{"label": _("Lines"), "fieldname": "lines", "fieldtype": "Int", "width": 80},
		{"label": _("Lines With Variance"), "fieldname": "variance_lines", "fieldtype": "Int", "width": 120},
		dict(cur, label=_("Expected Value"), fieldname="expected_value"),
		dict(cur, label=_("Counted Value"), fieldname="counted_value"),
		dict(cur, label=_("Gains"), fieldname="gain_value"),
		dict(cur, label=_("Losses"), fieldname="loss_value"),
		dict(cur, label=_("Net Variance"), fieldname="net_variance"),
		{"label": _("Shrinkage %"), "fieldname": "shrinkage_pct", "fieldtype": "Percent", "width": 100},
	]


def get_summary(rows):
	expected = sum(flt(r.expected_value) for r in rows)
	gains = sum(flt(r.variance_value) for r in rows if flt(r.variance_value) > 0)
	losses = sum(flt(r.variance_value) for r in rows if flt(r.variance_value) < 0)
	net = gains + losses
	return [
		{"label": _("Expected Value"), "value": expected, "datatype": "Currency"},
		{"label": _("Gains"), "value": gains, "datatype": "Currency", "indicator": "Green"},
		{"label": _("Losses"), "value": losses, "datatype": "Currency", "indicator": "Red"},
		{"label": _("Net Variance"), "value": net, "datatype": "Currency", "indicator": "Green" if net >= 0 else "Red"},
		{
			"label": _("Shrinkage %"),
			"value": round(-net * 100 / expected, 2) if expected else 0,
			"datatype": "Percent",
		},
	]


def get_chart(data, group_by):
	if group_by == "Item" or not data:
		return None
	top = data[:12]
	return {
		"data": {
			"labels": [d.group for d in top],
			"datasets": [
				{"name": _("Losses"), "values": [d.loss_value for d in top]},
				{"name": _("Gains"), "values": [d.gain_value for d in top]},
			],
		},
		"type": "bar",
		"colors": ["#b5473a", "#3d7a5e"],
	}
