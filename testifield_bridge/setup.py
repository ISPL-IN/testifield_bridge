import frappe
from frappe.utils.password import get_decrypted_password

from testifield_bridge.api import TF_DOCTYPES
from testifield_bridge.webhook_body import FINANCE_BODY_FIELDS, body_template

# Submit/cancel events exist only on submittable doctypes (Frappe refuses them
# elsewhere); Project, Warehouse and Cost Center get insert and update.
SUBMIT_EVENTS = ["after_insert", "on_submit", "on_cancel", "on_update_after_submit"]
PLAIN_EVENTS = ["after_insert", "on_update"]


# HR doctypes Testifield never writes but must hear about (testifield#279)
WATCHED_HR_DOCTYPES = ["Salary Structure Assignment"]


# Desk's included, so a leave decided outside Testifield or a holiday changed in Desk is seen
# (testifield#444; finance-core-bridge.md, Attendance and leave): a leave on its decision only and only for
# an Employee Testifield made (tf_employee_ref, PR 458 security review), a holiday list on every save; their
# bodies carry their own field lists (webhook_body.HR_BODY_FIELDS)
EVERY_ONE = {"Leave Application": ["on_submit", "on_cancel"], "Holiday List": ["on_update"]}
ALL_EVENTS = SUBMIT_EVENTS + ["on_update"]


def webhook_events(doctype):
    if doctype in EVERY_ONE:
        return EVERY_ONE[doctype]
    if doctype in WATCHED_HR_DOCTYPES:
        return ["on_submit", "on_cancel"]      # a submitted assignment only, never a draft (PR 297 review)
    return SUBMIT_EVENTS if frappe.get_meta(doctype).is_submittable else PLAIN_EVENTS

# The least roles the posting map needs. Nothing about HR, nothing about
# system settings; the accountant and payroll use their own accounts.
INTEGRATION_ROLES = [
    "Projects User", "Stock User", "Purchase User", "Accounts User", "Sales User", "Item Manager",
]


def after_install():
    # Only the fields: Frappe will not save a webhook without a request URL,
    # so the webhooks are made by point_webhooks (site-setup.sh) once the
    # instance's address and secret are known.
    ensure_custom_fields()


def after_migrate():
    ensure_custom_fields()
    from testifield_bridge.hr import hrms_installed, ensure_hr_custom_fields
    if hrms_installed():
        ensure_hr_custom_fields()
    ensure_webhooks()  # re-applies the shape of webhooks that already exist


# where the two fields sit on each form: after the first field every form has
INSERT_AFTER = {"Project": "project_name", "Warehouse": "warehouse_name", "Cost Center": "cost_center_name"}


def _tf_ref_can_be_unique(dt):
    """Whether dt's tf_ref can take a unique index: no two of its documents carry one tf_ref. A site where some do
    keeps the plain index, and the error log names the doctype and the count, never a document (a person cleans it,
    and the next migrate sets it). Documents stored with an empty tf_ref ('' not NULL) make it wait too: nothing is rewritten."""
    if not frappe.db.has_column(dt, "tf_ref"):
        return True     # a new field: no document carries one yet
    clash = frappe.db.sql(f"select count(*) from (select tf_ref from `tab{dt}` where ifnull(tf_ref, '') != '' "
                          f"group by tf_ref having count(*) > 1) d")[0][0]
    if clash:
        frappe.log_error(title=f"Testifield: {dt} tf_ref not unique",
                         message=f"{dt}: {clash} tf_ref values are carried by more than one document; the unique index waits")
        return False
    # documents stored with an empty tf_ref share '' and would clash: the plain index stays, and nothing is rewritten
    # (no document changes outside its controller and change log; PR 558 security reviews)
    empty = frappe.db.sql(f"select count(*) from `tab{dt}` where tf_ref = ''")[0][0]
    if empty > 1:
        frappe.log_error(title=f"Testifield: {dt} tf_ref not unique",
                         message=f"{dt}: {empty} documents carry an empty tf_ref; the unique index waits")
        return False
    return True


