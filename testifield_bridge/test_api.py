"""submit_unchanged (testifield#484; finance-core-bridge.md, Submits), without a site: a draft is submitted only while it
carries the tf_ref and the modified time the adapter compared, under the caller's own submit permission; a submitted
one is returned, a cancelled or edited one refused.

    python3 -B -m unittest testifield_bridge.test_api
"""
import importlib, sys, types, unittest


class _Throw(Exception):
    pass


def _stub():
    f = types.ModuleType("frappe")
    f.PermissionError = type("PermissionError", (_Throw,), {})
    f.ValidationError = type("ValidationError", (_Throw,), {})
    f._ = lambda s: s
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    def throw(msg, exc=None):
        raise (exc or _Throw)(msg)
    f.throw = throw
    f.session = types.SimpleNamespace(user="testifield@erp.internal")
    store = types.SimpleNamespace(may=True, may_row=True, submitted=[], cancelled=[], locked=[])

    class Doc(dict):
        def get(self, k, d=None): return dict.get(self, k, d)
        def __getattr__(self, k): return self[k]
        def submit(self):
            store.submitted.append(self["name"])
            self["docstatus"] = 1
        def cancel(self):
            store.cancelled.append(self["name"])
            self["docstatus"] = 2
    store.doc = Doc(name="PUR-ORD-0001", tf_ref="order:7:issued", docstatus=0, modified="2026-12-19 10:00:00.123456",
                    modified_by="testifield@erp.internal")
    def get_doc(dt, name, for_update=False):
        store.locked.append(for_update)
        return store.doc
    f.get_doc = get_doc
    f.has_permission = lambda dt, ptype, doc=None, user=None: store.may if doc is None else store.may_row
    store.passwords = set()
    f.db = types.SimpleNamespace(exists=lambda dt, filters=None: dt == "__Auth" and filters["name"] in store.passwords)
    f.store = store
    sys.modules["frappe"] = f
    return f, store


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False


@unittest.skipIf(REAL, "runs without a site")
class SubmitUnchanged(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("api", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.m = importlib.import_module("testifield_bridge.api")

    def ask(self, **k):
        a = dict(doctype="Purchase Order", name="PUR-ORD-0001", tf_ref="order:7:issued", modified="2026-12-19 10:00:00.123456")
        a.update(k)
        return self.m.submit_unchanged(**a)

    def test_the_compared_draft_is_submitted_under_a_lock(self):
        self.assertEqual(self.ask(), {"name": "PUR-ORD-0001", "docstatus": 1, "existing": False})
        self.assertEqual(self.store.submitted, ["PUR-ORD-0001"])
        self.assertEqual(self.store.locked, [True])

    def test_a_draft_edited_after_the_compare_is_refused_for_a_person(self):
        with self.assertRaisesRegex(self.m.ChangedSinceComparedError, "changed after it was compared"):
            self.ask(modified="2026-12-19 09:59:59.000001")
        self.assertTrue(issubclass(self.m.ChangedSinceComparedError, self.f.ValidationError), "a 417 refusal")
        self.assertEqual(self.store.submitted, [])

    # PR 558 security review: a draft an earlier attempt made and a person then edited is never submitted, whatever
    # modified time a retry read
    def test_a_draft_last_changed_by_anyone_else_is_refused_even_at_the_modified_read(self):
        self.store.doc["modified_by"] = "accounts.user@example.com"
        with self.assertRaisesRegex(self.m.ChangedSinceComparedError, "changed after it was compared"):
            self.ask()
        self.assertEqual(self.store.submitted, [])

    # PR 558 security review: a caller a person could sign in as never submits this way
    def test_a_caller_with_a_password_is_refused_before_the_read(self):
        self.store.passwords.add("testifield@erp.internal")
        with self.assertRaisesRegex(self.f.PermissionError, "has a password"):
            self.ask()
        self.assertEqual((self.store.locked, self.store.submitted), ([], []))

    def test_a_submitted_one_is_returned_a_cancelled_one_refused(self):
        self.store.doc["docstatus"] = 1
        self.assertEqual(self.ask(modified="anything"), {"name": "PUR-ORD-0001", "docstatus": 1, "existing": True})
        self.store.doc["docstatus"] = 2
        with self.assertRaisesRegex(_Throw, "is cancelled"):
            self.ask()
        self.assertEqual(self.store.submitted, [])

    def test_another_tf_ref_is_refused(self):
        with self.assertRaisesRegex(_Throw, "does not carry tf_ref"):
            self.ask(tf_ref="order:8:issued")
        self.assertEqual(self.store.submitted, [])

    def test_the_callers_own_submit_permission_doctype_and_row(self):
        self.store.may = False
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.assertEqual(self.store.locked, [], "refused before the read")
        self.store.may, self.store.may_row = True, False
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.assertEqual(self.store.submitted, [])

    def test_only_the_doctypes_testifield_posts_and_text_arguments(self):
        for k in (dict(doctype="Salary Slip"), dict(doctype="Employee"), dict(name={"like": "%"}), dict(tf_ref=""),
                  dict(modified=None)):
            with self.assertRaises(_Throw, msg=str(k)):
                self.ask(**k)
        self.assertEqual(self.store.locked, [])



@unittest.skipIf(REAL, "runs without a site")
class CancelUnchanged(unittest.TestCase):
    """testifield#564 (PR 558 review): a cancel only of the document as the adapter read it."""
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("api", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.m = importlib.import_module("testifield_bridge.api")
        self.store.doc["docstatus"] = 1

    def ask(self, **k):
        a = dict(doctype="Purchase Receipt", name="PUR-ORD-0001", tf_ref="order:7:issued", modified="2026-12-19 10:00:00.123456")
        a.update(k)
        return self.m.cancel_unchanged(**a)

    def test_the_document_as_read_is_cancelled_under_a_lock(self):
        self.assertEqual(self.ask(), {"name": "PUR-ORD-0001", "docstatus": 2, "existing": False})
        self.assertEqual((self.store.cancelled, self.store.locked), (["PUR-ORD-0001"], [True]))

    def test_one_changed_since_it_was_read_is_refused_for_a_person(self):
        with self.assertRaisesRegex(self.m.ChangedSinceComparedError, "changed after it was read"):
            self.ask(modified="2026-12-19 11:00:00.000001")
        self.assertEqual(self.store.cancelled, [])

    def test_a_cancelled_one_is_returned_a_draft_refused(self):
        self.store.doc["docstatus"] = 2
        self.assertEqual(self.ask(modified="any"), {"name": "PUR-ORD-0001", "docstatus": 2, "existing": True})
        self.store.doc["docstatus"] = 0
        with self.assertRaisesRegex(_Throw, "nothing to cancel"):
            self.ask()
        self.assertEqual(self.store.cancelled, [])

    def test_the_same_guards_as_a_submit(self):
        for k in (dict(doctype="Attendance"), dict(tf_ref="other"), dict(name=["x"]), dict(modified="")):
            with self.assertRaises(_Throw, msg=str(k)):
                self.ask(**k)
        self.store.may = False
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.store.may = True
        self.store.passwords.add("testifield@erp.internal")
        with self.assertRaisesRegex(self.f.PermissionError, "has a password"):
            self.ask()
        self.assertEqual(self.store.cancelled, [])


if __name__ == "__main__":
    unittest.main()
