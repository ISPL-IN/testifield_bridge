import frappe
from frappe import _

# The doctypes the posting map writes (adapters/erpnext/src/map.ts). The
# same list drives the custom fields and the webhooks.
TF_DOCTYPES = [
    "Project", "Stock Entry", "Purchase Receipt", "Purchase Invoice",
    "Sales Invoice", "Journal Entry", "Payment Entry", "Warehouse", "Cost Center",
    "Purchase Order",     # an issued buy order (testifield#399)
]


@frappe.whitelist(methods=["POST"])     # the adapter posts (testifield#369)
def ping():
    """The test exchange's first step: is the bridge installed, which apps are here."""
    apps = frappe.get_installed_apps()
    return {
        "ok": True,
        "site": frappe.local.site,
        "bridge": frappe.get_attr("testifield_bridge.__version__"),
        "apps": {a: True for a in apps},
        "india_compliance": "india_compliance" in apps,
        "hrms": "hrms" in apps,
        "user": frappe.session.user,
        "roles": frappe.get_roles(),
    }


@frappe.whitelist(methods=["POST"])     # a tf_ref never rides in a logged URL (testifield#369)
def find_by_tf_ref(doctype, tf_ref):
    """The idempotency lookup, as a method so it works even where the list
    endpoint's filters are not granted."""
    from testifield_bridge.hr import HR_DOCTYPES, HR_USER
    if not isinstance(tf_ref, str) or not tf_ref:
        frappe.throw(_("tf_ref is required, as text"))
    if doctype in HR_DOCTYPES:
        # records about people: the HR integration user only, never the finance key or a Desk user
        if frappe.session.user != HR_USER:
            frappe.throw(_("Only {0} may look up {1}").format(HR_USER, doctype), frappe.PermissionError)
    elif doctype not in TF_DOCTYPES:
        frappe.throw(_("{0} is not a doctype Testifield posts to").format(doctype))
    # every record through the caller's own permissions (company, User Permissions): only a caller who may
    # read that doctype learns whether a tf_ref exists (#375; the adapter's own lookup is the list endpoint)
    # a caller who may not read the doctype is refused, never answered "none", which a poster could read
    # as "not posted" (PR 376 review); row-level User Permissions can still hide a row, so "none" means
    # "none this caller may read"
    if not frappe.has_permission(doctype, "read"):
        frappe.throw(_("{0} may not read {1}").format(frappe.session.user, doctype), frappe.PermissionError)
    rows = frappe.get_list(doctype, filters={"tf_ref": tf_ref}, fields=["name", "docstatus", "modified"], limit=1)
    return rows[0] if rows else None
