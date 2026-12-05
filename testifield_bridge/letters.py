"""The pay-bearing letters (testifield#283; finance-core-bridge.md, The Employee sync, 5).

The offer, appointment, increment and full and final letters are print formats in Frappe HR, one per
letter per template version, named "TF <label> <version>", made by setup_letters and never edited.
Each merge field comes from the document or is sent by Testifield as plain text; every pay figure is
read from the document only, so pay never crosses to Testifield. letter_pdf renders one and returns the
PDF with the SHA-256 of the rendered HTML; it writes nothing.
"""
import base64
import hashlib
import html
import json

import frappe
from frappe import _

from testifield_bridge import hr
from testifield_bridge.recruitment import _tf_user

# per letter: its doctype, the merge fields read from the document (merge field -> document field), the
# fields Testifield sends, and the pay rows the frame prints from the document (hrms v15.64.9)
LETTERS = {
    "offer": {
        "doctype": "Job Offer",
        "doc": {"full_name": "applicant_name", "designation": "designation", "letter_date": "offer_date",
                "company_name": "company"},
        "sent": ["grade", "location_or_site", "offer_valid_until", "signatory_name", "signatory_role"],
    },
    "appointment": {
        "doctype": "Appointment Letter",
        "doc": {"full_name": "applicant_name", "date_of_joining": "appointment_date", "company_name": "company"},
        "sent": ["employee_code", "designation", "department", "grade", "location_or_site", "reports_to_name",
                 "employment_type", "probation_months", "notice_days", "weekly_off", "letter_date",
                 "company_address", "letterhead", "signatory_name", "signatory_role"],
    },
    "increment": {
        "doctype": "Employee Promotion",
        "doc": {"full_name": "employee_name", "employee_code": "employee", "effective_date": "promotion_date",
                "company_name": "company"},
        "sent": ["designation", "review_period", "letter_date", "signatory_name", "signatory_role"],
    },
    "full_and_final": {
        "doctype": "Full and Final Statement",
        "doc": {"full_name": "employee_name", "employee_code": "employee", "relieving_date": "relieving_date",
                "letter_date": "transaction_date", "company_name": "company"},
        "sent": ["signatory_name", "signatory_role"],
    },
}
BY_DOCTYPE = {v["doctype"]: k for k, v in LETTERS.items()}

# a sent key may never be a pay field (the spec's list)
PAY_WORDS = ("ctc", "salary", "pay", "wage", "basic", "amount", "allowance", "bonus", "stipend")

# the pay rows each frame prints, from the document only
PAY_ROWS = {
    "offer": """<table class="tf-pay"><tr><th>Term</th><th>Value</th></tr>
{%- for t in doc.offer_terms %}<tr><td>{{ (t.offer_term or "") | e }}</td><td>{{ (t.value or "") | e }}</td></tr>{% endfor %}</table>""",
    "appointment": """<table class="tf-pay">
{%- for t in doc.terms %}<tr><td>{{ (t.title or "") | e }}</td><td>{{ (t.description or "") | e }}</td></tr>{% endfor %}</table>""",
    "increment": """<table class="tf-pay"><tr><th></th><th>Current</th><th>Revised</th></tr>
<tr><td>CTC ({{ (doc.salary_currency or "") | e }})</td><td>{{ (doc.get_formatted("current_ctc")) | e }}</td><td>{{ (doc.get_formatted("revised_ctc")) | e }}</td></tr>
{%- for p in doc.promotion_details %}<tr><td>{{ (p.property or "") | e }}</td><td>{{ (p.current or "") | e }}</td><td>{{ (p.new or "") | e }}</td></tr>{% endfor %}</table>""",
    "full_and_final": """<table class="tf-pay"><tr><th>Payable</th><th>Amount</th></tr>
{%- for r in doc.payables %}<tr><td>{{ (r.component or "") | e }}</td><td>{{ (r.get_formatted("amount", doc)) | e }}</td></tr>{% endfor %}
<tr><td>Total payable</td><td>{{ (doc.get_formatted("total_payable_amount")) | e }}</td></tr></table>
<table class="tf-pay"><tr><th>Receivable</th><th>Amount</th></tr>
{%- for r in doc.receivables %}<tr><td>{{ (r.component or "") | e }}</td><td>{{ (r.get_formatted("amount", doc)) | e }}</td></tr>{% endfor %}
<tr><td>Total receivable</td><td>{{ (doc.get_formatted("total_receivable_amount")) | e }}</td></tr></table>""",
}