def ensure_custom_fields():
    """tf_ref and tf_user on every doctype the posting map writes. Idempotent."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    fields = {}
    for dt in TF_DOCTYPES:
        fields[dt] = [
            {
                "fieldname": "tf_ref", "label": "Testifield ref", "fieldtype": "Data", "length": 140,
                "insert_after": INSERT_AFTER.get(dt, "naming_series"),
                "read_only": 1, "allow_on_submit": 0, "in_standard_filter": 1, "search_index": 1, "no_copy": 1,
                # one document per tf_ref, by the database (testifield#484, PR 451 review 7): a second create under
                # the same tf_ref, two workers at once, is refused and the retry finds the first
                "unique": 1 if _tf_ref_can_be_unique(dt) else 0,
                "description": "Idempotency key from Testifield; the same event never makes two documents",
            },
            {
                "fieldname": "tf_user", "label": "Testifield user", "fieldtype": "Data", "length": 140,
                "insert_after": "tf_ref", "read_only": 1, "no_copy": 1,
                "description": "Who in Testifield caused this posting",
            },
        ]
    # the tf_refs an order carried before amend_order relabelled it (testifield#402), one a line: a retry of an older
    # version's row finds the order it became, never makes a second one
    fields["Purchase Order"].append(
        {"fieldname": "tf_supersedes", "label": "Testifield earlier refs", "fieldtype": "Small Text",
         "insert_after": "tf_user", "read_only": 1, "no_copy": 1,
         "description": "The Testifield refs this order carried before it was amended in place"})
    # each order line's id (testifield#399): a receipt line finds its order row by it, never by item code;
    # copied on amend, so an amended order's lines keep their ids
    fields["Purchase Order Item"] = [
        {"fieldname": "tf_line", "label": "Testifield line", "fieldtype": "Data", "length": 140,
         "insert_after": "item_code", "read_only": 1, "no_copy": 0, "in_list_view": 0,
         "description": "The Testifield order line this row is"},
    ]
    try:
        create_custom_fields(fields, ignore_validate=True, update=True)
    except Exception as e:
        # only a duplicate key: anything else stops the migrate as before (PR 558 security review)
        if not frappe.db.is_unique_key_violation(e):
            raise
        # a duplicate that arrived between the check and the index (PR 558 security review): the migrate goes on
        # with the plain index everywhere, logged, and the next migrate tries again
        frappe.db.rollback()
        frappe.log_error(title="Testifield: tf_ref unique index not set",
                         message="the unique tf_ref index could not be set; the plain index stays until the next migrate")
        for dt in TF_DOCTYPES:
            for f in fields[dt]:
                if f["fieldname"] == "tf_ref":
                    f["unique"] = 0
        create_custom_fields(fields, ignore_validate=True, update=True)
    frappe.db.commit()


def ensure_webhooks(url=None, secret=None):
    """One webhook per doctype per event, named 'TF <Doctype> <event>'. The
    URL and the secret come from point_webhooks; without a URL only webhooks
    that already exist are re-shaped (Frappe refuses one with no URL)."""
    from testifield_bridge.hr import hrms_installed, hr_doctypes_present
    # the HR doctypes too, where Frappe HR runs: a decision taken in Desk reaches Testifield; and
    # a salary structure assigned in Desk, so Testifield runs its wage test on it (#279)
    hr = (hr_doctypes_present() + [d for d in WATCHED_HR_DOCTYPES if frappe.db.exists("DocType", d)]) if hrms_installed() else []
    for dt in TF_DOCTYPES + hr:
        # an event this doctype no longer sends on (an earlier release's) is switched off, never deleted
        for ev in set(ALL_EVENTS) - set(webhook_events(dt)):
            if frappe.db.exists("Webhook", f"TF {dt} {ev}"):
                # through the document's save: its controller clears Frappe's webhook cache and a Version row
                # records it, so the old event stops at once (testifield PR 458 security review)
                old = frappe.get_doc("Webhook", f"TF {dt} {ev}")
                if old.enabled:
                    old.enabled = 0
                    old.flags.ignore_permissions = True
                    old.save()
        for ev in webhook_events(dt):
            name = f"TF {dt} {ev}"
            if frappe.db.exists("Webhook", name):
                wh = frappe.get_doc("Webhook", name)
            elif url:
                wh = frappe.new_doc("Webhook")
                wh.name = name
                wh.flags.name_set = True  # keep our name, not the doctype's autoname
            else:
                continue
            wh.webhook_doctype = dt
            wh.webhook_docevent = ev
            wh.request_method = "POST"
            wh.request_structure = "JSON"
            # The webhook renders with the document as plain data in Frappe's
            # sandbox (no doc.as_json()); every value goes in through `tojson`
            # (webhook_body), so the body is valid JSON whatever a name holds.
            # an order and an invoice carry a field list, never the supplier's contacts (testifield#484)
            wh.webhook_json = body_template(ev, whole_doc=dt in TF_DOCTYPES and dt not in FINANCE_BODY_FIELDS, doctype=dt)
            # an HR record reaches Testifield only if Testifield made it (its tf_ref): never
            # an applicant, an employee or a claim entered in Desk (a Job Applicant's name
            # is an email address)
            # A salary structure assignment is made in Desk and carries no tf_ref of its own; it is
            # sent only for an Employee Testifield made, whose tf_ref Frappe fetches onto it
            # (tf_employee_ref): a webhook condition sees only doc and utils (PR 297 review)
            # a leave goes only for an Employee Testifield made (its fetched tf_employee_ref), never anyone
            # else's on the site; a holiday list names no person and goes on every save (PR 458 security review)
            # an order or an invoice only if Testifield made it (its tf_ref): never one typed in Desk (testifield#484)
            wh.condition = ("" if (dt in TF_DOCTYPES and dt not in FINANCE_BODY_FIELDS) or dt == "Holiday List"
                            else ('doc.get("tf_employee_ref")' if dt in WATCHED_HR_DOCTYPES or dt == "Leave Application"
                                  else "doc.tf_ref"))
            wh.set("webhook_headers", [])
            wh.append("webhook_headers", {"key": "Content-Type", "value": "application/json"})
            wh.enable_security = 1
            if url is not None:
                wh.request_url = url
            if secret is not None:
                wh.webhook_secret = secret
            wh.enabled = 1 if (wh.request_url and (secret or wh.get_password("webhook_secret", raise_exception=False))) else 0
            wh.flags.ignore_permissions = True
            wh.save()
    frappe.db.commit()


def point_webhooks(url, secret):
    """Where the webhooks go and what they are signed with. Run at install
    and whenever the Testifield instance's address or secret changes."""
    ensure_webhooks(url=url, secret=secret)
    n = frappe.db.count("Webhook", {"name": ["like", "TF %"], "enabled": 1})
    return {"enabled": n, "url": url}


