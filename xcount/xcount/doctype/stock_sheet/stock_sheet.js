// Copyright (c) 2018-2026, XLevel Retail Systems Nigeria Ltd and contributors
// For license information, please see license.txt
//
// Counters never see system quantities on a sheet (blind count).
// Only non-batch, non-serial items can be counted.

const SHEET_METHOD = "xcount.xcount.doctype.stock_sheet.stock_sheet";

frappe.ui.form.on("Stock Sheet", {
	setup(frm) {
		frm.set_query("stock_count", () => ({
			filters: { docstatus: 0, status: ["in", ["Draft", "Counting", "Review"]] },
		}));
		frm.set_query("item_code", "items", () => ({
			filters: { is_stock_item: 1, disabled: 0, has_batch_no: 0, has_serial_no: 0, has_variants: 0 },
		}));
	},

	refresh(frm) {
		if (frm.is_new() && !frm.doc.counted_by) {
			frm.set_value("counted_by", frappe.session.user);
		}
		if (frm.doc.docstatus === 0 && frm.doc.stock_count && !frm.doc.is_recount) {
			frm.add_custom_button(__("Load Items"), () => frm.events.load_items(frm));
		}
		if (frm.doc.docstatus === 0) {
			frm.set_intro(
				__("Scan each item, or type the item and the qty in the table. Count in the stock unit. Batch and serial tracked items are not covered by this sheet."),
				"blue"
			);
			setTimeout(() => frm.events.focus_scan(frm), 300);
		} else {
			frm.set_intro("");
		}
	},

	focus_scan(frm) {
		const field = frm.get_field("scan_barcode");
		if (field && field.$input && frm.doc.docstatus === 0) field.$input.focus();
	},

	scan_barcode(frm) {
		const value = (frm.doc.scan_barcode || "").trim();
		if (!value || frm._scanning) return;
		if (!frm.doc.stock_count) {
			frappe.msgprint(__("Select the Stock Count first."));
			frm.set_value("scan_barcode", "");
			return;
		}
		frm._scanning = true;
		frappe
			.call({
				method: `${SHEET_METHOD}.resolve_item`,
				args: { stock_count: frm.doc.stock_count, search_value: value },
			})
			.then((r) => {
				const d = r.message || {};
				const per_scan = flt(frm.doc.barcode_qty) || 1;
				if (d.not_found) {
					frappe.show_alert({ message: __("Nothing found for {0}", [value]), indicator: "red" }, 5);
					frappe.utils.play_sound("error");
				} else if (d.issue) {
					frm.events.add_exception(frm, d, per_scan * flt(d.conversion_factor || 1));
					frappe.show_alert(
						{ message: __("{0}: {1}. Logged as an exception, not counted.", [d.item_code, d.issue]), indicator: "orange" },
						7
					);
					frappe.utils.play_sound("error");
				} else {
					frm.events.add_count(frm, d, per_scan * flt(d.conversion_factor || 1));
					frappe.utils.play_sound("submit");
				}
			})
			.finally(() => {
				frm._scanning = false;
				frm.doc.scan_barcode = "";
				frm.refresh_field("scan_barcode");
				frm.events.focus_scan(frm);
			});
	},

	add_count(frm, d, qty) {
		let row = (frm.doc.items || []).find((r) => r.item_code === d.item_code);
		if (!row) {
			row = (frm.doc.items || []).find((r) => !r.item_code);
		}
		if (!row) {
			row = frm.add_child("items");
		}
		frappe.model.set_value(row.doctype, row.name, {
			item_code: d.item_code,
			item_name: d.item_name,
			stock_uom: d.stock_uom,
			barcode: d.barcode || "",
			qty: flt(row.qty) + qty,
		});
		frm.refresh_field("items");
		frappe.show_alert({ message: __("{0}: {1} {2}", [d.item_code, flt(row.qty), d.stock_uom]), indicator: "green" }, 2);
	},

	add_exception(frm, d, qty) {
		let row = (frm.doc.exceptions || []).find((r) => r.item_code === d.item_code && r.issue === d.issue);
		if (!row) {
			row = frm.add_child("exceptions", { item_code: d.item_code, item_name: d.item_name, issue: d.issue, qty: 0 });
		}
		row.qty = flt(row.qty) + flt(qty);
		frm.refresh_field("exceptions");
	},

	load_items(frm) {
		frappe.prompt(
			[
				{ fieldname: "item_group", fieldtype: "Link", options: "Item Group", label: __("Item Group (optional)") },
				{
					fieldname: "only_with_stock",
					fieldtype: "Check",
					label: __("Only items the system holds stock for"),
					default: 1,
				},
			],
			(values) => {
				frappe
					.call({
						method: `${SHEET_METHOD}.get_items_for_sheet`,
						args: { stock_count: frm.doc.stock_count, ...values },
						freeze: true,
					})
					.then((r) => {
						const have = new Set((frm.doc.items || []).map((x) => x.item_code));
						let added = 0;
						(r.message || []).forEach((it) => {
							if (have.has(it.item_code)) return;
							frm.add_child("items", { ...it, qty: null });
							added++;
						});
						frm.refresh_field("items");
						frappe.show_alert({ message: __("{0} items loaded. Enter the counted qty for each.", [added]), indicator: "green" });
					});
			},
			__("Load Items To Count"),
			__("Load")
		);
	},
});

frappe.ui.form.on("Stock Sheet Item", {
	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_code || !frm.doc.stock_count) return;
		frappe
			.call({
				method: `${SHEET_METHOD}.resolve_item`,
				args: { stock_count: frm.doc.stock_count, item_code: row.item_code },
			})
			.then((r) => {
				const d = r.message || {};
				if (d.issue) {
					frm.events.add_exception(frm, d, flt(row.qty));
					frm.get_field("items").grid.grid_rows_by_docname[cdn].remove();
					frappe.msgprint({
						title: __("Not counted"),
						message: __("{0}: {1}. It has been logged under 'Items Not Counted On This Sheet'.", [d.item_code, d.issue]),
						indicator: "orange",
					});
				}
			});
	},
});
