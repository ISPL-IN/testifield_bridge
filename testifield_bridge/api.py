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


def _guarded(doctype, name, tf_ref, modified, ptype):
    """What submit_unchanged and cancel_unchanged both check before acting: a doctype the posting map writes, text
    arguments, the caller's own permission on the doctype, a caller no person can sign in as; then the row, locked,
    with the caller's permission on it and the tf_ref."""
    if doctype not in TF_DOCTYPES:
        frappe.throw(_("{0} is not a doctype Testifield posts to").format(doctype))
    for value, what in ((name, "name"), (tf_ref, "tf_ref"), (modified, "modified")):
        if not isinstance(value, str) or not value.strip():
            frappe.throw(_("{0} is required, as text").format(what))
    if not frappe.has_permission(doctype, ptype):
        frappe.throw(_("{0} may not {1} {2}").format(frappe.session.user, ptype, doctype), frappe.PermissionError)
    if frappe.db.exists("__Auth", {"doctype": "User", "name": frappe.session.user, "fieldname": "password"}):
        frappe.throw(_("{0} has a password: a person could have edited its documents, so none is changed this way").format(frappe.session.user),
                     frappe.PermissionError)
    doc = frappe.get_doc(doctype, name, for_update=True)
    if not frappe.has_permission(doctype, ptype, doc=doc):
        frappe.throw(_("{0} may not {1} {2} {3}").format(frappe.session.user, ptype, doctype, name), frappe.PermissionError)
    if doc.get("tf_ref") != tf_ref:
        frappe.throw(_("{0} {1} does not carry tf_ref {2}").format(doctype, name, tf_ref))
    return doc


class ChangedSinceComparedError(frappe.ValidationError):
    """A draft edited after the adapter compared it: a person looks, nothing is submitted."""


@frappe.whitelist(methods=["POST"])
def submit_unchanged(doctype, name, tf_ref, modified):
    """Submit the named draft only while it is still the one the adapter compared (testifield#484, PR 451 reviews):
    it carries tf_ref, its modified time is the one the adapter read before comparing ("2026-12-19
    10:00:00.123456", as str(datetime)), and the caller was the last to change it. The row is locked from this read to the submit, so a Desk edit cannot slip
    between them. The caller's own permissions submit it (no flag skips them). A submitted one is returned as it is;
    a cancelled one is refused."""
    doc = _guarded(doctype, name, tf_ref, modified, "submit")
    if doc.docstatus == 1:
        return {"name": doc.name, "docstatus": 1, "existing": True}
    if doc.docstatus == 2:
        frappe.throw(_("{0} {1} is cancelled").format(doctype, name))
    # the draft as compared, and last changed by the caller itself: a draft an earlier attempt made and a person then
    # edited in Desk is never submitted as the posting, whatever modified time a retry read (PR 558 security review)
    if str(doc.get("modified")) != modified or doc.get("modified_by") != frappe.session.user:
        frappe.throw(_("{0} {1} was changed after it was compared: a person must look at it").format(doctype, name),
                     ChangedSinceComparedError)
    doc.submit()
    return {"name": doc.name, "docstatus": doc.docstatus, "existing": False}


@frappe.whitelist(methods=["POST"])
def cancel_unchanged(doctype, name, tf_ref, modified):
    """Cancel the named submitted document only while it is the one the adapter read just before (testifield#564, PR 558
    review): it carries tf_ref and its modified time is the one read. An amendment after submit, or anything else that
    moved it, is refused for a person (ChangedSinceComparedError). Row locked, the caller's own cancel permission, no
    caller with a password. A cancelled one is returned as it is; a draft is refused (nothing to cancel)."""
    doc = _guarded(doctype, name, tf_ref, modified, "cancel")
    if doc.docstatus == 2:
        return {"name": doc.name, "docstatus": 2, "existing": True}
    if doc.docstatus == 0:
        frappe.throw(_("{0} {1} is a draft: there is nothing to cancel").format(doctype, name))
    if str(doc.get("modified")) != modified:
        frappe.throw(_("{0} {1} was changed after it was read: a person must look at it").format(doctype, name),
                     ChangedSinceComparedError)
    doc.cancel()
    return {"name": doc.name, "docstatus": doc.docstatus, "existing": False}