def make_integration_user(email="testifield@erp.internal", full_name="Testifield", regenerate=False):
    """The one user Testifield's server signs in as. Returns the API key and
    secret ONCE; keep them in the server's environment, never in a database."""
    # an API key only, never a Desk sign-in: the guarded submit trusts that no person works as this user
    # (PR 558 security review); a password set on it is refused, before anything changes, until a person removes it
    if frappe.db.exists("__Auth", {"doctype": "User", "name": email, "fieldname": "password"}):
        frappe.throw(frappe._("{0} has a password, so a person could sign in to Desk as it: remove it first").format(email))
    if frappe.db.exists("User", email):
        user = frappe.get_doc("User", email)
    else:
        user = frappe.new_doc("User")
        user.email = email
        user.first_name = full_name
        user.user_type = "System User"
        user.send_welcome_email = 0
        user.enabled = 1
    user.set("roles", [])
    for r in INTEGRATION_ROLES:
        if frappe.db.exists("Role", r):
            user.append("roles", {"role": r})
    if not user.api_key or regenerate:
        user.api_key = frappe.generate_hash(length=15)
        user.api_secret = frappe.generate_hash(length=15)
    user.flags.ignore_permissions = True
    user.save()
    frappe.db.commit()
    secret = get_decrypted_password("User", user.name, "api_secret", raise_exception=False)
    return {"user": user.name, "api_key": user.api_key, "api_secret": secret, "roles": INTEGRATION_ROLES}


