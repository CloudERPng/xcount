"""End-to-end check of the stock count flow on a THROWAWAY site.

It runs the setup wizard if needed, creates a company, items and stock, then
counts, recounts, posts and cancels. Never run it on a live site: it refuses
unless the site config has "allow_tests": true.

    bench --site test.local set-config allow_tests true
    bench --site test.local execute xcount.tests.e2e_flow.run
"""
import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

def setup_data():
	if not frappe.db.exists("Company", "Test Retail"):
		from frappe.desk.page.setup_wizard.setup_wizard import setup_complete
		setup_complete({
			"language": "English", "country": "Nigeria", "timezone": "Africa/Lagos", "currency": "NGN",
			"full_name": "Admin", "email": "admin@example.com", "password": "admin",
			"company_name": "Test Retail", "company_abbr": "TR", "chart_of_accounts": "Standard",
			"fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31", "setup_demo": 0,
		})
	frappe.set_user("Administrator")
	wh = frappe.db.get_value("Warehouse", {"company": "Test Retail", "warehouse_name": "Stores"})
	print("warehouse", wh)
	if not frappe.db.exists("Item Group", "Drinks"):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": "Drinks", "parent_item_group": "All Item Groups"}).insert()
	items = [
		# code, group, extra
		("COKE", "Drinks", {}),
		("FANTA", "Drinks", {}),
		("WATER", "Drinks", {}),
		("RICE", "Products", {}),
		("BEANS", "Products", {}),
		("NEG", "Products", {}),          # will go negative
		("OLDITEM", "Products", {}),      # will be disabled with stock
		("BATCHY", "Products", {"has_batch_no": 1, "create_new_batch": 1}),
		("NEWITEM", "Products", {}),      # never received, found on count -> needs rate
		("NOSTOCK", "Products", {}),      # no stock, not counted
	]
	for code, group, extra in items:
		if not frappe.db.exists("Item", code):
			d = {"doctype": "Item", "item_code": code, "item_name": code.title(), "item_group": group,
				"stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": 0}
			d.update(extra)
			frappe.get_doc(d).insert()
	# carton barcode for COKE (12 per carton) and unit barcode
	coke = frappe.get_doc("Item", "COKE")
	if not coke.barcodes:
		if not frappe.db.exists("UOM", "Carton"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Carton"}).insert()
		coke.append("uoms", {"uom": "Carton", "conversion_factor": 12})
		coke.append("barcodes", {"barcode": "5000112", "uom": "Nos"})
		coke.append("barcodes", {"barcode": "5000112999", "uom": "Carton"})
		coke.save()
	frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)
	if not frappe.db.exists("Stock Entry", {"remarks": "xcount-seed"}):
		se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": "Test Retail",
			"posting_date": add_days(nowdate(), -10), "set_posting_time": 1, "remarks": "xcount-seed", "items": []})
		for code, qty, rate in [("COKE", 100, 200), ("FANTA", 50, 180), ("WATER", 40, 100), ("RICE", 20, 50000),
			("BEANS", 30, 40000), ("OLDITEM", 5, 1000), ("BATCHY", 10, 500)]:
			se.append("items", {"item_code": code, "qty": qty, "basic_rate": rate, "t_warehouse": wh, "conversion_factor": 1, "uom": "Nos"})
		se.insert(); se.submit()
		iss = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": "Test Retail",
			"posting_date": add_days(nowdate(), -5), "set_posting_time": 1, "remarks": "xcount-seed2",
			"items": [{"item_code": "NEG", "qty": 3, "s_warehouse": wh, "basic_rate": 0, "allow_zero_valuation_rate": 1, "conversion_factor": 1, "uom": "Nos"}]})
		iss.insert(); iss.submit()
	frappe.db.set_value("Item", "OLDITEM", "disabled", 1)
	frappe.db.commit()
	from xcount.count_utils import get_balances_at
	print(sorted(get_balances_at(wh, nowdate(), "23:59:59").items()))

WH = "Stores - TR"
log = []


def ok(cond, msg):
	log.append(("PASS " if cond else "FAIL ") + msg)
	if not cond:
		print("FAIL", msg)


def expect_error(fn, contains, msg):
	try:
		fn()
		ok(False, f"{msg} (no error raised)")
	except Exception as e:
		ok(contains.lower() in str(e).lower(), f"{msg} -> {str(e)[:160]}")
	frappe.clear_messages()


def counter_user():
	email = "counter@example.com"
	if not frappe.db.exists("User", email):
		u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "Counter", "send_welcome_email": 0})
		u.append("roles", {"role": "Stock User"})
		u.insert(ignore_permissions=True)
	return email


