"""The pay-bearing letters (testifield#283), without a site: setup_letters makes each TF print format
once and checks every merge field; letter_pdf refuses what the spec refuses and hashes the HTML.

    python3 -B -m unittest testifield_bridge.test_letters
"""
import base64, hashlib, importlib, json, sys, types, unittest

from jinja2.sandbox import SandboxedEnvironment


class _Throw(Exception):
    pass


def _stub():
    f = types.ModuleType("frappe")
    f.PermissionError = type("PermissionError", (_Throw,), {})
    f._ = lambda s: s
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    def throw(msg, exc=None):
        raise (exc or _Throw)(msg)
    f.throw = throw
    f.session = types.SimpleNamespace(user="testifield-hr@erp.internal")
    store = types.SimpleNamespace(docs={}, inserted=[], no_field=set(), unreadable=set(), commits=0)
    f.store = store

    def get_value(dt, name, fields=None, as_dict=False):
        d = store.docs.get((dt, name))
        if d is None:
            return None
        if isinstance(fields, str):
            return d.get(fields)
        return types.SimpleNamespace(**{k: d.get(k) for k in fields})
    store.not_submittable = {"Appointment Letter"}
    f.db = types.SimpleNamespace(get_value=get_value, exists=lambda dt, n: (dt, n) in store.docs,
                                 commit=lambda: setattr(store, "commits", store.commits + 1))
    f.get_meta = lambda dt: types.SimpleNamespace(has_field=lambda fn: (dt, fn) not in store.no_field,
                                                  is_submittable=dt not in store.not_submittable)
    f.has_permission = lambda dt, ptype, doc=None, user=None: doc not in store.unreadable

    class Doc(dict):
        def __getattr__(self, k):
            return self.get(k)
        def __setattr__(self, k, v):
            self[k] = v
        def get_formatted(self, k, *a):
            return "" if self.get(k) is None else str(self.get(k))
        def insert(self, ignore_permissions=False):
            store.docs[(self["doctype"], self["name"])] = dict(self)
            store.inserted.append(self["name"])
    def get_doc(dt, name=None):
        if isinstance(dt, dict):
            return Doc(dt)
        return Doc(store.docs[(dt, name)])
    f.get_doc = get_doc

    env = SandboxedEnvironment()
    def render_template(template, context):
        store.rendered_from = template
        return env.from_string(template).render(**context)
    f.render_template = render_template
    utils = types.ModuleType("frappe.utils")
    pdf = types.ModuleType("frappe.utils.pdf")
    pdf.get_pdf = lambda h: b"%PDF " + h.encode()
    utils.pdf = pdf
    sys.modules.update({"frappe": f, "frappe.utils": utils, "frappe.utils.pdf": pdf})
    return f, store


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False

# the pack's four letters, as hr-setup.sh passes them (testifield's ops/erpnext/letters.json)
PACK = [
    {"id": "offer", "label": "Offer", "version": 1, "merge_fields": [
        "full_name", "designation", "grade", "location_or_site", "offer_valid_until", "letter_date",
        "company_name", "signatory_name", "signatory_role"]},
    {"id": "appointment", "label": "Appointment", "version": 1, "merge_fields": [
        "full_name", "employee_code", "designation", "department", "grade", "location_or_site", "reports_to_name",
        "date_of_joining", "employment_type", "probation_months", "notice_days", "weekly_off", "letter_date",
        "company_name", "company_address", "letterhead", "signatory_name", "signatory_role"]},
    {"id": "increment", "label": "Increment", "version": 1, "merge_fields": [
        "full_name", "employee_code", "designation", "effective_date", "review_period", "letter_date",
        "company_name", "signatory_name", "signatory_role"]},
    {"id": "full_and_final", "label": "Full and final statement", "version": 1, "merge_fields": [
        "full_name", "employee_code", "relieving_date", "letter_date", "company_name", "signatory_name",
        "signatory_role"]},
]
OFFER = "HR-OFF-2026-00001"
SENT = {"grade": "G3", "location_or_site": "Site 4", "offer_valid_until": "2026-12-20",
        "signatory_name": "A. Sharma", "signatory_role": "HR Head"}