def _frame(letter, label, merge_fields):
    """The fixed frame: heading, one paragraph, the fields, the pay rows from the document, the
    signatory. A document field reads the document; a sent one reads doc.tf_sent, set by letter_pdf.
    Every value is escaped where it is printed."""
    spec = LETTERS[letter]
    def value(f):
        if f in spec["doc"]:
            return '{{ doc.get_formatted("%s") | e }}' % spec["doc"][f]
        return '{{ (doc.get("tf_sent") or {}).get("%s", "") | e }}' % f
    rows = "".join(f"<tr><th>{html.escape(f.replace('_', ' ').capitalize())}</th><td>{value(f)}</td></tr>"
                   for f in merge_fields if f not in ("signatory_name", "signatory_role"))
    sign = (value("signatory_name") + "<br>" + value("signatory_role")
            if "signatory_name" in merge_fields else "")
    return (f"<div class=\"tf-letter\"><h2>{html.escape(label)}</h2>"
            f"<p>This letter sets out the terms below.</p><table class=\"tf-fields\">{rows}</table>"
            f"{PAY_ROWS[letter]}<p class=\"tf-sign\">{sign}</p></div>")


def _name(label, version):
    return f"TF {label} {version}"


def setup_letters(templates):
    """Make one print format per letter per template version, from the pack's templates (a list, or its
    JSON, of {id, label, version, merge_fields}). An existing TF print format is never edited. Every
    merge field must come from the document (present on this site's doctype) or the sent list; anything
    else, or a sent list naming a pay field, fails here, never at fetch."""
    if isinstance(templates, str):
        templates = json.loads(templates)
    made = []
    for t in templates:
        letter = t.get("id")
        if letter not in LETTERS:
            frappe.throw(_("letter {0}: not one the bridge renders").format(letter))
        spec = LETTERS[letter]
        bad = [k for k in spec["sent"] if any(w in k.lower() for w in PAY_WORDS)]
        if bad:
            frappe.throw(_("letter {0}: a sent field names pay: {1}").format(letter, bad))
        meta = frappe.get_meta(spec["doctype"])
        for f in t.get("merge_fields") or []:
            if f in spec["doc"]:
                if not meta.has_field(spec["doc"][f]):
                    frappe.throw(_("letter {0}: {1} has no field {2} on this site").format(letter, spec["doctype"], spec["doc"][f]))
            elif f not in spec["sent"]:
                frappe.throw(_("letter {0}: merge field {1} comes from neither the document nor Testifield").format(letter, f))
        name = _name(t["label"], t["version"])
        if frappe.db.exists("Print Format", name):
            continue                          # never edited: a new version is a new print format
        frappe.get_doc({
            "doctype": "Print Format", "name": name, "__newname": name, "doc_type": spec["doctype"], "module": "HR",
            "custom_format": 1, "print_format_type": "Jinja", "standard": "No",
            "html": _frame(letter, t["label"], t["merge_fields"]),
        }).insert(ignore_permissions=True)
        made.append(name)
    frappe.db.commit()
    return {"made": made}


@frappe.whitelist(methods=["POST"])
def letter_pdf(doctype, name, tf_ref, tf_user, print_format, fields):
    """Render the document carrying tf_ref in a TF print format for its doctype, with the fields
    Testifield sends, and return the PDF (base64) and the SHA-256 of the rendered HTML. Writes nothing."""
    hr._caller_is_hr_user()
    for v, what in ((doctype, "doctype"), (name, "name"), (tf_ref, "tf_ref"), (print_format, "print_format")):
        hr._ref(v, what)
    _tf_user(tf_user)
    letter = BY_DOCTYPE.get(doctype)
    if not letter:
        frappe.throw(_("{0} is not a letter Testifield fetches").format(doctype))
    pf = frappe.db.get_value("Print Format", print_format, ["doc_type", "custom_format"], as_dict=True)
    if not print_format.startswith("TF ") or not pf or pf.doc_type != doctype or not pf.custom_format:
        frappe.throw(_("{0} is not a TF print format for {1}").format(print_format, doctype))
    if isinstance(fields, str):
        try:
            fields = json.loads(fields)
        except ValueError:
            frappe.throw(_("fields must be an object of text values"))
    sent = LETTERS[letter]["sent"]
    if not isinstance(fields, dict) or set(fields) != set(sent):
        frappe.throw(_("fields must be exactly the {0} keys this letter takes").format(len(sent)))
    for k, v in fields.items():
        if not isinstance(v, str) or len(v) > 140 or any(hr.unsafe_char(c) for c in v):
            frappe.throw(_("fields: {0} must be text of at most 140 characters, without control characters or < >").format(k))
    hr._readable(doctype, name, "name")
    if frappe.db.get_value(doctype, name, "tf_ref") != tf_ref:
        frappe.throw(_("{0} {1} does not carry tf_ref {2}").format(doctype, name, tf_ref))
    doc = frappe.get_doc(doctype, name)
    doc.tf_sent = dict(fields)                # escaped by the frame where printed
    rendered = frappe.get_print(doctype, name, print_format, doc=doc, no_letterhead=1)
    from frappe.utils.pdf import get_pdf
    return {"pdf": base64.b64encode(get_pdf(rendered)).decode(),
            "sha256": hashlib.sha256(rendered.encode()).hexdigest(), "print_format": print_format}
