// Copyright (c) 2026, XLevel Retail Systems Nigeria Ltd and contributors
// For license information, please see license.txt

frappe.ui.form.on("Stock Count", {
	setup(frm) {
		frm.set_query("warehouse", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("expense_account", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("reason_code", "items", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		frm.events.set_indicator(frm);
		frm.events.add_buttons(frm);
		frm.events.show_alerts(frm);
		frm.events.lock_fields(frm);
		if (["Counting", "Review"].includes(frm.doc.status) && frm.doc.docstatus === 0) {
			frm.events.render_coverage(frm);
		}
	},

	set_indicator(frm) {
		const colours = { Draft: "red", Counting: "orange", Review: "blue", Posted: "green", Cancelled: "grey" };
		if (frm.doc.status) frm.page.set_indicator(__(frm.doc.status), colours[frm.doc.status] || "grey");
	},

	lock_fields(frm) {
		const locked = frm.doc.status !== "Draft";
		["warehouse", "company", "posting_date", "posting_time", "item_group", "brand"].forEach((f) =>
			frm.set_df_property(f, "read_only", locked ? 1 : 0)
		);
		const grid = frm.get_field("items").grid;
		grid.cannot_add_rows = true;
		grid.wrapper.find(".grid-add-row, .grid-remove-rows").hide();
	},

	add_buttons(frm) {
		if (frm.is_new()) return;
		const d = frm.doc;
		if (d.docstatus === 0 && d.status === "Draft") {
			frm.add_custom_button(__("Start Counting"), () =>
				frm.call("start_counting").then(() => frm.reload_doc())
			).addClass("btn-primary");
		}
		if (d.docstatus === 0 && ["Counting", "Review"].includes(d.status)) {
			frm.add_custom_button(__("New Stock Sheet"), () =>
				frappe.new_doc("Stock Sheet", { stock_count: d.name })
			);
			const label = d.status === "Review" ? __("Rebuild Review") : __("Build Review");
			const btn = frm.add_custom_button(label, () => frm.events.build_review(frm));
			if (d.status === "Counting" || d.review_stale) btn.addClass("btn-primary");
		}
		if (d.docstatus === 0 && d.status === "Review") {
			frm.add_custom_button(__("Recount Flagged Lines"), () => frm.events.recount(frm, false), __("Recount"));
			frm.add_custom_button(__("Recount Selected Lines"), () => frm.events.recount(frm, true), __("Recount"));
			if (d.missing_rate_lines) {
				frm.add_custom_button(__("Enter Missing Rates"), () => frm.events.rates_dialog(frm)).addClass(
					"btn-primary"
				);
			}
		}
		if (d.stock_reconciliation) {
			frm.add_custom_button(__("Stock Reconciliation"), () =>
				frappe.set_route("Form", "Stock Reconciliation", d.stock_reconciliation)
			, __("View"));
		}
		if (!frm.is_new()) {
			frm.add_custom_button(__("Stock Sheets"), () =>
				frappe.set_route("List", "Stock Sheet", { stock_count: d.name })
			, __("View"));
		}
		if (d.docstatus === 1) {
			frm.add_custom_button(__("Variance Report"), () =>
				frappe.set_route("query-report", "Stock Count Variance", { company: d.company, stock_count: d.name })
			, __("View"));
		}
	},

	show_alerts(frm) {
		const d = frm.doc;
		frm.dashboard.clear_headline();
		if (d.docstatus !== 0) return;
		const msgs = [];
		if (d.review_stale) msgs.push(__("Sheets have changed since the review was built. Rebuild the review before posting."));
		if (d.missing_rate_lines)
			msgs.push(__("{0} line(s) have no valuation rate. Use Enter Missing Rates before posting.", [d.missing_rate_lines]));
		const no_reason = (d.items || []).filter((r) => r.flagged && !r.reason_code).length;
		if (d.status === "Review" && no_reason)
			msgs.push(__("{0} flagged line(s) need a variance reason, or a recount.", [no_reason]));
		if (msgs.length) frm.dashboard.set_headline_alert(msgs.join("<br>"), "orange");
	},

	build_review(frm) {
		const go = () =>
			frm.call({ method: "build_review", doc: frm.doc, freeze: true, freeze_message: __("Merging sheets...") }).then((r) => {
				frm.reload_doc();
				const m = r.message || {};
				let msg = __("{0} lines from {1} submitted sheet(s).", [m.lines, m.sheets]);
				if (m.draft_sheets) msg += " " + __("{0} draft sheet(s) are not included.", [m.draft_sheets]);
				frappe.show_alert({ message: msg, indicator: m.draft_sheets ? "orange" : "green" }, 8);
			});
		if (frm.is_dirty()) frm.save().then(go);
		else go();
	},

	recount(frm, selected_only) {
		let item_codes = null;
		if (selected_only) {
			const rows = frm.get_field("items").grid.get_selected_children();
			if (!rows.length) {
				frappe.msgprint(__("Tick the lines to recount first."));
				return;
			}
			item_codes = rows.map((r) => r.item_code);
		}
		frappe.prompt(
			[
				{
					fieldname: "counted_by",
					fieldtype: "Link",
					options: "User",
					label: __("Recount By"),
					description: __("Ideally not the person who did the first count"),
					reqd: 1,
				},
				{ fieldname: "zone", fieldtype: "Data", label: __("Zone / Area") },
			],
			(v) =>
				frm.call("create_recount", { ...v, item_codes }).then((r) => {
					frappe.show_alert({ message: __("Recount sheet {0} created", [r.message]), indicator: "green" });
					frappe.set_route("Form", "Stock Sheet", r.message);
				}),
			__("Create Recount Sheet"),
			__("Create")
		);
	},

	rates_dialog(frm) {
		const rows = (frm.doc.items || []).filter((r) => r.needs_rate);
		const dialog = new frappe.ui.Dialog({
			title: __("Valuation Rate Required"),
			size: "large",
			fields: [
				{
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"These items were counted but have no valuation rate in the system. Enter the rate to post them at. The suggested rate is for reference only."
					)}</p>`,
				},
				{
					fieldname: "rates",
					fieldtype: "Table",
					cannot_add_rows: true,
					cannot_delete_rows: true,
					in_place_edit: true,
					data: rows.map((r) => ({
						item_code: r.item_code,
						item_name: r.item_name,
						counted_qty: r.counted_qty,
						suggested_rate: r.suggested_rate,
						valuation_rate: r.valuation_rate || null,
					})),
					fields: [
						{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Item"), read_only: 1, in_list_view: 1, columns: 2 },
						{ fieldname: "item_name", fieldtype: "Data", label: __("Item Name"), read_only: 1, in_list_view: 1, columns: 3 },
						{ fieldname: "counted_qty", fieldtype: "Float", label: __("Counted"), read_only: 1, in_list_view: 1, columns: 1 },
						{ fieldname: "suggested_rate", fieldtype: "Currency", label: __("Suggested"), read_only: 1, in_list_view: 1, columns: 2 },
						{ fieldname: "valuation_rate", fieldtype: "Currency", label: __("Valuation Rate"), in_list_view: 1, columns: 2, reqd: 1 },
					],
				},
			],
			primary_action_label: __("Save Rates"),
			primary_action(values) {
				const rates = {};
				const missing = [];
				(values.rates || []).forEach((r) => {
					if (flt(r.valuation_rate) > 0) rates[r.item_code] = r.valuation_rate;
					else missing.push(r.item_code);
				});
				if (missing.length) {
					frappe.msgprint(__("Enter a rate above zero for: {0}", [missing.join(", ")]));
					return;
				}
				frm.call("set_missing_rates", { rates }).then(() => {
					dialog.hide();
					frm.reload_doc();
				});
			},
		});
		dialog.show();
	},

	render_coverage(frm) {
		const wrapper = frm.get_field("coverage_html").$wrapper;
		if (!wrapper || !wrapper.length) return;
		wrapper.html(`<div class="text-muted">${__("Loading coverage...")}</div>`);
		frm.call("get_coverage").then((r) => {
			const c = r.message;
			const esc = frappe.utils.escape_html;
			const bar = Math.min(100, c.pct);
			const fmt = (v) => format_currency(v, frappe.defaults.get_default("currency"));
			const counters = c.counters
				.map(
					(x) =>
						`<tr><td>${esc(x.user || "")}</td><td class="text-right">${x.sheets}</td><td class="text-right">${x.submitted}</td><td class="text-right">${x.lines}</td></tr>`
				)
				.join("");
			const pending = c.pending
				.map(
					(p) =>
						`<tr><td>${esc(p.item_code)}</td><td>${esc(p.item_name || "")}</td><td class="text-right">${fmt(p.value)}</td></tr>`
				)
				.join("");
			wrapper.html(`
				<div style="margin-bottom:12px">
					<div style="display:flex;justify-content:space-between;margin-bottom:4px">
						<b>${__("{0} of {1} items holding stock have been counted", [c.counted_with_stock, c.items_with_stock])}</b>
						<span>${c.pct}%</span>
					</div>
					<div style="height:10px;background:var(--gray-200);border-radius:5px;overflow:hidden">
						<div style="height:10px;width:${bar}%;background:#c8553d"></div>
					</div>
					<div class="text-muted small" style="margin-top:4px">
						${__("Based on submitted sheets. {0} more item(s) counted that the system shows no stock for.", [c.counted_without_stock])}
					</div>
				</div>
				<div class="row">
					<div class="col-md-5">
						<h6>${__("Counters")}</h6>
						<table class="table table-sm table-bordered small">
							<tr><th>${__("Counter")}</th><th class="text-right">${__("Sheets")}</th><th class="text-right">${__("Submitted")}</th><th class="text-right">${__("Lines")}</th></tr>
							${counters || `<tr><td colspan="4" class="text-muted">${__("No sheets yet")}</td></tr>`}
						</table>
					</div>
					<div class="col-md-7">
						<h6>${__("Not counted yet: {0} item(s), {1}", [c.pending_total, fmt(c.pending_value)])}</h6>
						<table class="table table-sm table-bordered small">
							<tr><th>${__("Item")}</th><th>${__("Name")}</th><th class="text-right">${__("System Value")}</th></tr>
							${pending || `<tr><td colspan="3" class="text-muted">${__("Everything holding stock has been counted")}</td></tr>`}
						</table>
						${c.pending_total > c.pending.length ? `<div class="text-muted small">${__("Showing the {0} highest value", [c.pending.length])}</div>` : ""}
					</div>
				</div>`);
		});
	},
});

frappe.ui.form.on("Stock Count Item", {
	valuation_rate(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.needs_rate) {
			frappe.model.set_value(cdt, cdn, "valuation_rate", row.current_valuation_rate);
			frappe.show_alert({ message: __("Only lines without a valuation rate can be given one."), indicator: "orange" });
		}
	},
});
