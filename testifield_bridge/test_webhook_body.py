"""The webhook body renders to valid JSON whatever the document's name,
modified time or tf_ref holds. Rendered with Jinja's sandbox, as Frappe
renders webhook_json; needs only jinja2 (no site):

    python3 -B -m unittest testifield_bridge.test_webhook_body
"""
import json
import unittest

from jinja2.sandbox import SandboxedEnvironment

from testifield_bridge.webhook_body import body_template

ENV = SandboxedEnvironment()


def render(event, doc):
    return ENV.from_string(body_template(event)).render(doc=doc)


class WebhookBody(unittest.TestCase):
    def test_hostile_values_stay_valid_json_and_unchanged(self):
        doc = {
            "doctype": "Purchase Receipt",
            "name": 'MAT-PRE-"1"\\x\nend',
            "modified": "2026-11-26 10:00:00.123456",
            "docstatus": 1,
            "tf_ref": 'tf:rcpt:"quoted"',
            "items": [{"item_code": "LED-120W", "qty": 1}],
        }
        body = json.loads(render("on_submit", doc))
        self.assertEqual(body["event"], "on_submit")
        for field in ("doctype", "name", "modified", "docstatus", "tf_ref"):
            self.assertEqual(body[field], doc[field], field)
        self.assertEqual(body["doc"], doc)

    def test_a_document_without_tf_ref_sends_null_not_the_word_none(self):
        body = json.loads(render("on_update", {"doctype": "Project", "name": "PROJ-0001", "modified": "x", "docstatus": 0}))
        self.assertIsNone(body["tf_ref"])

    def test_html_characters_are_escaped_but_round_trip(self):
        doc = {"doctype": "Journal Entry", "name": "<b>&'", "modified": "m", "docstatus": 2, "tf_ref": "a</script>"}
        text = render("on_cancel", doc)
        self.assertNotIn("</script>", text)
        self.assertEqual(json.loads(text)["tf_ref"], "a</script>")

    def test_an_hr_record_sends_no_personal_fields_only_the_decision(self):
        doc = {"doctype": "Employee", "name": "EMP-1", "modified": "m", "docstatus": 0, "tf_ref": "w:1",
               "date_of_birth": "1990-01-01", "bank_ac_no": "123456789", "personal_email": "a@b.c", "ctc": 600000,
               "status": "Active", "employee": "EMP-1", "tf_user": "asha"}
        text = ENV.from_string(body_template("on_update", whole_doc=False)).render(doc=doc)
        body = json.loads(text)
        for secret in ("1990-01-01", "123456789", "a@b.c", "600000"):
            self.assertNotIn(secret, text)
        self.assertEqual(body["doc"], {"tf_user": "asha", "employee": "EMP-1", "status": "Active", "approval_status": None})
        self.assertEqual(body["tf_ref"], "w:1")


    def test_the_employee_body_carries_exactly_its_twelve_fields(self):
        # finance-core-bridge.md, The Employee sync, 2 (#279); date_of_birth and gender as read
        # copies (Ashish, #286); never bank, PAN, UAN, ESI, salary or address
        doc = {"doctype": "Employee", "name": "HR-EMP-00001", "modified": "m", "docstatus": 0, "tf_ref": "worker:41",
               "designation": "Lineman", "department": "Field", "grade": "G2", "reports_to": "HR-EMP-00002",
               "date_of_joining": "2026-12-01", "relieving_date": None, "status": "Active", "first_name": 'Ram "R"\nesh',
               "tf_trade": "Lineman", "tf_category": "skilled", "date_of_birth": "1990-01-01", "gender": "Male",
               "bank_ac_no": "123456789", "pan_number": "ABCDE1234F", "ctc": 600000, "current_address": "12 Main Rd",
               "personal_email": "a@b.c", "tf_user": "person:7"}
        text = ENV.from_string(body_template("on_update", whole_doc=False, doctype="Employee")).render(doc=doc)
        body = json.loads(text)
        self.assertEqual(sorted(body["doc"]), sorted(["designation", "department", "grade", "reports_to", "date_of_joining",
                                                      "relieving_date", "status", "first_name", "tf_trade", "tf_category",
                                                      "date_of_birth", "gender"]))
        self.assertEqual(body["doc"]["first_name"], 'Ram "R"\nesh')
        for secret in ("123456789", "ABCDE1234F", "600000", "12 Main Rd", "a@b.c"):
            self.assertNotIn(secret, text)
        self.assertEqual(sorted(body), ["doc", "docstatus", "doctype", "event", "modified", "name", "tf_ref"])

    def test_a_salary_structure_assignment_body_carries_no_amount(self):
        doc = {"doctype": "Salary Structure Assignment", "name": "HR-SSA-1", "modified": "m", "docstatus": 1, "tf_ref": None,
               "employee": "HR-EMP-00001", "salary_structure": "Site staff 2026", "base": 21000, "variable": 3000,
               "from_date": "2026-12-01", "company": "INOV"}
        text = ENV.from_string(body_template("on_submit", whole_doc=False, doctype="Salary Structure Assignment")).render(doc=doc)
        body = json.loads(text)
        self.assertEqual(body["doc"], {"employee": "HR-EMP-00001", "salary_structure": "Site staff 2026", "tf_employee_ref": None})
        for amount in ("21000", "3000"):
            self.assertNotIn(amount, text)

    def test_other_hr_doctypes_keep_the_decision_fields(self):
        doc = {"doctype": "Gratuity", "name": "G-1", "modified": "m", "docstatus": 1, "tf_ref": "g:1", "amount": 50000,
               "employee": "HR-EMP-00001", "status": "Paid", "tf_user": "person:7"}
        body = json.loads(ENV.from_string(body_template("on_submit", whole_doc=False, doctype="Gratuity")).render(doc=doc))
        self.assertEqual(sorted(body["doc"]), ["approval_status", "employee", "status", "tf_user"])


    # testifield#444 (finance-core-bridge.md, Attendance and leave, webhooks back)
    def test_a_leave_application_body_carries_exactly_its_fields_never_the_reason(self):
        doc = {"doctype": "Leave Application", "name": "HR-LAP-2026-00001", "modified": "m", "docstatus": 1, "tf_ref": None,
               "employee": "HR-EMP-00001", "leave_type": "Casual leave", "from_date": "2026-12-20", "to_date": "2026-12-21",
               "half_day": 0, "half_day_date": None, "total_leave_days": 2, "status": "Approved",
               "description": "fever and a doctor's note", "leave_balance": 4.0, "leave_approver_name": "A Sharma",
               "leave_approver": "a@b.c", "employee_name": "Ravi"}
        text = ENV.from_string(body_template("on_submit", whole_doc=False, doctype="Leave Application")).render(doc=doc)
        body = json.loads(text)
        self.assertEqual(sorted(body["doc"]), sorted(["name", "employee", "leave_type", "from_date", "to_date", "half_day",
                                                      "half_day_date", "total_leave_days", "status", "docstatus", "tf_ref"]))
        for secret in ("fever", "A Sharma", "a@b.c", "Ravi", "4.0"):
            self.assertNotIn(secret, text)

    def test_a_holiday_list_body_carries_its_dates_and_weekly_offs_only(self):
        doc = {"doctype": "Holiday List", "name": "Karnataka 2027", "modified": "m", "docstatus": 0, "tf_ref": "hr-pack:holidays:ka:2027",
               "holiday_list_name": "Karnataka 2027", "from_date": "2027-01-01", "to_date": "2027-12-31", "weekly_off": "Sunday",
               "total_holidays": 2, "color": "#fff",
               "holidays": [{"holiday_date": "2027-01-26", "weekly_off": 0, "description": 'Republic "Day"'},
                            {"holiday_date": "2027-01-03", "weekly_off": 1, "description": "Sunday"}]}
        text = ENV.from_string(body_template("on_update", whole_doc=False, doctype="Holiday List")).render(doc=doc)
        body = json.loads(text)
        self.assertEqual(sorted(body["doc"]), sorted(["name", "holiday_list_name", "from_date", "to_date", "weekly_off", "tf_ref", "holidays"]))
        self.assertEqual(body["doc"]["holidays"], [{"holiday_date": "2027-01-26", "weekly_off": 0}, {"holiday_date": "2027-01-03", "weekly_off": 1}])
        self.assertNotIn("Republic", text)
        empty = json.loads(ENV.from_string(body_template("on_update", whole_doc=False, doctype="Holiday List")).render(doc=dict(doc, holidays=[])))
        self.assertEqual(empty["doc"]["holidays"], [])


    # testifield#484 (PR 451 reviews): an order's body is a field list, never the supplier's contacts or addresses
    def test_a_purchase_order_body_carries_its_fields_never_the_suppliers_contacts(self):
        doc = {"doctype": "Purchase Order", "name": "PUR-ORD-2026-00001", "modified": "m", "docstatus": 1, "tf_ref": "order:7:issued",
               "tf_user": "person:3", "supplier": "Test Supplier Ltd", "project": "P-01", "company": "ISPL",
               "transaction_date": "2026-12-19", "schedule_date": "2026-12-26", "grand_total": 1180.0, "currency": "INR",
               "status": "To Receive and Bill", "per_received": 0, "per_billed": 0,
               "contact_display": "Asha Rao", "contact_mobile": "98765 43210", "contact_email": "asha@test.example",
               "address_display": "12 Test Road", "items": [{"item_code": "CABLE", "rate": 1000}]}
        text = ENV.from_string(body_template("on_submit", whole_doc=False, doctype="Purchase Order")).render(doc=doc)
        body = json.loads(text)
        self.assertEqual(body["doc"]["grand_total"], 1180.0)
        self.assertEqual(body["tf_ref"], "order:7:issued")
        for secret in ("Asha", "98765", "asha@", "Test Road", "CABLE"):
            self.assertNotIn(secret, text)
        inv = json.loads(ENV.from_string(body_template("on_submit", whole_doc=False, doctype="Purchase Invoice")).render(doc=dict(doc, doctype="Purchase Invoice", bill_no="B-9", outstanding_amount=1180.0)))
        self.assertEqual(inv["doc"]["bill_no"], "B-9")
        self.assertNotIn("contact_display", inv["doc"])

    # testifield#564: the other documents Testifield posts carry their field lists too, never a party's contacts or a row
    def test_sales_invoice_payment_stock_and_receipt_bodies_carry_no_contact_or_row(self):
        doc = {"name": "X-1", "modified": "m", "docstatus": 1, "tf_ref": "t:1", "tf_user": "person:3", "customer": "Test Client Ltd",
               "supplier": "Test Supplier Ltd", "party": "Test Client Ltd", "grand_total": 100.0, "paid_amount": 100.0,
               "customer_address": "12 Test Road", "contact_display": "Asha Rao", "contact_mobile": "98765 43210",
               "contact_email": "asha@test.example", "address_display": "12 Test Road", "shipping_address": "12 Test Road",
               "items": [{"item_code": "CABLE"}], "references": [{"reference_name": "SINV-1"}]}
        for dt in ("Sales Invoice", "Payment Entry", "Stock Entry", "Purchase Receipt"):
            text = ENV.from_string(body_template("on_submit", whole_doc=False, doctype=dt)).render(doc=dict(doc, doctype=dt))
            body = json.loads(text)
            self.assertEqual(body["tf_ref"], "t:1", dt)
            for secret in ("Asha", "98765", "asha@", "Test Road", "CABLE", "SINV-1"):
                self.assertNotIn(secret, text, (dt, secret))

if __name__ == "__main__":
    unittest.main()
