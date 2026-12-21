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


@unittest.skipIf(REAL, "runs without a site")
class AmendOrder(unittest.TestCase):
    """testifield#402: an order with a receipt or a bill is amended through Update Items, relabelled, its new lines
    carrying tf_line, and a comment naming who asked; anything else Update Items cannot do as asked is refused."""
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("api", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        st, d = self.store, self.store.doc
        Doc = type(d)
        d.update(docstatus=1, items=[Doc(name="row1", tf_line="L1", item_code="CEM", uom="Bag", conversion_factor=1, qty=10),
                                     Doc(name="row2", tf_line="L2", item_code="STL", uom="Kg", conversion_factor=1, qty=5)])
        st.calls, st.set, st.comments = [], [], []
        st.added_rows = []
        def get_value(dt, name, field):
            return d.get(field)
        def set_value(dt, name, field, value=None, update_modified=True):
            for k, v in (field.items() if isinstance(field, dict) else [(field, value)]):
                st.set.append((dt, name, k, v, update_modified))
                if dt == "Purchase Order":
                    d[k] = v
        self.f.db.get_value, self.f.db.set_value = get_value, set_value
        st.billed, st.other_under_new = {}, False
        self.f.db.sql = lambda q, args: [[st.billed.get(args[0], 0)]]
        self.f.db.exists = lambda dt, filters=None: (filters["name"] in st.passwords if dt == "__Auth"
                                                     else dt == "Purchase Order" and st.other_under_new)
        st.new_warehouse = None
        self.f.get_all = lambda dt, filters=None, fields=None, order_by=None: (
            [{"name": "row1", "idx": 1}, {"name": "row2", "idx": 2}] + [{"name": n, "idx": 3 + i, "warehouse": st.new_warehouse} for i, n in enumerate(st.added_rows)])
        d.add_comment = lambda kind, text: st.comments.append(text)
        u = types.ModuleType("frappe.utils")
        u.escape_html = lambda s: s.replace("<", "&lt;").replace(">", "&gt;")
        sys.modules["frappe.utils"] = u
        def update_child_qty_rate(parent_doctype, trans_items, parent_doctype_name, child_docname="items"):
            import json
            rows = json.loads(trans_items)
            st.tf_ref_at_update = d["tf_ref"]
            st.calls.append((parent_doctype, rows, parent_doctype_name))
            st.added_rows += ["new%d" % i for i, r in enumerate(rows) if not r["docname"]]
        for mod in ("erpnext", "erpnext.controllers", "erpnext.controllers.accounts_controller"):
            sys.modules[mod] = types.ModuleType(mod)
        sys.modules["erpnext.controllers.accounts_controller"].update_child_qty_rate = update_child_qty_rate
        self.m = importlib.import_module("testifield_bridge.api")

    def tearDown(self):
        for mod in ("frappe.utils", "erpnext", "erpnext.controllers", "erpnext.controllers.accounts_controller"):
            sys.modules.pop(mod, None)

    def ask(self, **k):
        a = dict(name="PUR-ORD-0001", tf_ref="order:7:issued", new_tf_ref="order:9:issued", modified="2026-12-19 10:00:00.123456",
                 tf_user="user:41", items=[dict(tf_line="L1", item_code="CEM", uom="Bag", qty=12, rate=400, schedule_date="2027-01-10"),
                                           dict(tf_line="L2", item_code="STL", uom="Kg", qty=5, rate=70, schedule_date="2027-01-10")])
        a.update(k)
        return self.m.amend_order(**a)

    def test_update_items_with_every_line_then_relabelled_with_a_comment(self):
        self.assertEqual(self.ask(), {"name": "PUR-ORD-0001", "tf_ref": "order:9:issued", "docstatus": 1, "existing": False})
        self.assertEqual(self.store.tf_ref_at_update, "order:9:issued", "relabelled before Update Items saves, for the webhook")
        (dt, rows, name), = self.store.calls
        self.assertEqual((dt, name, [r["docname"] for r in rows], rows[0]["qty"]), ("Purchase Order", "PUR-ORD-0001", ["row1", "row2"], 12))
        self.assertIn(("Purchase Order", "PUR-ORD-0001", "tf_ref", "order:9:issued", False), self.store.set)
        self.assertEqual(self.store.comments, ["Amended by Testifield, asked by user:41: order:7:issued is now order:9:issued"])
        self.assertTrue(self.store.locked[0], "the order is locked before anything is read from it")

    def test_an_added_line_gets_its_tf_line(self):
        self.ask(items=[dict(tf_line="L1", item_code="CEM", uom="Bag", qty=10, rate=400, schedule_date="2027-01-10"),
                        dict(tf_line="L2", item_code="STL", uom="Kg", qty=5, rate=70, schedule_date="2027-01-10"),
                        dict(tf_line="L3", item_code="SND", uom="Cft", qty=100, rate=50, schedule_date="2027-01-12")])
        self.assertEqual(self.store.calls[0][1][2]["docname"], None)
        self.assertIn(("Purchase Order Item", "new2", "tf_line", "L3", False), self.store.set)

    def test_a_line_left_out_or_changed_in_kind_is_refused_before_update_items(self):
        L2 = dict(tf_line="L2", item_code="STL", qty=5, rate=70)
        for items in ([dict(tf_line="L1", item_code="CEM", uom="Bag", qty=10, rate=400)],
                      [dict(tf_line="L1", item_code="OPC", uom="Bag", qty=10, rate=400), L2],
                      [dict(tf_line="L1", item_code="CEM", uom="Kg", qty=10, rate=400), L2],
                      # PR 33 review: a line with no item, no rate, a negative rate or a zero quantity
                      [dict(tf_line="L1", qty=20, rate=450), L2],
                      [dict(tf_line="L1", item_code="CEM", qty=20), L2],
                      [dict(tf_line="L1", item_code="CEM", qty=20, rate=-1), L2],
                      [dict(tf_line="L1", item_code="CEM", qty=0, rate=400), L2],
                      [dict(tf_line="L1", item_code="CEM", qty="20", rate=400), L2]):
            with self.assertRaises(self.m.AmendRefusedError, msg=str(items)):
                self.ask(items=items)
        self.assertEqual((self.store.calls, self.store.set), ([], []))

    # PR 33 review: billed is a quantity, from the submitted invoice lines against the row, not an amount
    def test_a_quantity_below_what_was_received_or_billed_is_refused(self):
        for setup in (lambda: self.store.doc["items"][0].update(received_qty=11),
                      lambda: self.store.billed.update(row1=11)):
            self.store.doc["items"][0]["received_qty"] = 0
            self.store.billed.clear()
            setup()
            with self.assertRaisesRegex(self.m.AmendRefusedError, "below what was received or billed"):
                self.ask(items=[dict(tf_line="L1", item_code="CEM", qty=10, rate=900), dict(tf_line="L2", item_code="STL", qty=5, rate=70)])
        self.assertEqual(self.store.calls, [])

    # PR 616 review: a received or billed line keeps its rate
    def test_a_rate_change_on_a_received_or_billed_line_is_refused(self):
        self.store.doc["items"][0].update(rate=400, received_qty=2)
        with self.assertRaisesRegex(self.m.AmendRefusedError, "its rate changes"):
            self.ask(items=[dict(tf_line="L1", item_code="CEM", qty=12, rate=380), dict(tf_line="L2", item_code="STL", qty=5, rate=70)])
        self.assertEqual(self.store.calls, [])
        self.ask(items=[dict(tf_line="L1", item_code="CEM", qty=12, rate=400), dict(tf_line="L2", item_code="STL", qty=5, rate=60)])
        self.assertEqual(len(self.store.calls), 1, "an unreceived line's rate may change")

    # PR 616 review: the refs an order carried stay findable, so an older version's retry never makes a second order
    def test_the_earlier_refs_are_kept_one_a_line(self):
        self.store.doc["tf_supersedes"] = "order:5:issued"
        self.ask()
        self.assertIn(("Purchase Order", "PUR-ORD-0001", "tf_supersedes", "order:5:issued\norder:7:issued", False), self.store.set)

    def test_another_order_under_the_new_tf_ref_is_refused(self):
        self.store.other_under_new = True
        with self.assertRaisesRegex(self.m.AmendRefusedError, "already carries"):
            self.ask()
        self.assertEqual((self.store.calls, self.store.set), ([], []))

    def test_an_added_line_put_in_another_warehouse_is_refused(self):
        self.store.new_warehouse = "Stores - X"
        with self.assertRaisesRegex(self.m.AmendRefusedError, "another warehouse"):
            self.ask(items=[dict(tf_line="L1", item_code="CEM", qty=10, rate=400), dict(tf_line="L2", item_code="STL", qty=5, rate=70),
                            dict(tf_line="L3", item_code="SND", qty=1, rate=50, warehouse="Site B - X")])

    def test_only_the_finance_user(self):
        self.f.session.user = "purchase.user@example.com"
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.assertEqual((self.store.calls, self.store.locked), ([], []))

    def test_an_order_moved_since_it_was_read_or_not_submitted_is_refused(self):
        with self.assertRaises(self.m.ChangedSinceComparedError):
            self.ask(modified="2026-12-19 11:00:00.000001")
        self.store.doc["docstatus"] = 2
        with self.assertRaisesRegex(_Throw, "not submitted"):
            self.ask()
        self.assertEqual(self.store.calls, [])

    def test_already_relabelled_is_returned_as_it_is(self):
        self.store.doc["tf_ref"] = "order:9:issued"
        self.assertEqual(self.ask(modified="any"), {"name": "PUR-ORD-0001", "tf_ref": "order:9:issued", "docstatus": 1, "existing": True})
        self.assertEqual((self.store.calls, self.store.comments), ([], []))

    def test_the_guards_hold(self):
        for k in (dict(tf_ref="order:8:issued"), dict(new_tf_ref=""), dict(tf_user=None), dict(items=[]),
                  dict(items=[dict(tf_line="L1"), dict(tf_line="L1")]), dict(name=["x"])):
            with self.assertRaises(_Throw, msg=str(k)):
                self.ask(**k)
        self.store.passwords.add("testifield@erp.internal")
        with self.assertRaisesRegex(self.f.PermissionError, "has a password"):
            self.ask()
        self.assertEqual(self.store.calls, [])

    def test_who_asked_cannot_write_markup_into_the_comment(self):
        self.ask(tf_user="<img src=x>")
        self.assertNotIn("<img", self.store.comments[0])


@unittest.skipIf(REAL, "runs without a site")
class OrderSuperseding(unittest.TestCase):
    """testifield#402 (PR 616 review): the order an older version's tf_ref became, and no hand submit beside it."""
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("api", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.store.rows, self.store.filters = [], []
        def get_list(dt, filters=None, fields=None, limit=None):
            self.store.filters.append(filters)
            return self.store.rows
        self.f.get_list = get_list
        self.m = importlib.import_module("testifield_bridge.api")

    def test_an_earlier_ref_finds_the_order_by_a_whole_line(self):
        self.store.rows = [dict(name="PUR-ORD-1", docstatus=1, modified="m", tf_ref="order:9:issued", tf_supersedes="order:7:issued\norder:8:issued"),
                           dict(name="PUR-ORD-2", docstatus=1, modified="m", tf_ref="order:x:issued", tf_supersedes="order:77:issued")]
        self.assertEqual(self.m.order_superseding("order:7:issued"), dict(name="PUR-ORD-1", docstatus=1, modified="m", tf_ref="order:9:issued"))
        self.assertEqual(self.store.filters[0], [["tf_supersedes", "like", "%order:7:issued%"]])
        self.assertIsNone(self.m.order_superseding("order:7"))

    def test_like_wildcards_are_escaped_and_only_the_finance_user_asks(self):
        self.m.order_superseding("order:%_:issued")
        self.assertEqual(self.store.filters[0][0][2], "%order:\\%\\_:issued%")
        self.f.session.user = "someone@example.com"
        with self.assertRaises(self.f.PermissionError):
            self.m.order_superseding("order:7:issued")

    def test_an_amendment_is_not_submitted_while_the_order_it_amends_stands(self):
        status = {"PUR-ORD-1": 1}
        self.f.db.get_value = lambda dt, name, field: status[name]
        doc = types.SimpleNamespace(name="PUR-ORD-1-1", amended_from="PUR-ORD-1", get=lambda k: "PUR-ORD-1" if k == "amended_from" else None)
        with self.assertRaisesRegex(_Throw, "still stands"):
            self.m.order_guard(doc)
        status["PUR-ORD-1"] = 2
        self.m.order_guard(doc)
        self.m.order_guard(types.SimpleNamespace(name="PUR-ORD-3", amended_from=None, get=lambda k: None))


if __name__ == "__main__":
    unittest.main()
