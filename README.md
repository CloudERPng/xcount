## XCount

Multi-counter stock counts for ERPNext v15. Many people count on many Stock
Sheets; a Stock Count merges them, shows expected against counted for every
item in the warehouse, and posts one Stock Reconciliation at the cut-off.

**Scope: non-batch, non-serial items only.** Batch and serial tracked items are
refused on sheets and listed as exceptions on the count.

### How a count runs

1. **Create a Stock Count**: company, warehouse, cut-off date and time.
   Optional scope (item group and/or brand), variance tolerance, and
   "Freeze Warehouse While Counting" (on by default).
2. **Start Counting.** From here the warehouse, cut-off and scope are locked.
   If freeze is on, stock movements in that warehouse dated after the cut-off
   are blocked (for items in scope) until the count is posted or cancelled.
3. **Counters fill Stock Sheets** linked to the count, one per person or zone.
   Scan barcodes (pack barcodes such as cartons are converted to the stock
   unit) or type items and quantities. "Load Items" pre-fills a sheet with
   items to count, quantities blank. Sheets never show system quantities.
   Disabled, batch/serial tracked, non-stock, template and out-of-scope items
   are moved to "Items Not Counted On This Sheet" with a warning.
4. **Coverage panel** on the count shows how many items holding stock have
   been counted, by counter, and the highest-value items not counted yet.
5. **Build Review.** Merges all submitted sheets. Every item in scope with
   stock at the cut-off (positive or negative) is pulled in; anything not
   counted is set to zero. Each line shows expected qty, counted qty, variance,
   values and the sheets it came from. Lines over tolerance are flagged and
   sorted to the top.
6. **Recount.** "Recount Flagged Lines" (or selected lines) creates a blind
   sheet in the next recount round, ideally for a different counter. The
   recount figure replaces the first count; both are kept.
7. **Valuation rates.** Counted items with no valuation rate in the system
   must be given one ("Enter Missing Rates") before posting. A suggested rate
   (last purchase, else item valuation or standard rate) is shown for
   reference only. Lines that already have a rate cannot be revalued here.
8. **Reasons.** Every flagged line needs a variance reason (Stock Count Reason
   list, editable).
9. **Submit** (Stock Manager). Posting is refused if: sheets changed since the
   review, draft sheets exist, rates or reasons are missing, the cut-off is in
   the future, or back-dated entries changed stock at the cut-off since the
   review. A Stock Reconciliation is created and submitted at the cut-off.
   ERPNext drops unchanged lines from the reconciliation; the Stock Count keeps
   the full record.
10. **Cancel** the Stock Count to cancel its reconciliation and release the
    sheets.

### Reports and print

- **Stock Count Variance**: line detail, or grouped by item group, reason,
  count or warehouse with gains, losses, net variance and shrinkage %.
- **Counter Accuracy**: per counter, items counted, recounted and overturned
  by recount, and accuracy %.
- **Stock Count Certificate** print format with sign-off lines.

### Roles

- Stock User: create and submit Stock Sheets. Can see a Stock Count's header
  but not its lines, values or coverage.
- Stock Manager: everything, including building the review and posting.

### Upgrading from 1.x

`bench migrate` runs `xcount.patches.v2_0.retire_legacy_doctypes`, which
removes the old "Get Stock Count Sheets" customisation from Stock
Reconciliation and removes Inventory Reconciliation. If a site has
Inventory Reconciliation records, they are kept read-only instead of deleted
so their ledger entries still open. Existing Stock Sheets stay as they are.

### Testing

`xcount/tests/e2e_flow.py` runs the whole flow (about 50 checks) on a
throwaway site. It refuses to run unless `allow_tests` is set in the site
config. Never run it on a live site.

#### License

MIT
