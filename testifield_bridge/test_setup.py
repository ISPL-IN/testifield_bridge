"""The finance side's custom fields (testifield#399), without a site: Purchase Order carries tf_ref and
tf_user like every doctype the posting map writes, and Purchase Order Item carries tf_line, read-only.

    python3 -B -m unittest testifield_bridge.test_setup
"""
import importlib, sys, types, unittest


def _stub():
    f = types.ModuleType("frappe")
    f.store = types.SimpleNamespace(fields=None, commits=0)
    f.db = types.SimpleNamespace(commit=lambda: setattr(f.store, "commits", f.store.commits + 1))
    # tf_ref columns and the documents' tf_refs per doctype, for the unique index (testifield#484)
    f.store.columns, f.store.refs, f.store.sql, f.store.logs = set(), {}, [], []
    f.db.has_column = lambda dt, col: dt in f.store.columns
    def sql(q, *a):
        f.store.sql.append(q)
        dt = q.split("`tab", 1)[1].split("`", 1)[0]
        refs = f.store.refs.get(dt, [])
        if q.startswith("select") and "tf_ref = ''" in q:
            return [[refs.count("")]]
        if q.startswith("update"):
            f.store.refs[dt] = [None if r == "" else r for r in refs]
            return []
        seen = [r for r in refs if r]
        return [[len({r for r in seen if seen.count(r) > 1})]]
    f.db.sql = sql
    f.log_error = lambda title=None, message=None: f.store.logs.append((title, message))
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    f.store.webhooks = {}
    f.store.disabled = []
    class Wh(dict):
        def __getattr__(self, k): return self.get(k)
        def __setattr__(self, k, v): self[k] = v
        def set(self, k, v): self[k] = list(v)
        def append(self, k, v): self.setdefault(k, []).append(v)
        def get_password(self, *a, **k): return "s"
        def save(self): f.store.webhooks[self["name"]] = self
    _new = lambda: Wh(flags=types.SimpleNamespace(ignore_permissions=False, name_set=False))
    def exists(dt, name=None):
        return name in f.store.webhooks if dt == "Webhook" else True
    def set_value(dt, name, field, value):
        f.store.webhooks[name][field] = value
        f.store.disabled.append(name)
    f.db.exists, f.db.set_value = exists, set_value
    f.get_doc = lambda dt, name: f.store.webhooks[name]
    f.new_doc = lambda dt: _new()
    f.get_meta = lambda dt: types.SimpleNamespace(is_submittable=dt in ("Leave Application", "Employee Promotion"))
    f._ = lambda s: s
    f.ValidationError = type("ValidationError", (Exception,), {})
    utils = types.ModuleType("frappe.utils")
    pw = types.ModuleType("frappe.utils.password")
    pw.get_decrypted_password = lambda *a, **k: None
    cf = types.ModuleType("frappe.custom.doctype.custom_field.custom_field")
    def create_custom_fields(fields, ignore_validate=False, update=False):
        f.store.fields = fields
    cf.create_custom_fields = create_custom_fields
    for m in ("frappe.custom", "frappe.custom.doctype", "frappe.custom.doctype.custom_field"):
        sys.modules[m] = types.ModuleType(m)
    sys.modules.update({"frappe": f, "frappe.utils": utils, "frappe.utils.password": pw,
                        "frappe.custom.doctype.custom_field.custom_field": cf})
    return f


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False


