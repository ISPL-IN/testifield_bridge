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
}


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
        fields = HR_BODY_FIELDS.get(doctype, DECISION_FIELDS)
        inner = ", ".join(f'"{f}": {{{{ doc.{f} | default(none) | tojson }}}}' for f in fields)
        parts.append('"doc": {' + inner + '}')
    return "{" + ", ".join(parts) + "}"
