app_name = "xcount"
app_title = "XCount"
app_publisher = "XLevel Retail Systems Nigeria Ltd"
app_description = "Multi-counter stock count and reconciliation (non-batch items)"
app_email = "support@xlevelretail.com"
app_license = "MIT"

required_apps = ["erpnext"]

after_install = "xcount.install.after_install"

# Blocks stock movements dated after a count's cut-off while the count is open
# (only for counts with "Freeze warehouse" ticked).
doc_events = {
	"Stock Ledger Entry": {
		"validate": "xcount.events.stock_ledger.check_count_freeze",
	}
}