@unittest.skipIf(REAL, "runs without a site")
class Setup(unittest.TestCase):
    def setUp(self):
        self.f = _stub()
        import testifield_bridge
        for m in ("setup", "api", "webhook_body"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.setup = importlib.import_module("testifield_bridge.setup")
        self.api = importlib.import_module("testifield_bridge.api")

    def test_purchase_order_is_a_doctype_testifield_posts_to(self):
        self.assertIn("Purchase Order", self.api.TF_DOCTYPES)
        self.setup.ensure_custom_fields()
        names = [x["fieldname"] for x in self.f.store.fields["Purchase Order"]]
        self.assertEqual(names, ["tf_ref", "tf_user", "tf_supersedes"])

    def test_purchase_order_item_carries_tf_line_read_only(self):
        self.setup.ensure_custom_fields()
        (line,) = self.f.store.fields["Purchase Order Item"]
        self.assertEqual((line["fieldname"], line["fieldtype"], line["read_only"], line["no_copy"]), ("tf_line", "Data", 1, 0))
        self.assertEqual(line["length"], 140)

    # testifield#484 (PR 451 review 7): one document per tf_ref, by the database
    def test_tf_ref_is_unique_where_no_two_documents_share_one(self):
        self.f.store.columns = {"Purchase Order", "Journal Entry"}
        self.f.store.refs = {"Purchase Order": ["order:1:issued", "", None, None], "Journal Entry": ["je:1", "je:2"]}
        self.setup.ensure_custom_fields()
        for dt in self.api.TF_DOCTYPES:
            (ref,) = [x for x in self.f.store.fields[dt] if x["fieldname"] == "tf_ref"]
            self.assertEqual(ref["unique"], 1, dt)
        self.assertEqual(self.f.store.logs, [])
        self.assertFalse([q for q in self.f.store.sql if q.startswith("update")], "nothing is rewritten")

    # PR 558 security reviews: documents sharing an empty tf_ref would clash; the index waits, nothing is rewritten
    def test_documents_sharing_an_empty_tf_ref_keep_the_plain_index_and_nothing_is_rewritten(self):
        self.f.store.columns = {"Journal Entry"}
        self.f.store.refs = {"Journal Entry": ["je:1", "", ""]}
        self.setup.ensure_custom_fields()
        (ref,) = [x for x in self.f.store.fields["Journal Entry"] if x["fieldname"] == "tf_ref"]
        self.assertEqual(ref["unique"], 0)
        self.assertEqual(self.f.store.logs, [("Testifield: Journal Entry tf_ref not unique",
                                              "Journal Entry: 2 documents carry an empty tf_ref; the unique index waits")])
        self.assertEqual(self.f.store.refs["Journal Entry"], ["je:1", "", ""])
        self.assertFalse([q for q in self.f.store.sql if q.startswith("update")])

    def test_a_doctype_where_two_documents_share_a_tf_ref_keeps_the_plain_index_and_logs_the_count_only(self):
        self.f.store.columns = {"Purchase Invoice"}
        self.f.store.refs = {"Purchase Invoice": ["pi:7", "pi:7", ""]}
        self.setup.ensure_custom_fields()
        (ref,) = [x for x in self.f.store.fields["Purchase Invoice"] if x["fieldname"] == "tf_ref"]
        self.assertEqual(ref["unique"], 0)
        self.assertEqual(ref["search_index"], 1)
        self.assertEqual(self.f.store.logs, [("Testifield: Purchase Invoice tf_ref not unique",
                                              "Purchase Invoice: 1 tf_ref values are carried by more than one document; the unique index waits")])
        self.assertEqual(self.f.store.refs["Purchase Invoice"], ["pi:7", "pi:7", ""], "nothing changed where the index waits")

    # PR 558 security review: a duplicate arriving between the check and the index never stops the migrate
    def test_an_index_that_fails_to_set_leaves_the_plain_index_and_the_migrate_goes_on(self):
        calls = []
        cf = sys.modules["frappe.custom.doctype.custom_field.custom_field"]
        def create(fields, ignore_validate=False, update=False):
            calls.append({dt: [x["unique"] for x in fs if x["fieldname"] == "tf_ref"] for dt, fs in fields.items() if dt in self.api.TF_DOCTYPES})
            if len(calls) == 1:
                raise RuntimeError("Duplicate entry for key tf_ref")
            self.f.store.fields = fields
        cf.create_custom_fields = create
        self.f.db.rollback = lambda: None
        self.f.db.is_unique_key_violation = lambda e: "Duplicate entry" in str(e)
        self.setup.ensure_custom_fields()
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(u == [1] for u in calls[0].values()))
        self.assertTrue(all(u == [0] for u in calls[1].values()))
        self.assertEqual(self.f.store.logs[-1][0], "Testifield: tf_ref unique index not set")

    # PR 558 security review: the finance integration user signs in by API key only, never to Desk
    def test_an_integration_user_with_a_password_is_refused(self):
        class Refused(Exception):
            pass
        def throw(msg, exc=None):
            raise Refused(msg)
        self.f.throw = throw
        self.f.db.exists = lambda dt, name=None: dt in ("User", "__Auth")
        self.f.get_doc = lambda dt, name: self.fail("nothing is changed on a user a person can sign in as")
        with self.assertRaisesRegex(Refused, "has a password"):
            self.setup.make_integration_user()

    def test_any_other_failure_setting_the_fields_stops_the_migrate(self):
        cf = sys.modules["frappe.custom.doctype.custom_field.custom_field"]
        def create(fields, ignore_validate=False, update=False):
            raise RuntimeError("Lock wait timeout exceeded")
        cf.create_custom_fields = create
        self.f.db.rollback = lambda: None
        self.f.db.is_unique_key_violation = lambda e: "Duplicate entry" in str(e)
        with self.assertRaisesRegex(RuntimeError, "Lock wait"):
            self.setup.ensure_custom_fields()

    # testifield#484 (PR 451 reviews): an order or an invoice reaches Testifield only if Testifield made it, as a field list
    def test_order_and_invoice_webhooks_carry_a_tf_ref_condition_and_a_field_list(self):
        hr = importlib.import_module("testifield_bridge.hr")
        hr.hrms_installed = lambda: False
        self.f.get_meta = lambda dt: types.SimpleNamespace(is_submittable=dt in ("Purchase Order", "Purchase Invoice", "Journal Entry"))
        self.setup.ensure_webhooks(url="https://tf.example/hook", secret="s")
        w = self.f.store.webhooks
        for dt in ("Purchase Order", "Purchase Invoice"):
            for ev in ("after_insert", "on_submit", "on_cancel", "on_update_after_submit"):
                self.assertEqual(w[f"TF {dt} {ev}"]["condition"], "doc.tf_ref", (dt, ev))
                body = w[f"TF {dt} {ev}"]["webhook_json"]
                self.assertNotIn("doc | tojson", body)
                self.assertNotIn("contact", body)
                self.assertIn('"grand_total"', body)
        self.assertEqual(w["TF Journal Entry on_submit"]["condition"], "")
        self.assertIn('"doc": {{ doc | tojson }}', w["TF Journal Entry on_submit"]["webhook_json"])
        # testifield#564: the other four too; Journal Entry keeps its whole document and Desk's (project-finance.md 11)
        self.f.get_meta = lambda dt: types.SimpleNamespace(is_submittable=dt not in ("Project", "Warehouse", "Cost Center"))
        self.setup.ensure_webhooks(url="https://tf.example/hook", secret="s")
        for dt in ("Sales Invoice", "Payment Entry", "Stock Entry", "Purchase Receipt"):
            self.assertEqual(w[f"TF {dt} on_submit"]["condition"], "doc.tf_ref", dt)
            self.assertNotIn("doc | tojson", w[f"TF {dt} on_submit"]["webhook_json"], dt)
        self.assertEqual(w["TF Journal Entry on_cancel"]["condition"], "")
        self.assertEqual(w["TF Project on_update"]["condition"], "")

    # testifield#444
    def test_leave_and_holiday_webhooks_on_their_own_events_stale_ones_switched_off(self):
        hr = importlib.import_module("testifield_bridge.hr")
        hr.hrms_installed = lambda: True
        hr.hr_doctypes_present = lambda: ["Leave Application", "Holiday List", "Employee Promotion"]
        self.f.store.webhooks["TF Leave Application after_insert"] = self.f.new_doc("Webhook")
        self.f.store.webhooks["TF Leave Application after_insert"].update(name="TF Leave Application after_insert", enabled=1)
        self.f.db.set_value = lambda *a: self.fail("switched off through the document's save, never a raw set_value")
        self.setup.ensure_webhooks(url="https://tf.example/hook", secret="s")
        w = self.f.store.webhooks
        self.assertEqual(sorted(k for k in w if k.startswith("TF Leave Application") and w[k].get("enabled")),
                         ["TF Leave Application on_cancel", "TF Leave Application on_submit"])
        self.assertEqual(w["TF Leave Application after_insert"]["enabled"], 0)
        # only a leave of an Employee Testifield made, never anyone else's on the site (PR 458 security review)
        self.assertEqual(w["TF Leave Application on_submit"]["condition"], 'doc.get("tf_employee_ref")')
        self.assertEqual(w["TF Leave Application on_cancel"]["condition"], 'doc.get("tf_employee_ref")')
        self.assertEqual(sorted(k for k in w if k.startswith("TF Holiday List")), ["TF Holiday List on_update"])
        self.assertEqual(w["TF Holiday List on_update"]["condition"], "")
        self.assertIn('"holidays": [', w["TF Holiday List on_update"]["webhook_json"])
        self.assertEqual(w["TF Employee Promotion on_submit"]["condition"], "doc.tf_ref")
        self.assertIn("Holiday List", hr.HR_DOCTYPES)


if __name__ == "__main__":
    unittest.main()
