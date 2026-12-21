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


class AmendRefusedError(frappe.ValidationError):
    """An order amendment Update Items cannot make as asked: a person changes the order (testifield#402)."""


_SAME_ON_A_LINE = ("item_code", "uom", "warehouse", "description")


@frappe.whitelist(methods=["POST"])
def amend_order(name, tf_ref, new_tf_ref, modified, items, tf_user):
    """Amend a submitted Purchase Order that has a receipt or a bill against it (testifield#402; finance-core-bridge.md,
    Amendments): ERPNext's Update Items (update_child_qty_rate) changes quantities, rates and by-dates and adds lines,
    then the order is relabelled from tf_ref to new_tf_ref, new lines get their tf_line, and a comment names who asked.
    Guarded like cancel_unchanged: the caller's own write permission, no caller with a password, the row locked, the
    tf_ref and the modified time the adapter read. A line left out, or a line's item, unit, warehouse or description
    changed, is refused for a person; Update Items itself refuses a quantity below what was received or a rate on a
    billed line. An order already carrying new_tf_ref is returned as it is."""
    import json
    for value, what in ((new_tf_ref, "new_tf_ref"), (tf_user, "tf_user")):
        if not isinstance(value, str) or not value.strip():
            frappe.throw(_("{0} is required, as text").format(what))
    if isinstance(items, str):
        items = json.loads(items)
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        frappe.throw(_("items is required, as a list of lines"))
    lines = [i.get("tf_line") for i in items]
    if not all(isinstance(t, str) and t.strip() for t in lines) or len(set(lines)) != len(lines):
        frappe.throw(_("every line needs a tf_line of its own"))
    done = frappe.db.get_value("Purchase Order", name, "tf_ref") == new_tf_ref
    doc = _guarded("Purchase Order", name, new_tf_ref if done else tf_ref, modified, "write")
    if done:
        return {"name": doc.name, "tf_ref": new_tf_ref, "existing": True}
    if doc.docstatus != 1:
        frappe.throw(_("Purchase Order {0} is not submitted: only a submitted order is amended this way").format(name))
    if str(doc.get("modified")) != modified:
        frappe.throw(_("Purchase Order {0} was changed after it was read: a person must look at it").format(name),
                     ChangedSinceComparedError)
    rows = {r.get("tf_line"): r for r in doc.get("items") or []}
    if None in rows or "" in rows or len(rows) != len(doc.get("items") or []):
        frappe.throw(_("Purchase Order {0} has a line without a tf_line of its own: a person changes it").format(name),
                     AmendRefusedError)
    gone = set(rows) - set(lines)
    if gone:
        frappe.throw(_("Purchase Order {0}: a line is left out ({1}); lines are not removed after a receipt or a bill")
                     .format(name, ", ".join(sorted(gone))), AmendRefusedError)
    trans, added = [], []
    for i in items:
        row = rows.get(i["tf_line"])
        if row is not None:
            for k in _SAME_ON_A_LINE:
                if k in i and (i.get(k) or None) != (row.get(k) or None):
                    frappe.throw(_("Purchase Order {0} line {1}: its {2} changes; only quantity, rate and date may")
                                 .format(name, i["tf_line"], k), AmendRefusedError)
        else:
            added.append(i["tf_line"])
        trans.append({"docname": row.name if row is not None else None, "item_code": i.get("item_code"),
                      "qty": i.get("qty"), "rate": i.get("rate"), "schedule_date": i.get("schedule_date"),
                      "uom": i.get("uom") if row is None else row.get("uom"),
                      "conversion_factor": row.get("conversion_factor") if row is not None else i.get("conversion_factor")})
    from erpnext.controllers.accounts_controller import update_child_qty_rate
    from frappe.utils import escape_html
    update_child_qty_rate("Purchase Order", json.dumps(trans, default=str), name)
    if added:
        # Update Items appends the new lines in the order given, after the old ones
        new_rows = [r for r in frappe.get_all("Purchase Order Item", filters={"parent": name, "parenttype": "Purchase Order"},
                                              fields=["name", "idx"], order_by="idx asc")
                    if r["name"] not in {row.name for row in rows.values()}]
        if len(new_rows) != len(added):
            frappe.throw(_("Purchase Order {0}: {1} lines were to be added and {2} were").format(name, len(added), len(new_rows)))
        for r, t in zip(new_rows, added):
            frappe.db.set_value("Purchase Order Item", r["name"], "tf_line", t, update_modified=False)
    frappe.db.set_value("Purchase Order", name, "tf_ref", new_tf_ref, update_modified=False)
    frappe.get_doc("Purchase Order", name).add_comment(
        "Comment", escape_html(_("Amended by Testifield, asked by {0}: {1} is now {2}").format(tf_user, tf_ref, new_tf_ref)))
    return {"name": name, "tf_ref": new_tf_ref, "existing": False}