def make_sandbox_fixtures(company="INOV IT Solutions Pvt Ltd", abbr="ISPL"):
    """A sandbox's minimum: a company, a free-issue supplier, a serialised
    LED item, a site warehouse, a project cost centre. Idempotent. On a fresh
    site it first completes ERPNext's setup wizard (India, INR, April–March),
    which makes the company with its defaults; a company inserted by hand on
    a site that never ran the wizard fails ('Could not find Warehouse Type')."""
    out = {}
    if not frappe.db.get_single_value("System Settings", "setup_complete"):
        out["setup_wizard"] = complete_setup_wizard(company, abbr)
    if not frappe.db.exists("Company", company):
        c = frappe.new_doc("Company")
        c.company_name = company
        c.abbr = abbr
        c.default_currency = "INR"
        c.country = "India"
        c.chart_of_accounts = "Standard"
        c.flags.ignore_permissions = True
        c.insert()
    out["company"] = company
    if not frappe.db.exists("Supplier", "PWD (free issue)"):
        s = frappe.new_doc("Supplier")
        s.supplier_name = "PWD (free issue)"
        s.supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"
        s.flags.ignore_permissions = True
        s.insert()
    out["supplier"] = "PWD (free issue)"
    if not frappe.db.exists("Item", "LED-120W"):
        i = frappe.new_doc("Item")
        i.item_code = "LED-120W"
        i.item_name = "LED fitting 120 W"
        i.item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
        i.stock_uom = "Nos"
        i.is_stock_item = 1
        i.has_serial_no = 1
        i.serial_no_series = "LED120-.#####"
        if frappe.get_meta("Item").has_field("gst_hsn_code"):  # India Compliance requires one
            hsn = "940542"  # luminaires and lighting fittings designed for use solely with LEDs
            if not frappe.db.exists("GST HSN Code", hsn):
                h = frappe.new_doc("GST HSN Code")
                h.hsn_code = hsn
                h.description = "Luminaires and lighting fittings, LED"
                h.flags.ignore_permissions = True
                h.insert()
            i.gst_hsn_code = hsn
        i.flags.ignore_permissions = True
        i.insert()
    out["item"] = "LED-120W"
    wh = f"Delhi store - {abbr}"
    if not frappe.db.exists("Warehouse", wh):
        w = frappe.new_doc("Warehouse")
        w.warehouse_name = "Delhi store"
        w.company = company
        w.flags.ignore_permissions = True
        w.insert()
    out["warehouse"] = wh
    cc = f"PWD-SSL - {abbr}"
    if not frappe.db.exists("Cost Center", cc):
        c = frappe.new_doc("Cost Center")
        c.cost_center_name = "PWD-SSL"
        c.company = company
        c.parent_cost_center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 1}, "name")
        c.flags.ignore_permissions = True
        c.insert()
    out["cost_center"] = cc
    frappe.db.commit()
    return out


def complete_setup_wizard(company, abbr):
    """ERPNext's first-run wizard without the browser: the same stages the
    desk runs, for an Indian company with an April–March fiscal year."""
    from frappe.desk.page.setup_wizard.setup_wizard import setup_complete
    from frappe.utils import getdate, nowdate

    today = getdate(nowdate())
    start_year = today.year if today.month >= 4 else today.year - 1
    args = {
        "language": "English",
        "country": "India",
        "timezone": "Asia/Kolkata",
        "currency": "INR",
        "full_name": "Administrator",
        "company_name": company,
        "company_abbr": abbr,
        "chart_of_accounts": "Standard",
        "fy_start_date": f"{start_year}-04-01",
        "fy_end_date": f"{start_year + 1}-03-31",
        "setup_demo": 0,
    }
    frappe.set_user("Administrator")
    r = setup_complete(args)
    frappe.db.commit()
    return r if isinstance(r, dict) else {"status": "done"}
