// Copyright (c) 2026, XLevel Retail Systems Nigeria Ltd and contributors

frappe.query_reports["Counter Accuracy"] = {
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
	],
};
