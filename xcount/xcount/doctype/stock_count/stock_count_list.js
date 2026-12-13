frappe.listview_settings["Stock Count"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colours = { Draft: "red", Counting: "orange", Review: "blue", Posted: "green", Cancelled: "grey" };
		return [__(doc.status), colours[doc.status] || "grey", "status,=," + doc.status];
	},
};
