# Copyright (c) 2026, XLevel Retail Systems Nigeria Ltd and contributors
# For license information, please see license.txt
"""Stock Count: the review document that merges many Stock Sheets for one
warehouse and posts a single Stock Reconciliation at the cut-off.

Flow: Draft -> Counting -> Review -> Posted (submit) -> Cancelled.
Covers non-batch, non-serial items only.
"""

import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, now_datetime

from xcount.count_utils import (
	ISSUE_SCOPE,
	combine,
	get_balances_at,
	get_issue,
	get_item_map,
	get_movements_after,
	get_scope_item_groups,
	suggested_rate,
)

OPEN = ("Counting", "Review")


class StockCount(Document):
	# ------------------------------------------------------------- lifecycle
	def validate(self):
		if self.docstatus == 0 and self.status not in ("Draft", "Counting", "Review"):
			self.status = "Draft"
		if flt(self.tolerance_pct) < 0 or flt(self.tolerance_value) < 0:
			frappe.throw(_("Tolerances cannot be negative."))
		if self.warehouse and frappe.db.get_value("Warehouse", self.warehouse, "is_group"):
			frappe.throw(_("Pick a single warehouse, not a group warehouse."))
		if self.warehouse and frappe.db.get_value("Warehouse", self.warehouse, "company") != self.company:
			frappe.throw(_("Warehouse {0} does not belong to {1}.").format(self.warehouse, self.company))
		self.validate_no_overlap()
		self.lock_settings_once_counting()
		for row in self.items:
			self.compute_line(row)
		self.set_totals()

	def validate_no_overlap(self):
		"""Only one open count per warehouse, otherwise sheets and freezes clash."""
		if self.status not in OPEN:
			return
		other = frappe.db.get_value(
			"Stock Count",
			{
				"warehouse": self.warehouse,
				"docstatus": 0,
				"status": ["in", list(OPEN)],
				"name": ["!=", self.name],
			},
		)
		if other:
			frappe.throw(_("Stock Count {0} is already open for {1}.").format(other, self.warehouse))

	def lock_settings_once_counting(self):
		if self.is_new() or self.status == "Draft":
			return
		before = self.get_doc_before_save()
		if not before:
			return
		for field in ("warehouse", "company", "posting_date", "posting_time", "item_group", "brand"):
			if str(before.get(field) or "") != str(self.get(field) or ""):
				frappe.throw(
					_("{0} cannot be changed after counting has started.").format(self.meta.get_label(field))
				)

	def before_submit(self):
		if self.status != "Review" or not self.items:
			frappe.throw(_("Build the review before posting."))
		if self.review_stale:
			frappe.throw(_("Sheets have changed since the review was built. Rebuild the review first."))
		if combine(self.posting_date, self.posting_time) > now_datetime():
			frappe.throw(_("The cut-off is in the future. Post after the cut-off has passed."))

		drafts = frappe.get_all("Stock Sheet", filters={"stock_count": self.name, "docstatus": 0}, pluck="name")
		if drafts:
			frappe.throw(
				_("Submit or delete these draft sheets first: {0}").format(", ".join(drafts[:20]))
			)

		missing = [r.item_code for r in self.items if r.needs_rate and flt(r.valuation_rate) <= 0]
		if missing:
			frappe.throw(
				_("Enter a valuation rate for {0} item(s) with no rate: {1}").format(
					len(missing), ", ".join(missing[:20])
				),
				title=_("Valuation rate required"),
			)

		no_reason = [r.item_code for r in self.items if r.flagged and not r.reason_code]
		if no_reason:
			frappe.throw(
				_("Give a variance reason for {0} flagged line(s): {1}").format(
					len(no_reason), ", ".join(no_reason[:20])
				),
				title=_("Reason required"),
			)

		self.check_expected_unchanged()
		self.status = "Posted"

	def on_submit(self):
		self.post_reconciliation()
		frappe.db.set_value(
			"Stock Sheet",
			{"stock_count": self.name, "docstatus": 1},
			"reconciled",
			1,
		)

	def before_cancel(self):
		# submitted sheets link here; they are released, not cancelled
		self.ignore_linked_doctypes = ("Stock Sheet", "Stock Reconciliation")

	def on_cancel(self):
		if self.stock_reconciliation:
			sr = frappe.get_doc("Stock Reconciliation", self.stock_reconciliation)
			if sr.docstatus == 1:
				sr.flags.ignore_permissions = True
				sr.cancel()
		frappe.db.set_value("Stock Sheet", {"stock_count": self.name, "docstatus": 1}, "reconciled", 0)
		self.db_set("status", "Cancelled")

	def on_trash(self):
		if frappe.db.exists("Stock Sheet", {"stock_count": self.name, "docstatus": 1}):
			frappe.throw(_("Cancel the submitted sheets of this count before deleting it."))

	# ------------------------------------------------------------- actions
	@frappe.whitelist()
	def start_counting(self):
		self.check_permission("write")
		if self.status != "Draft":
			frappe.throw(_("Counting has already started."))
		self.status = "Counting"
		self.save()
		return self.status

	@frappe.whitelist()
	def build_review(self):
		self.check_permission("write")
		if self.docstatus != 0 or self.status not in OPEN:
			frappe.throw(_("Start counting before building the review."))

		old = {r.item_code: r for r in self.items}
		scope_groups = get_scope_item_groups(self.item_group)

		sheets = frappe.get_all(
			"Stock Sheet",
			filters={"stock_count": self.name, "docstatus": 1},
			fields=["name", "counted_by", "zone", "recount_round"],
			order_by="recount_round asc, name asc",
		)
		sheet_round = {s.name: cint(s.recount_round) for s in sheets}
		sheet_names = list(sheet_round)

		# item -> round -> qty, item -> sheets
		by_round = defaultdict(lambda: defaultdict(float))
		sources = defaultdict(list)
		lines_per_sheet = defaultdict(int)
		if sheet_names:
			for row in frappe.get_all(
				"Stock Sheet Item",
				filters={"parenttype": "Stock Sheet", "parent": ["in", sheet_names]},
				fields=["parent", "item_code", "qty"],
			):
				by_round[row.item_code][sheet_round[row.parent]] += flt(row.qty)
				if row.parent not in sources[row.item_code]:
					sources[row.item_code].append(row.parent)
				lines_per_sheet[row.parent] += 1

		balances = get_balances_at(self.warehouse, self.posting_date, self.posting_time)
		movements = get_movements_after(self.warehouse, self.posting_date, self.posting_time)

		universe = set(by_round) | {c for c, (qty, _r) in balances.items() if flt(qty) != 0}
		item_map = get_item_map(universe)

		self.set("items", [])
		self.set("exceptions", [])

		# exceptions logged on sheets
		if sheet_names:
			agg = {}
			for ex in frappe.get_all(
				"Stock Sheet Exception",
				filters={"parenttype": "Stock Sheet", "parent": ["in", sheet_names]},
				fields=["parent", "item_code", "item_name", "issue", "qty"],
			):
				key = (ex.item_code or ex.item_name, ex.issue)
				if key not in agg:
					agg[key] = frappe._dict(ex, qty=0, sources=[])
				agg[key].qty += flt(ex.qty)
				agg[key].sources.append(ex.parent)
			for (key, issue), ex in sorted(agg.items(), key=lambda kv: str(kv[0])):
				self.append(
					"exceptions",
					{
						"item_code": ex.item_code,
						"item_name": ex.item_name,
						"issue": issue,
						"counted_qty": ex.qty,
						"system_qty": balances.get(ex.item_code, (0, 0))[0] if ex.item_code else 0,
						"source": ", ".join(sorted(set(ex.sources)))[:140],
					},
				)

		lines = []
		for code in universe:
			item = item_map.get(code)
			expected_qty, current_rate = balances.get(code, (0.0, 0.0))
			issue = get_issue(item, scope_groups, self.brand)
			if issue:
				# outside the scope and not counted: simply not part of this count
				if issue == ISSUE_SCOPE and code not in by_round:
					continue
				# counted on a sheet before the item changed: still show it
				already = any(e.item_code == code for e in self.exceptions)
				if not already:
					self.append(
						"exceptions",
						{
							"item_code": code if item else None,
							"item_name": (item or {}).get("item_name") or code,
							"issue": issue,
							"counted_qty": sum(by_round[code].values()) if code in by_round else 0,
							"system_qty": expected_qty,
							"source": _("System") if code not in by_round else ", ".join(sources[code])[:140],
						},
					)
				continue

			rounds = by_round.get(code)
			counted = bool(rounds)
			if counted:
				final_round = max(rounds)
				counted_qty = rounds[final_round]
				original_qty = rounds.get(0, counted_qty)
				recounted = final_round > 0
			else:
				counted_qty = original_qty = 0.0
				recounted = False

			prev = old.get(code)
			row = frappe._dict(
				item_code=code,
				item_name=item.item_name,
				item_group=item.item_group,
				stock_uom=item.stock_uom,
				counted=cint(counted),
				recounted=cint(recounted),
				expected_qty=expected_qty,
				counted_qty=counted_qty,
				original_qty=original_qty,
				moved_after_cutoff=movements.get(code, 0),
				current_valuation_rate=current_rate,
				suggested_rate=suggested_rate(item),
				reason_code=prev.reason_code if prev else None,
				valuation_rate=flt(prev.valuation_rate) if prev else 0,
				sources=", ".join(sources.get(code, [])),
			)
			self.compute_line(row)
			lines.append(row)

		# flagged first, then biggest value impact
		lines.sort(key=lambda r: (-cint(r.flagged), -abs(flt(r.variance_value)), r.item_code))
		for row in lines:
			self.append("items", row)

		self.set("sheets", [])
		for s in sheets:
			self.append(
				"sheets",
				{
					"stock_sheet": s.name,
					"counted_by": s.counted_by,
					"zone": s.zone,
					"recount_round": s.recount_round,
					"lines": lines_per_sheet.get(s.name, 0),
				},
			)

		self.status = "Review"
		self.review_stale = 0
		self.review_built_on = now_datetime()
		self.save()

		drafts = frappe.db.count("Stock Sheet", {"stock_count": self.name, "docstatus": 0})
		return {"lines": len(self.items), "draft_sheets": drafts, "sheets": len(sheets)}

	@frappe.whitelist()
	def create_recount(self, counted_by=None, zone=None, item_codes=None):
		"""New blind sheet for the flagged lines (or the given items), in the next recount round."""
		self.check_permission("write")
		if self.status != "Review":
			frappe.throw(_("Build the review first."))
		if isinstance(item_codes, str):
			item_codes = json.loads(item_codes)
		codes = item_codes or [r.item_code for r in self.items if r.flagged]
		if not codes:
			frappe.throw(_("No flagged lines to recount."))

		current = frappe.db.sql(
			"select max(recount_round) from `tabStock Sheet` where stock_count=%s and docstatus < 2",
			self.name,
		)[0][0]
		names = {r.item_code: r.item_name for r in self.items}
		sheet = frappe.new_doc("Stock Sheet")
		sheet.update(
			{
				"stock_count": self.name,
				"counted_by": counted_by or frappe.session.user,
				"zone": zone or _("Recount"),
				"is_recount": 1,
				"recount_round": cint(current) + 1,
			}
		)
		for code in codes:
			sheet.append("items", {"item_code": code, "item_name": names.get(code)})
		sheet.insert()
		return sheet.name

	@frappe.whitelist()
	def set_missing_rates(self, rates):
		"""rates: {item_code: rate} for lines that have no valuation rate."""
		self.check_permission("write")
		if isinstance(rates, str):
			rates = json.loads(rates)
		for row in self.items:
			if row.needs_rate and row.item_code in rates:
				row.valuation_rate = flt(rates[row.item_code])
		self.save()
		return self.missing_rate_lines

	@frappe.whitelist()
	def get_coverage(self):
		"""How much of the warehouse (in scope) has been counted so far."""
		self.check_permission("read")
		scope_groups = get_scope_item_groups(self.item_group)
		balances = get_balances_at(self.warehouse, self.posting_date, self.posting_time)
		with_stock = {c: v for c, v in balances.items() if flt(v[0]) != 0}

		sheets = frappe.get_all(
			"Stock Sheet",
			filters={"stock_count": self.name, "docstatus": ["<", 2]},
			fields=["name", "counted_by", "zone", "docstatus", "recount_round", "total_qty", "modified"],
			order_by="modified desc",
		)
		submitted = [s.name for s in sheets if s.docstatus == 1]
		counted = set()
		lines_per_sheet = defaultdict(int)
		if sheets:
			for row in frappe.get_all(
				"Stock Sheet Item",
				filters={"parenttype": "Stock Sheet", "parent": ["in", [s.name for s in sheets]]},
				fields=["parent", "item_code"],
			):
				lines_per_sheet[row.parent] += 1
				if row.parent in submitted:
					counted.add(row.item_code)

		item_map = get_item_map(set(with_stock) | counted)
		countable = {
			c for c in with_stock if not get_issue(item_map.get(c), scope_groups, self.brand)
		}
		done = countable & counted
		pending = sorted(
			(
				{
					"item_code": c,
					"item_name": item_map[c].item_name,
					"value": flt(with_stock[c][0]) * flt(with_stock[c][1]),
				}
				for c in countable - counted
			),
			key=lambda d: -abs(d["value"]),
		)
		by_counter = defaultdict(lambda: {"sheets": 0, "submitted": 0, "lines": 0})
		for s in sheets:
			b = by_counter[s.counted_by]
			b["sheets"] += 1
			b["submitted"] += cint(s.docstatus == 1)
			b["lines"] += lines_per_sheet.get(s.name, 0)

		return {
			"items_with_stock": len(countable),
			"counted_with_stock": len(done),
			"counted_without_stock": len(counted - set(with_stock)),
			"pct": round(100.0 * len(done) / len(countable), 1) if countable else 100.0,
			"pending_value": sum(d["value"] for d in pending),
			"pending": pending[:30],
			"pending_total": len(pending),
			"sheets": [
				dict(s, lines=lines_per_sheet.get(s.name, 0), status=("Submitted" if s.docstatus else "Draft"))
				for s in sheets
			],
			"counters": [dict(user=k, **v) for k, v in sorted(by_counter.items())],
		}

	# ------------------------------------------------------------- internals
	def mark_review_stale(self):
		if self.docstatus == 0 and self.status == "Review":
			self.db_set("review_stale", 1)

	def compute_line(self, row):
		rate_known = flt(row.current_valuation_rate) > 0
		row.needs_rate = cint(flt(row.counted_qty) > 0 and not rate_known)
		if not row.needs_rate:
			# only lines without a rate can be given one; everything else keeps its rate
			row.valuation_rate = flt(row.current_valuation_rate)
		row.variance_qty = flt(row.counted_qty) - flt(row.expected_qty)
		row.expected_value = flt(row.expected_qty) * flt(row.current_valuation_rate)
		row.counted_value = flt(row.counted_qty) * flt(row.valuation_rate)
		row.variance_value = flt(row.counted_value) - flt(row.expected_value)
		row.flagged = cint(self.is_over_tolerance(row))

	def is_over_tolerance(self, row):
		if abs(flt(row.variance_qty)) < 1e-9:
			return False
		tol_pct, tol_value = flt(self.tolerance_pct), flt(self.tolerance_value)
		if not tol_pct and not tol_value:
			return True
		if tol_pct:
			base = abs(flt(row.expected_qty))
			pct = 100.0 if not base else abs(flt(row.variance_qty)) * 100.0 / base
			if pct > tol_pct:
				return True
		if tol_value and abs(flt(row.variance_value)) > tol_value:
			return True
		return False

	def set_totals(self):
		items = self.items
		self.total_lines = len(items)
		self.counted_lines = sum(1 for r in items if r.counted)
		self.uncounted_lines = self.total_lines - self.counted_lines
		self.flagged_lines = sum(1 for r in items if r.flagged)
		self.missing_rate_lines = sum(1 for r in items if r.needs_rate and flt(r.valuation_rate) <= 0)
		self.expected_value = sum(flt(r.expected_value) for r in items)
		self.counted_value = sum(flt(r.counted_value) for r in items)
		self.gain_value = sum(flt(r.variance_value) for r in items if flt(r.variance_value) > 0)
		self.loss_value = sum(flt(r.variance_value) for r in items if flt(r.variance_value) < 0)
		self.net_variance_value = flt(self.gain_value) + flt(self.loss_value)

	def check_expected_unchanged(self):
		"""Back-dated entries posted after the review would change the variance the
		reviewer approved. Refuse to post until the review is rebuilt."""
		balances = get_balances_at(self.warehouse, self.posting_date, self.posting_time)
		changed = [
			r.item_code
			for r in self.items
			if abs(flt(balances.get(r.item_code, (0, 0))[0]) - flt(r.expected_qty)) > 1e-6
		]
		if changed:
			frappe.throw(
				_("Stock at the cut-off has changed since the review for: {0}. Rebuild the review.").format(
					", ".join(changed[:20])
				)
			)

	def post_reconciliation(self):
		rows = [
			r
			for r in self.items
			if abs(flt(r.variance_qty)) > 1e-9
			or (r.needs_rate and abs(flt(r.valuation_rate) - flt(r.current_valuation_rate)) > 1e-9)
		]
		if not rows:
			self.db_set("remarks", ((self.remarks or "") + "\n" + _("No differences. Nothing posted.")).strip())
			return

		sr = frappe.new_doc("Stock Reconciliation")
		sr.update(
			{
				"company": self.company,
				"purpose": "Stock Reconciliation",
				"posting_date": self.posting_date,
				"posting_time": self.posting_time,
				"set_posting_time": 1,
				"expense_account": self.expense_account
				or frappe.get_cached_value("Company", self.company, "stock_adjustment_account"),
				"cost_center": self.cost_center
				or frappe.get_cached_value("Company", self.company, "cost_center"),
			}
		)
		for r in rows:
			sr.append(
				"items",
				{
					"item_code": r.item_code,
					"warehouse": self.warehouse,
					"qty": flt(r.counted_qty),
					"valuation_rate": flt(r.valuation_rate),
				},
			)
		sr.flags.ignore_permissions = True
		sr.flags.xcount_stock_count = self.name
		sr.insert()
		sr.submit()
		self.db_set("stock_reconciliation", sr.name)
