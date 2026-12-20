"""The body of every Testifield webhook, as the Jinja template Frappe renders
for each event. Every value goes in through `tojson`, never inside a quoted
string, so a name, a modified time or a tf_ref holding a quote, a backslash or
a newline still gives valid JSON (a body that does not parse is refused by
Testifield, which would then never learn of the submit or the cancel). No
frappe import, so it can be rendered and tested on its own."""
import json

FIELDS = ("doctype", "name", "modified", "docstatus", "tf_ref")


# For a record about a person (the HR doctypes), only what Testifield needs to
# follow a decision: never the document itself, so no date of birth, bank
# account, salary or CV is copied into Testifield on each save (#149).
DECISION_FIELDS = ("tf_user", "employee", "status", "approval_status")

# Two HR doctypes send their own list instead (testifield#279; finance-core-bridge.md, The Employee
# sync, 2 and 4). The Employee: what Frappe HR is master of, Testifield's three (to see a Desk edit),
# and date of birth and gender as read copies (Ashish, #286); never bank, PAN, UAN, ESI, salary or
# address. A salary structure assigned: whose and which, never base or an amount.
HR_BODY_FIELDS = {
    "Employee": ("designation", "department", "grade", "reports_to", "date_of_joining", "relieving_date",
                 "status", "first_name", "tf_trade", "tf_category", "date_of_birth", "gender"),
    "Salary Structure Assignment": ("employee", "salary_structure", "tf_employee_ref"),
    # testifield#444 (finance-core-bridge.md, Attendance and leave): a leave decided anywhere, never its reason,
    # balance or approver's name; a holiday list's dates (its child rows below), never their descriptions
    "Leave Application": ("name", "employee", "leave_type", "from_date", "to_date", "half_day", "half_day_date",
                          "total_leave_days", "status", "docstatus", "tf_ref"),
    "Holiday List": ("name", "holiday_list_name", "from_date", "to_date", "weekly_off", "tf_ref"),
}

# Two finance doctypes send their own list too, and only for a document Testifield made (its tf_ref; testifield#484,
# PR 451 reviews): an order or an invoice typed in Desk never reaches Testifield, and neither do the supplier's
# contact fields (contact_display, contact_mobile, contact_email, addresses) of any
FINANCE_BODY_FIELDS = {
    "Purchase Order": ("name", "supplier", "project", "company", "transaction_date", "schedule_date", "grand_total",
                       "currency", "status", "per_received", "per_billed", "docstatus", "tf_ref", "tf_user"),
    "Purchase Invoice": ("name", "supplier", "project", "company", "posting_date", "bill_no", "grand_total",
                         "outstanding_amount", "currency", "status", "docstatus", "tf_ref", "tf_user"),
    # testifield#564 (PR 558 review): the other documents Testifield posts, the same way: never a customer's or a
    # supplier's contact or address, never an item row. Journal Entry keeps its whole document and every one, Desk's
    # included: Testifield raises a journal made outside it (project-finance.md section 11). Project, Warehouse and
    # Cost Center carry no party.
    "Sales Invoice": ("name", "customer", "project", "company", "posting_date", "grand_total", "outstanding_amount",
                      "currency", "status", "irn", "docstatus", "tf_ref", "tf_user"),
    "Payment Entry": ("name", "payment_type", "party_type", "party", "project", "company", "posting_date",
                      "paid_amount", "received_amount", "reference_no", "docstatus", "tf_ref", "tf_user"),
    "Stock Entry": ("name", "stock_entry_type", "project", "company", "posting_date", "from_warehouse", "to_warehouse",
                    "total_outgoing_value", "total_incoming_value", "docstatus", "tf_ref", "tf_user"),
    "Purchase Receipt": ("name", "supplier", "project", "company", "posting_date", "set_warehouse", "grand_total",
                         "per_billed", "status", "is_return", "return_against", "docstatus", "tf_ref", "tf_user"),
}

# a doctype's child rows the body carries, and the fields of each: only these
HR_BODY_ROWS = {"Holiday List": ("holidays", ("holiday_date", "weekly_off"))}


def body_template(event, whole_doc=True, doctype=None):
    """The webhook_json for one event: doctype, name, event, modified,
    docstatus, tf_ref, each a JSON value; then the whole document (finance
    doctypes) or only the decision fields (HR doctypes, whole_doc=False)."""
    parts = [f'"event": {json.dumps(event)}']
    # a field the document does not carry is null, not a render error
    parts += [f'"{f}": {{{{ doc.{f} | default(none) | tojson }}}}' for f in FIELDS]
    if whole_doc:
        parts.append('"doc": {{ doc | tojson }}')
    else:
        fields = HR_BODY_FIELDS.get(doctype) or FINANCE_BODY_FIELDS.get(doctype) or DECISION_FIELDS
        inner = ", ".join(f'"{f}": {{{{ doc.{f} | default(none) | tojson }}}}' for f in fields)
        if doctype in HR_BODY_ROWS:
            table, row_fields = HR_BODY_ROWS[doctype]
            row = ", ".join(f'"{f}": {{{{ r.{f} | default(none) | tojson }}}}' for f in row_fields)
            inner += f', "{table}": [{{% for r in (doc.{table} or []) %}}{{{{ "," if not loop.first else "" }}}}{{{{ "{{" }}}}{row}{{{{ "}}" }}}}{{% endfor %}}]'
        parts.append('"doc": {' + inner + '}')
    return "{" + ", ".join(parts) + "}"