@unittest.skipIf(REAL, "runs without a site")
class Letters(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("letters", "recruitment", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.l = importlib.import_module("testifield_bridge.letters")
        self.l.setup_letters(json.dumps(PACK))
        self.store.docs[("Job Offer", OFFER)] = {
            "doctype": "Job Offer", "name": OFFER, "docstatus": 1, "tf_ref": "hire:1:offer:1", "applicant_name": "Ravi <b>K</b>",
            "designation": "Lineman", "offer_date": "2026-12-05", "company": "ISPL",
            "offer_terms": [{"offer_term": "CTC", "value": "4,20,000"}]}

    def pdf(self, **k):
        a = dict(doctype="Job Offer", name=OFFER, tf_ref="hire:1:offer:1", tf_user="ravi.hr",
                 print_format="TF Offer 1", fields=dict(SENT))
        a.update(k)
        return self.l.letter_pdf(**a)

    # setup_letters
    def test_one_format_per_letter_named_by_label_and_version(self):
        self.assertEqual(self.store.inserted, ["TF Offer 1", "TF Appointment 1", "TF Increment 1",
                                               "TF Full and final statement 1"])
        pf = self.store.docs[("Print Format", "TF Increment 1")]
        self.assertEqual((pf["doc_type"], pf["custom_format"], pf["print_format_type"]), ("Employee Promotion", 1, "Jinja"))

    def test_an_existing_format_is_never_edited(self):
        out = self.l.setup_letters(PACK)
        self.assertEqual(out["made"], [])
        self.store.docs[("Print Format", "TF Offer 1")]["html"] = "kept"
        with self.assertRaisesRegex(_Throw, "TF Offer 1 exists and is not the frame"):
            self.l.setup_letters(PACK)
        self.assertEqual(self.store.docs[("Print Format", "TF Offer 1")]["html"], "kept")

    def test_a_new_version_is_a_new_format(self):
        out = self.l.setup_letters([dict(PACK[0], version=2)])
        self.assertEqual(out["made"], ["TF Offer 2"])

    def test_a_merge_field_from_neither_source_fails_at_load_naming_letter_and_field(self):
        with self.assertRaisesRegex(_Throw, "letter offer: merge field basic_pay"):
            self.l.setup_letters([dict(PACK[0], version=3, merge_fields=PACK[0]["merge_fields"] + ["basic_pay"])])

    def test_a_document_field_missing_on_the_site_fails_at_load(self):
        self.store.no_field.add(("Job Offer", "offer_date"))
        with self.assertRaisesRegex(_Throw, "letter offer: Job Offer has no field offer_date"):
            self.l.setup_letters([dict(PACK[0], version=4)])

    def test_an_unknown_letter_is_refused(self):
        with self.assertRaisesRegex(_Throw, "relieving"):
            self.l.setup_letters([{"id": "relieving", "label": "Relieving", "version": 1, "merge_fields": []}])

    def test_no_sent_list_names_pay(self):
        for spec in self.l.LETTERS.values():
            for k in spec["sent"]:
                self.assertFalse(any(w in k for w in self.l.PAY_WORDS), k)

    def test_a_sent_list_naming_pay_fails_at_load(self):
        self.l.LETTERS["offer"]["sent"].append("monthly_ctc")
        with self.assertRaisesRegex(_Throw, "names pay"):
            self.l.setup_letters([dict(PACK[0], version=5)])

    # letter_pdf
    def test_renders_document_and_sent_fields_with_pay_from_the_document(self):
        out = self.pdf()
        html = base64.b64decode(out["pdf"])[5:].decode()
        self.assertIn("G3", html)
        self.assertIn("4,20,000", html)
        self.assertIn("Lineman", html)
        self.assertEqual(out["sha256"], hashlib.sha256(html.encode()).hexdigest())

    def test_document_and_sent_values_are_escaped(self):
        html = base64.b64decode(self.pdf(fields=dict(SENT, grade="G3 & up"))["pdf"])[5:].decode()
        self.assertIn("Ravi &lt;b&gt;K&lt;/b&gt;", html)
        self.assertIn("G3 &amp; up", html)

    def test_same_inputs_same_hash_and_a_changed_field_a_new_one(self):
        self.assertEqual(self.pdf()["sha256"], self.pdf()["sha256"])
        self.assertNotEqual(self.pdf()["sha256"], self.pdf(fields=dict(SENT, grade="G4"))["sha256"])

    def test_writes_nothing(self):
        before = {k: dict(v) for k, v in self.store.docs.items()}
        self.pdf()
        self.assertEqual(self.store.docs, before)
        self.assertEqual(self.store.commits, 1)              # setup's only

    def test_only_the_hr_user(self):
        self.f.session.user = "someone@x"
        with self.assertRaises(self.f.PermissionError):
            self.pdf()

    def test_refuses_a_wrong_tf_ref(self):
        with self.assertRaisesRegex(_Throw, "does not carry"):
            self.pdf(tf_ref="hire:1:offer:2")

    def test_refuses_an_unreadable_document(self):
        self.store.unreadable.add(OFFER)
        with self.assertRaises(self.f.PermissionError):
            self.pdf()

    def test_refuses_a_format_that_is_not_tf_or_for_another_doctype(self):
        self.store.docs[("Print Format", "Standard")] = {"doc_type": "Job Offer", "custom_format": 1, "html": ""}
        for pf in ("Standard", "TF Increment 1", "TF Nothing 1"):
            with self.assertRaisesRegex(_Throw, "not a TF print format"):
                self.pdf(print_format=pf)

    def test_refuses_a_doctype_that_is_not_a_letter(self):
        with self.assertRaisesRegex(_Throw, "not a letter"):
            self.pdf(doctype="Salary Slip")

    def test_sent_keys_must_be_exactly_the_letters(self):
        for fields in ({k: v for k, v in SENT.items() if k != "grade"}, dict(SENT, ctc="9"), ["G3"], "not json"):
            with self.assertRaisesRegex(_Throw, "fields"):
                self.pdf(fields=fields)

    def test_sent_values_are_short_plain_text(self):
        for bad in ("x" * 141, "a<b", "a\nb", 5, None, "", "  "):
            with self.assertRaisesRegex(_Throw, "grade"):
                self.pdf(fields=dict(SENT, grade=bad))

    def test_fields_may_come_as_json(self):
        self.assertTrue(self.pdf(fields=json.dumps(SENT))["sha256"])

    def test_refuses_a_bad_tf_user(self):
        with self.assertRaisesRegex(_Throw, "tf_user"):
            self.pdf(tf_user="a<b")

    # security review of testifield PR 382
    def test_a_tf_format_edited_in_desk_or_made_by_hand_is_refused(self):
        self.store.docs[("Print Format", "TF Offer 1")]["html"] += "{{ frappe.get_all('Salary Slip') }}"
        with self.assertRaisesRegex(_Throw, "changed after it was made"):
            self.pdf()
        self.store.docs[("Print Format", "TF Offer 9")] = {"doc_type": "Job Offer", "custom_format": 1,
                                                            "print_format_type": "Jinja", "html": "{{ doc.name }}"}
        with self.assertRaisesRegex(_Throw, "changed after it was made"):
            self.pdf(print_format="TF Offer 9")

    def test_a_tf_name_out_of_form_or_not_jinja_is_refused(self):
        self.store.docs[("Print Format", "TF Offer 1")]["print_format_type"] = "JS"
        with self.assertRaisesRegex(_Throw, "not a TF print format"):
            self.pdf()
        with self.assertRaisesRegex(_Throw, "not a TF print format"):
            self.pdf(print_format="TF Offer")

    def test_a_draft_or_cancelled_document_issues_no_letter(self):
        for st in (0, 2):
            self.store.docs[("Job Offer", OFFER)]["docstatus"] = st
            with self.assertRaisesRegex(_Throw, "not submitted"):
                self.pdf()

    def test_a_render_without_the_sent_fields_is_refused(self):
        self.store.docs[("Print Format", "TF Offer 1")]["html"] = "{{ doc.applicant_name }}"
        self.l._frame = lambda letter, label: "{{ doc.applicant_name }}"   # a print path that drops tf_sent
        with self.assertRaisesRegex(_Throw, "rendered without the fields"):
            self.pdf()

    def test_quotes_in_a_sent_value_match_the_frames_escaping(self):
        self.assertTrue(self.pdf(fields=dict(SENT, signatory_name="A. D'Souza"))["sha256"])

    def test_a_label_or_version_out_of_form_fails_at_load(self):
        for bad in ("{{ x }}", "Offer {% raw %}", "", 5):
            with self.assertRaisesRegex(_Throw, "label must be plain words"):
                self.l.setup_letters([dict(PACK[0], label=bad, version=6)])
        for bad in ("2", 1.5, True, 0):
            with self.assertRaisesRegex(_Throw, "version must be a whole number"):
                self.l.setup_letters([dict(PACK[0], version=bad)])

    def test_a_template_leaving_out_a_field_the_frame_prints_fails_at_load(self):
        with self.assertRaisesRegex(_Throw, "does not name"):
            self.l.setup_letters([dict(PACK[0], version=7, merge_fields=PACK[0]["merge_fields"][1:])])

    def test_renders_the_frame_it_checked_never_a_second_read_of_the_format(self):
        self.pdf()
        self.assertEqual(self.store.rendered_from, self.l._frame("offer", "Offer"))

    def test_each_sent_value_is_checked_in_its_own_place(self):
        # every other field in its place, and G3 printed, but not in grade's own place
        self.l._frame = lambda letter, label: "<p>G3</p>" + "".join(
            f'<span data-tf-sent="{k}">{{{{ doc.tf_sent.{k} }}}}</span>' for k in SENT if k != "grade")
        self.store.docs[("Print Format", "TF Offer 1")]["html"] = self.l._frame("offer", "Offer")
        with self.assertRaisesRegex(_Throw, "rendered without the fields"):
            self.pdf()

    def test_a_rejected_job_offer_issues_no_letter(self):
        self.store.docs[("Job Offer", OFFER)]["status"] = "Rejected"
        with self.assertRaisesRegex(_Throw, "was rejected"):
            self.pdf()


if __name__ == "__main__":
    unittest.main()
