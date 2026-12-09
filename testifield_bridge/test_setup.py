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


if __name__ == "__main__":
    unittest.main()
