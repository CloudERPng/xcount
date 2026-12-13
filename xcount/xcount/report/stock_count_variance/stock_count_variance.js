// Copyright (c) 2026, XLevel Retail Systems Nigeria Ltd and contributors

frappe.query_reports["Stock Count Variance"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "Warehouse" },
		{ fieldname: "stock_count", label: __("Stock Count"), fieldtype: "Link", options: "Stock Count" },
		{ fieldname: "from_date", label: __("Cut-off From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("Cut-off To"), fieldtype: "Date" },
		{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			options: "Item\nItem Group\nReason\nStock Count\nWarehouse",
			default: "Item",
		},
		{ fieldname: "only_variances", label: __("Only Lines With Variance"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (["variance_qty", "variance_value", "net_variance", "loss_value"].includes(column.fieldname) && data) {
			const v = data[column.fieldname];
			if (v < 0) value = `<span style="color:#b5473a">${value}</span>`;
			else if (v > 0) value = `<span style="color:#3d7a5e">${value}</span>`;
		}
		return value;
	},
};
