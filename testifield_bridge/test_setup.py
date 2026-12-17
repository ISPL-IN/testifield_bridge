"""The finance side's custom fields (testifield#399), without a site: Purchase Order carries tf_ref and
tf_user like every doctype the posting map writes, and Purchase Order Item carries tf_line, read-only.

    python3 -B -m unittest testifield_bridge.test_setup
"""
import importlib, sys, types, unittest


def _stub():
    f = types.ModuleType("frappe")
    f.store = types.SimpleNamespace(fields=None, commits=0)
    f.db = types.SimpleNamespace(commit=lambda: setattr(f.store, "commits", f.store.commits + 1))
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
        self.assertEqual(names, ["tf_ref", "tf_user"])

    def test_purchase_order_item_carries_tf_line_read_only(self):
        self.setup.ensure_custom_fields()
        (line,) = self.f.store.fields["Purchase Order Item"]
        self.assertEqual((line["fieldname"], line["fieldtype"], line["read_only"], line["no_copy"]), ("tf_line", "Data", 1, 0))
        self.assertEqual(line["length"], 140)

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