def sheet(count, counted_by, zone, rows, exceptions=None, submit=True):
	s = frappe.new_doc("Stock Sheet")
	s.update({"stock_count": count, "counted_by": counted_by, "zone": zone})
	for code, qty in rows:
		s.append("items", {"item_code": code, "qty": qty})
	for code, issue, qty in exceptions or []:
		s.append("exceptions", {"item_code": code, "issue": issue, "qty": qty})
	s.insert()
	if submit:
		s.submit()
	return s


def cleanup():
	frappe.set_user("Administrator")
	for name in frappe.get_all("Stock Count", filters={"docstatus": 1}, pluck="name"):
		frappe.get_doc("Stock Count", name).cancel()
	for name in frappe.get_all("Stock Sheet", filters={"docstatus": 1}, pluck="name"):
		frappe.get_doc("Stock Sheet", name).cancel()
	for dt in ("Stock Sheet", "Stock Count"):
		for name in frappe.get_all(dt, pluck="name"):
			frappe.delete_doc(dt, name, force=True)
	frappe.db.commit()


def _main():
	import traceback
	try:
		cleanup()
		_run()
	except Exception:
		traceback.print_exc()
		print("\n".join(log))


def _run():
	frappe.set_user("Administrator")
	frappe.flags.mute_messages = True
	cutoff = add_to_date(now_datetime(), minutes=-30)

	sc = frappe.get_doc({
		"doctype": "Stock Count", "company": "Test Retail", "warehouse": WH,
		"posting_date": cutoff.date(), "posting_time": cutoff.strftime("%H:%M:%S"),
		"freeze_warehouse": 1, "tolerance_pct": 5,
	}).insert()
	ok(sc.status == "Draft", "new count is Draft")
	sc.start_counting()
	ok(sc.status == "Counting", "start counting")

	frappe.db.commit()
	# second open count for the same warehouse is refused
	def second():
		d = frappe.get_doc({"doctype": "Stock Count", "company": "Test Retail", "warehouse": WH,
			"posting_date": nowdate(), "posting_time": "00:00:00"}).insert()
		d.start_counting()
	expect_error(second, "already open", "one open count per warehouse")
	frappe.db.rollback()
	sc.reload()

	# resolve_item: carton barcode converts, disabled + batch flagged
	from xcount.xcount.doctype.stock_sheet.stock_sheet import resolve_item, get_items_for_sheet
	r = resolve_item(sc.name, search_value="5000112999")
	ok(r["item_code"] == "COKE" and r["conversion_factor"] == 12 and not r["issue"], f"carton barcode -> {r}")
	ok(resolve_item(sc.name, item_code="OLDITEM")["issue"] == "Disabled item", "disabled item flagged")
	ok("Batch" in resolve_item(sc.name, item_code="BATCHY")["issue"], "batch item flagged")
	ok(resolve_item(sc.name, search_value="nope").get("not_found"), "unknown barcode")
	loaded = [d["item_code"] for d in get_items_for_sheet(sc.name)]
	ok("OLDITEM" not in loaded and "BATCHY" not in loaded and "COKE" in loaded and "NEG" in loaded, f"load items {loaded}")

	# sheets. a counter (Stock User) does sheet A
	cu = counter_user()
	frappe.set_user(cu)
	a = sheet(sc.name, cu, "Aisle 1", [("COKE", 96), ("FANTA", 50), ("OLDITEM", 2), ("BATCHY", 3), ("NEWITEM", 4)])
	ok(len(a.items) == 3 and len(a.exceptions) == 2, f"sheet A screened: items={[i.item_code for i in a.items]} ex={[(e.item_code, e.issue) for e in a.exceptions]}")
	ok(a.total_qty == 150, f"sheet total {a.total_qty}")
	# counter cannot see review lines (permlevel 1)
	sc_as_counter = frappe.get_doc("Stock Count", sc.name)
	ok(not frappe.has_permission("Stock Count", "write", sc_as_counter), "counter cannot edit the count")
	perm_levels = sc_as_counter.get_permlevel_access("read")
	ok(1 not in perm_levels, f"counter has no level-1 read: {perm_levels}")
	frappe.set_user("Administrator")

	sheet(sc.name, "Administrator", "Aisle 2", [("COKE", 2), ("RICE", 20), ("WATER", 30)])
	draft = sheet(sc.name, "Administrator", "Aisle 3", [("FANTA", 1)], submit=False)

	# coverage
	cov = sc.get_coverage()
	ok(cov["items_with_stock"] == 6 and cov["counted_with_stock"] == 4, f"coverage {cov['counted_with_stock']}/{cov['items_with_stock']} pct={cov['pct']} pending={[p['item_code'] for p in cov['pending']]}")

	frappe.db.commit()
	# freeze: movement after cut-off is blocked, before cut-off allowed
	def issue_after():
		se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": "Test Retail",
			"items": [{"item_code": "RICE", "qty": 1, "s_warehouse": WH}]})
		se.insert(); se.submit()
	expect_error(issue_after, "being counted", "freeze blocks movement after cut-off")
	frappe.db.rollback()

	# review
	sc.reload()
	res = sc.build_review()
	sc.reload()
	lines = {r.item_code: r for r in sc.items}
	ok(set(lines) == {"COKE", "FANTA", "WATER", "RICE", "BEANS", "NEG", "NEWITEM"}, f"review lines {sorted(lines)}")
	ok(res["draft_sheets"] == 1, "draft sheet reported")
	ok(lines["COKE"].counted_qty == 98 and lines["COKE"].expected_qty == 100 and not lines["COKE"].flagged, "COKE 98 vs 100, 2% within tolerance")
	ok(lines["WATER"].flagged and lines["WATER"].variance_qty == -10, "WATER flagged")
	ok(lines["BEANS"].counted == 0 and lines["BEANS"].counted_qty == 0 and lines["BEANS"].expected_qty == 30, "uncounted BEANS set to zero")
	ok(lines["NEG"].expected_qty == -3 and lines["NEG"].counted_qty == 0 and lines["NEG"].variance_qty == 3, "negative NEG pulled in")
	ok(lines["NEWITEM"].needs_rate == 1 and lines["NEWITEM"].expected_qty == 0, "NEWITEM needs a rate")
	ok("NOSTOCK" not in lines and "BATCHY" not in lines and "OLDITEM" not in lines, "batch/disabled/no-stock excluded")
	ex = {(e.item_code, e.issue) for e in sc.exceptions}
	ok(("OLDITEM", "Disabled item") in ex and any(c == "BATCHY" for c, _ in ex), f"exceptions {ex}")
	ok(sc.missing_rate_lines == 1 and sc.uncounted_lines == 2, f"totals missing={sc.missing_rate_lines} uncounted={sc.uncounted_lines} flagged={sc.flagged_lines}")
	exp_loss = sum(min(0, (r.counted_qty - r.expected_qty)) * r.current_valuation_rate for r in sc.items)
	ok(round(sc.loss_value) == round(exp_loss) and sc.net_variance_value == sc.gain_value + sc.loss_value, f"loss {sc.loss_value} vs {exp_loss}")

	# posting blocked: draft sheet, rates, reasons
	expect_error(lambda: frappe.get_doc("Stock Count", sc.name).submit(), "draft sheets", "draft sheets block posting")
	frappe.delete_doc("Stock Sheet", draft.name)
	sc.reload()
	expect_error(lambda: frappe.get_doc("Stock Count", sc.name).submit(), "valuation rate", "missing rate blocks posting")

	# recount flagged lines (blind sheet, round 1)
	rc_name = sc.create_recount(counted_by="Administrator", zone="Recount 1")
	rc = frappe.get_doc("Stock Sheet", rc_name)
	ok(rc.recount_round == 1 and rc.is_recount and {i.item_code for i in rc.items} == {r.item_code for r in sc.items if r.flagged}, f"recount sheet items {[i.item_code for i in rc.items]}")
	for i in rc.items:
		i.qty = {"WATER": 40, "BEANS": 0, "NEG": 0, "NEWITEM": 4, "FANTA": 50}.get(i.item_code, i.qty)
	rc.save(); rc.submit()
	sc.reload()
	ok(sc.review_stale == 1, "review marked stale after new sheet")
	expect_error(lambda: frappe.get_doc("Stock Count", sc.name).submit(), "rebuild", "stale review blocks posting")
	sc.build_review(); sc.reload()
	lines = {r.item_code: r for r in sc.items}
	ok(lines["WATER"].counted_qty == 40 and lines["WATER"].original_qty == 30 and lines["WATER"].recounted and not lines["WATER"].flagged, "recount overrides WATER")

	# rates and reasons
	sc.set_missing_rates({"NEWITEM": 1500})
	sc.reload()
	ok(sc.missing_rate_lines == 0 and {r.item_code: r for r in sc.items}["NEWITEM"].valuation_rate == 1500, "rate set")
	# try to revalue a normal line: should be ignored
	for r in sc.items:
		if r.item_code == "COKE":
			r.valuation_rate = 1
	sc.save(); sc.reload()
	ok({r.item_code: r for r in sc.items}["COKE"].valuation_rate == 200, "cannot revalue a line that has a rate")
	expect_error(lambda: frappe.get_doc("Stock Count", sc.name).submit(), "reason", "reasons required")
	sc.reload()
	for r in sc.items:
		if r.flagged:
			r.reason_code = "Counting Error"
	sc.save()

	# backdated entry before cut-off changes expected -> must rebuild
	se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": "Test Retail",
		"posting_date": add_to_date(cutoff, hours=-2).date(), "posting_time": add_to_date(cutoff, hours=-2).strftime("%H:%M:%S"), "set_posting_time": 1,
		"items": [{"item_code": "FANTA", "qty": 5, "basic_rate": 180, "t_warehouse": WH}]})
	se.insert(); se.submit()
	expect_error(lambda: frappe.get_doc("Stock Count", sc.name).submit(), "changed since the review", "back-dated change blocks posting")
	sc.reload(); sc.build_review(); sc.reload()
	for r in sc.items:
		if r.flagged and not r.reason_code:
			r.reason_code = "Unrecorded Issue"
	sc.save()

	# post
	sc.reload(); sc.submit(); sc.reload()
	ok(sc.status == "Posted" and sc.stock_reconciliation, f"posted -> {sc.stock_reconciliation}")
	sr = frappe.get_doc("Stock Reconciliation", sc.stock_reconciliation)
	ok(sr.docstatus == 1 and str(sr.posting_date) == str(sc.posting_date), "SR submitted at cut-off")
	from xcount.count_utils import get_balances_at
	bal = get_balances_at(WH, nowdate(), "23:59:59")
	ok(bal["BEANS"][0] == 0 and bal["NEG"][0] == 0 and bal["WATER"][0] == 40 and bal["COKE"][0] == 98 and bal["NEWITEM"] == (4.0, 1500.0) and bal["FANTA"][0] == 50, f"balances after post {sorted(bal.items())}")
	ok(frappe.db.get_value("Stock Sheet", a.name, "reconciled") == 1, "sheets marked reconciled")
	frappe.db.commit()
	expect_error(lambda: frappe.get_doc("Stock Sheet", a.name).cancel(), "posted", "cannot cancel a sheet of a posted count")
	frappe.db.rollback()

	# freeze lifted after posting
	se2 = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": "Test Retail",
		"items": [{"item_code": "RICE", "qty": 1, "s_warehouse": WH}]})
	se2.insert(); se2.submit()
	ok(se2.docstatus == 1, "movement allowed after posting")
	se2.cancel()

	# reports + print
	from xcount.xcount.report.stock_count_variance.stock_count_variance import execute as variance
	for gb in ("Item", "Item Group", "Reason", "Stock Count"):
		cols, data, _m, _c, summary = variance(frappe._dict(company="Test Retail", group_by=gb))
		ok(len(data) > 0, f"variance report by {gb}: {len(data)} rows")
	from xcount.xcount.report.counter_accuracy.counter_accuracy import execute as accuracy
	cols, data = accuracy(frappe._dict(company="Test Retail"))[:2]
	ok(len(data) == 2, f"counter accuracy rows {[(d['counted_by'], d['items_counted'], d['overturned'], d['accuracy']) for d in data]}")
	html = frappe.get_print("Stock Count", sc.name, "Stock Count Certificate")
	ok("Stock Count Certificate" in html and "BEANS" in html, f"certificate renders ({len(html)} chars)")
	open("/tmp/certificate.html", "w").write(html)

	# cancel
	sc.reload(); sc.cancel(); sc.reload()
	ok(sc.status == "Cancelled" and frappe.db.get_value("Stock Reconciliation", sr.name, "docstatus") == 2, "cancel reverses SR")
	ok(frappe.db.get_value("Stock Sheet", a.name, "reconciled") == 0, "sheets released on cancel")
	bal = get_balances_at(WH, nowdate(), "23:59:59")
	ok(bal["BEANS"][0] == 30, "stock restored after cancel")

	frappe.db.commit()
	print("\n".join(log))
	print("FAILS:", sum(1 for l in log if l.startswith("FAIL")), "of", len(log))


def run():
	if not frappe.conf.get("allow_tests"):
		frappe.throw("Refusing to run: set allow_tests in site config. Use a throwaway site only.")
	setup_data()
	_main()
