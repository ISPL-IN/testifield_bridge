"""The Employee sync's first part (testifield#278; finance-core-bridge.md, The Employee sync, 1),
without a site: one Employee per own-staff worker by tf_ref, and a change refused over a Desk edit.

    python3 -B -m unittest testifield_bridge.test_employee
"""
import importlib, sys, types, unittest


class _Throw(Exception):
    pass


# ERPNext v15.126.0's Employee: the mandatory fields, as its doctype JSON has them
REQD = [("first_name", None), ("company", None), ("status", "Active"), ("gender", None),
        ("date_of_birth", None), ("date_of_joining", None), ("naming_series", "HR-EMP-")]


def _stub():
    f = types.ModuleType("frappe")
    f.PermissionError = type("PermissionError", (_Throw,), {})
    f.ValidationError = type("ValidationError", (_Throw,), {})
    f.DuplicateEntryError = type("DuplicateEntryError", (_Throw,), {})
    f._ = lambda s: s
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    def throw(msg, exc=None):
        raise (exc or f.ValidationError)(msg)        # as frappe.throw: a ValidationError by default
    f.throw = throw
    f.session = types.SimpleNamespace(user="testifield-hr@erp.internal")
    store = types.SimpleNamespace(comments=[], rows={}, locks=[], commits=0, rollbacks=0, unreadable=set(), unwritable=set(), inserted=[], saved=[], set_values=[],
                                  reqd=list(REQD), tf_ref_unique=True, n=0)
    f.store = store

    store.locked_rows = []
    def get_value(dt, filters, fields, as_dict=False, for_update=False):
        assert dt == "Employee"
        if for_update and not isinstance(filters, dict):
            store.locked_rows.append(filters)
        if isinstance(filters, dict):
            name = next((n for n, r in store.rows.items() if r.get("tf_ref") == filters["tf_ref"]), None)
            if name is None:
                return None
        else:
            name = filters
        r = {**store.rows[name], "name": name}
        if isinstance(fields, str):
            return r.get(fields)
        return types.SimpleNamespace(**{k: r.get(k) for k in fields}) if as_dict else [r.get(k) for k in fields]

    def sql(q, *a):
        store.locks.append(q.split("(")[0].replace("select ", ""))
        return [[1]]
    def commit():
        store.commits += 1
    def rollback():
        store.rollbacks += 1
    def set_value(dt, name, values, update_modified=True):
        store.rows[name].update(values)
        store.set_values.append((name, dict(values)))
    store.extra_carriers = 0      # Employees beyond the stand-in's rows carrying a tf_ref (the index missing)
    def count(dt, filters):
        return sum(1 for r in store.rows.values() if r.get("tf_ref") == filters["tf_ref"]) + store.extra_carriers
    f.db = types.SimpleNamespace(get_value=get_value, sql=sql, commit=commit, rollback=rollback, set_value=set_value, count=count)
    store.logged = []
    f.log_error = lambda title=None, message=None: store.logged.append((title, message))
    f.db.exists = lambda dt, filters: dt == "Error Log" and any(t == filters["method"] and m == filters["error"] for t, m in store.logged)

    class Doc:
        def __init__(self, dt, name=None):
            self.doctype, self.name, self.flags = dt, name, types.SimpleNamespace()
            if name:
                for k, v in store.rows[name].items():
                    setattr(self, k, v)
        def update(self, d):
            for k, v in d.items():
                setattr(self, k, v)
        def _values(self):
            return {k: v for k, v in vars(self).items() if k not in ("doctype", "name", "flags")}
        def _get_missing_mandatory_fields(self):
            out = [(k, f"Value missing: {k}") for k, default in store.reqd if not default and not getattr(self, k, None)]
            if getattr(self, "status", "Active") == "Left" and not getattr(self, "relieving_date", None):
                out.append(("relieving_date", "Value missing: relieving_date"))
            return out
        def insert(self):
            if getattr(store, "clash", False):
                store.clash = False
                store.rows["HR-EMP-00001"] = {"tf_ref": self.tf_ref}
                raise f.DuplicateEntryError("Duplicate entry")
            missing = [k for k, default in store.reqd if not default and not getattr(self, k, None)]
            if missing and not getattr(self.flags, "ignore_mandatory", False):
                raise f.ValidationError(f"mandatory: {missing}")
            store.n += 1
            self.name = f"HR-EMP-{store.n:05d}"
            store.rows[self.name] = self._values()
            store.inserted.append((self.name, dict(vars(self.flags))))
            return self
        def add_comment(self, kind, text):
            store.comments.append((self.name, kind, text))
        def save(self):
            store.rows[self.name] = self._values()
            store.saved.append((self.name, dict(vars(self.flags))))
            return self
    f.new_doc = lambda dt: Doc(dt)
    f.get_doc = lambda dt, name: Doc(dt, name)
    f.parse_json = __import__("json").loads

    def get_meta(dt):
        fields = [types.SimpleNamespace(fieldname=k, reqd=1, default=d) for k, d in store.reqd]
        return types.SimpleNamespace(fields=fields,
                                     get_field=lambda fn: types.SimpleNamespace(unique=store.tf_ref_unique) if fn == "tf_ref" else None)
    f.get_meta = get_meta
    store.no_create = False
    f.has_permission = lambda dt, ptype, doc=None, user=None: (doc not in store.unreadable and not (ptype == "write" and doc in store.unwritable)
                                                               and not (ptype == "create" and store.no_create))
    utils = types.ModuleType("frappe.utils")
    utils.today = lambda: "2026-12-01"
    utils.now_datetime = lambda: __import__("datetime").datetime(2026, 12, 1, 10, 0)
    utils.add_to_date = lambda d, hours=0: d + __import__("datetime").timedelta(hours=hours)
    utils.getdate = lambda v: v if not isinstance(v, str) else __import__("datetime").date.fromisoformat(v)
    sys.modules.update({"frappe": f, "frappe.utils": utils})
    return f, store


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False

REF = "worker:41"
NEW = {"first_name": "Ramesh Kumar", "tf_trade": "Lineman", "tf_category": "skilled",
       "company": "INOV IT Solutions Pvt Ltd", "date_of_joining": "2026-12-01"}


@unittest.skipIf(REAL, "runs without a site")
class Employee(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("employee", "recruitment", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)      # bound to an earlier test's stand-in
        self.e = importlib.import_module("testifield_bridge.employee")

    def upsert(self, fields=None, expected=None, **kw):
        args = dict(tf_ref=REF, tf_user="person:7", fields=dict(NEW) if fields is None else fields, expected=expected)
        args.update(kw)
        return self.e.upsert_employee(**args)

    def test_it_makes_one_employee_for_a_tf_ref_and_a_repeat_makes_none(self):
        first = self.upsert()
        self.assertEqual(first, {"employee": "HR-EMP-00001", "created": True})
        row = self.store.rows["HR-EMP-00001"]
        self.assertEqual((row["tf_ref"], row["tf_user"], row["first_name"], row["tf_trade"]), (REF, "person:7", "Ramesh Kumar", "Lineman"))
        self.assertEqual(self.upsert(), {"employee": "HR-EMP-00001", "created": False}, "a true repeat says nothing more")
        again = self.upsert(fields={**NEW, "first_name": "Someone Else"})
        self.assertEqual(again, {"employee": "HR-EMP-00001", "created": False, "differs": ["first_name"]})
        self.assertEqual(len(self.store.rows), 1)
        self.assertEqual(self.store.rows["HR-EMP-00001"]["first_name"], "Ramesh Kumar", "a repeat writes nothing")
        self.assertEqual(self.store.locks.count("get_lock"), 3)
        self.assertEqual(self.store.locks.count("get_lock"), self.store.locks.count("release_lock"))

    def test_a_row_made_by_an_overlapping_call_is_the_one_returned(self):
        # the unique tf_ref: a clash on insert finds the other call's row, as a retry would
        self.store.clash = True
        out = self.upsert()
        self.assertEqual(out["employee"], "HR-EMP-00001")
        self.assertFalse(out["created"])
        self.assertEqual(self.store.rollbacks, 1)

    def test_only_gender_and_date_of_birth_are_left_to_hr_and_it_never_sends_them(self):
        # HR enters them in Desk on day one, against the originals (Ashish, PR 274)
        self.upsert()
        (name, flags), = self.store.inserted
        self.assertTrue(flags.get("ignore_mandatory"))
        row = self.store.rows[name]
        self.assertNotIn("gender", row)
        self.assertNotIn("date_of_birth", row)
        for leaked in ("gender", "date_of_birth"):
            with self.assertRaisesRegex(_Throw, "does not accept"):
                self.upsert(fields={**NEW, leaked: "x"}, tf_ref=f"worker:{leaked}")

    def test_a_site_that_makes_another_field_mandatory_is_refused_not_skipped(self):
        # ignore_mandatory would skip it too: the bridge checks every other mandatory field first
        self.store.reqd.append(("employment_type", None))
        with self.assertRaisesRegex(_Throw, "employment_type"):
            self.upsert()
        self.assertEqual(self.store.rows, {})

    def test_a_conditionally_mandatory_field_is_checked_as_frappe_checks_it(self):
        # ignore_mandatory skips mandatory_depends_on too: Frappe's own check is asked first (PR 289 review)
        with self.assertRaisesRegex(_Throw, "relieving_date"):
            self._make_left()          # a new Employee a site customisation makes Left

    def _make_left(self):
        real = self.f.new_doc
        def left(dt):
            d = real(dt)
            d.status = "Left"
            return d
        self.f.new_doc = left
        return self.upsert(tf_ref="worker:left")

    def test_the_values_are_checked_before_anything_is_written(self):
        # a blank or overlong name, markup or a control character, a date that is not one (PR 289 review)
        for bad in ({"first_name": "   "}, {"first_name": "a" * 141}, {"first_name": "Ram<b>"}, {"tf_trade": "Line\nman"},
                    {"tf_category": "x" * 141}, {"date_of_joining": "1 Dec 2026"}, {"date_of_joining": "2026-13-01"},
                    # a C1 control, a right-to-left override, a zero-width joiner: a name shown reordered or spoofed
                    {"first_name": "Ra\u0085m"}, {"first_name": "Ram\u202eesh"}, {"tf_trade": "Line\u200bman"},
                    # a line or paragraph separator: a second line in Desk and in a letter
                    {"first_name": "Ram\u2028esh"}, {"tf_category": "a\u2029b"}):
            with self.assertRaises(_Throw, msg=bad):
                self.upsert(fields={**NEW, **bad})
        self.assertEqual(self.store.rows, {})
        self.upsert(fields={**NEW, "first_name": "  Ramesh Kumar  ", "tf_category": "क\u094d\u200dष"})   # Devanagari, with its joiner
        self.assertEqual(self.store.rows["HR-EMP-00001"]["first_name"], "Ramesh Kumar", "kept trimmed")
        with self.assertRaises(_Throw):
            self.upsert(fields={"tf_trade": "Fore<man>"}, expected={"tf_trade": "Lineman"})

    def test_creation_needs_the_name_company_and_date_of_joining(self):
        for missing in ("first_name", "company", "date_of_joining"):
            fields = {k: v for k, v in NEW.items() if k != missing}
            with self.assertRaisesRegex(_Throw, missing):
                self.upsert(fields=fields)
        self.assertEqual(self.store.rows, {})

    def test_a_key_outside_the_list_or_a_value_that_is_not_text_is_refused(self):
        for bad in ({**NEW, "bank_ac_no": "1"}, {**NEW, "designation": "Lineman"}, {**NEW, "tf_trade": ["x"]},
                    {**NEW, "first_name": {"a": 1}}):
            with self.assertRaises(_Throw):
                self.upsert(fields=bad)
        for bad in (["x"], "not json", "[1]"):
            with self.assertRaises(Exception):
                self.upsert(fields=bad)
        self.assertEqual(self.store.rows, {})

    def test_a_company_testifield_hr_may_not_read_is_refused(self):
        self.store.unreadable.add("INOV IT Solutions Pvt Ltd")
        with self.assertRaises(self.f.PermissionError):
            self.upsert()

    def test_a_change_writes_only_what_testifield_is_master_of(self):
        self.upsert()
        out = self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})
        self.assertEqual(out, {"employee": "HR-EMP-00001", "created": False, "changed": ["tf_trade"]})
        self.assertEqual(self.store.rows["HR-EMP-00001"]["tf_trade"], "Foreman")
        for once_only in ("company", "date_of_joining"):
            with self.assertRaisesRegex(_Throw, "only when the Employee is made"):
                self.upsert(fields={once_only: NEW[once_only]}, expected={once_only: NEW[once_only]})

    def test_a_change_over_a_desk_edit_writes_nothing_and_names_only_the_fields(self):
        self.upsert()
        self.store.rows["HR-EMP-00001"]["first_name"] = "R. Kumar"       # changed in Desk
        with self.assertRaises(self.e.EmployeeConflict) as caught:
            self.upsert(fields={"first_name": "Ramesh K", "tf_trade": "Foreman"},
                        expected={"first_name": "Ramesh Kumar", "tf_trade": "Lineman"})
        self.assertIn("first_name", str(caught.exception))
        for v in ("Ramesh", "Kumar", "Foreman", "Lineman"):
            self.assertNotIn(v, str(caught.exception))
        self.assertEqual((self.store.rows["HR-EMP-00001"]["first_name"], self.store.rows["HR-EMP-00001"]["tf_trade"]),
                         ("R. Kumar", "Lineman"), "nothing written")

    def test_a_change_writes_the_fields_only_with_no_save_hooks_and_no_version_row(self):
        # a full save would re-grant a linked Desk user's role and keep the old name in a Version
        # row, out of Testifield's erasure (PR 289 review): set_value writes the fields, and the
        # Info comment, naming fields and actor only, is the change log
        self.upsert()
        self.store.rows["HR-EMP-00001"].update(middle_name="", last_name="Rao")
        self.upsert(fields={"first_name": "Suresh", "tf_trade": "Foreman"}, expected={"first_name": "Ramesh Kumar", "tf_trade": "Lineman"})
        self.assertEqual(self.store.saved, [], "no full save")
        (name, values), = self.store.set_values
        self.assertEqual(values, {"first_name": "Suresh", "tf_trade": "Foreman", "employee_name": "Suresh Rao"})
        self.assertNotIn("Ramesh", repr(self.store.comments))
        with self.assertRaisesRegex(_Throw, "first_name"):
            self.upsert(fields={"first_name": ""}, expected={"first_name": "Suresh"})
        self.assertEqual(self.store.rows["HR-EMP-00001"]["first_name"], "Suresh", "a blank name writes nothing")

    def test_a_retried_change_is_a_no_op(self):
        self.upsert()
        self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})
        writes = len(self.store.set_values)
        out = self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})
        self.assertEqual(out["changed"], [])
        self.assertEqual(len(self.store.set_values), writes)

    def test_a_change_needs_write_permission_not_only_read(self):
        # it writes past permissions, so testifield-hr must hold write on that Employee (PR 289 review)
        self.upsert()
        self.store.unwritable.add("HR-EMP-00001")
        with self.assertRaises(self.f.PermissionError):
            self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})
        self.assertEqual(self.store.rows["HR-EMP-00001"]["tf_trade"], "Lineman")

    def test_a_create_needs_create_permission_on_employee(self):
        # it inserts past permissions, as a change writes past them (PR 289 review)
        self.store.no_create = True
        with self.assertRaises(self.f.PermissionError):
            self.upsert()
        self.assertEqual(self.store.rows, {})

    def test_trade_and_category_are_trimmed_and_never_blank(self):
        self.upsert(fields={**NEW, "tf_trade": " Lineman "})
        self.assertEqual(self.store.rows["HR-EMP-00001"]["tf_trade"], "Lineman")
        out = self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman  "})
        self.assertEqual(out["changed"], ["tf_trade"])
        with self.assertRaises(_Throw):
            self.upsert(fields={"tf_category": "   "}, expected={"tf_category": "skilled"})

    def test_expected_is_trimmed_as_the_name_is(self):
        # a stray space in what Testifield last saw is no Desk edit (PR 289 review)
        self.upsert()
        out = self.upsert(fields={"first_name": "Suresh"}, expected={"first_name": " Ramesh Kumar "})
        self.assertEqual(out["changed"], ["first_name"])

    def test_the_two_directional_marks_pass_and_the_overrides_do_not(self):
        # Urdu and Arabic names may carry LRM or RLM; the overrides and isolates stay refused (PR 289 review)
        self.upsert(fields={**NEW, "first_name": "\u0645\u062d\u0645\u062f\u200f Khan"})
        with self.assertRaises(_Throw):
            self.upsert(fields={**NEW, "first_name": "Khan\u2066x"}, tf_ref="worker:iso")

    def test_a_change_needs_expected_for_every_field_it_sends_and_an_employee_to_change(self):
        self.upsert()
        with self.assertRaisesRegex(_Throw, "expected"):
            self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_category": "skilled"})
        with self.assertRaisesRegex(_Throw, "no Employee"):
            self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"}, tf_ref="worker:99")

    def test_a_repeat_never_returns_an_employee_testifield_hr_may_not_read(self):
        # the found id is checked as a change checks it (PR 289 review)
        self.upsert()
        self.store.unreadable.add("HR-EMP-00001")
        with self.assertRaises(self.f.PermissionError):
            self.upsert()

    def test_tf_user_stays_the_creator_and_a_change_names_its_actor_in_a_comment(self):
        self.upsert()
        self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"}, tf_user="person:9")
        self.assertEqual(self.store.rows["HR-EMP-00001"]["tf_user"], "person:7")
        self.assertEqual(self.store.comments, [("HR-EMP-00001", "Info", "changed by Testifield (tf_trade) by person:9")])
        self.assertTrue(self.store.locked_rows, "the Employee row is read for update")

    def test_tf_user_refuses_what_a_name_refuses(self):
        for bad in ("person:\u0085", "person\u202e7", "person\u20287"):
            with self.assertRaises(_Throw):
                self.upsert(tf_user=bad)

    def test_a_change_whose_comment_fails_is_rolled_back(self):
        # the comment naming the actor is the audit row: a change never lands without it (PR 289 review)
        self.upsert()
        commits = self.store.commits
        real = self.f.get_doc
        def failing_comment(dt, name):
            d = real(dt, name)
            def add_comment(*a):
                raise RuntimeError("db gone")
            d.add_comment = add_comment
            return d
        self.f.get_doc = failing_comment
        with self.assertRaises(RuntimeError):
            self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})
        self.assertEqual(self.store.rollbacks, 1)
        self.assertEqual(self.store.commits, commits)

    def test_a_create_that_fails_after_the_insert_is_rolled_back(self):
        real = self.f.new_doc
        def failing(dt):
            d = real(dt)
            ins = d.insert
            def insert():
                ins()
                raise RuntimeError("hook failed")
            d.insert = insert
            return d
        self.f.new_doc = failing
        with self.assertRaises(RuntimeError):
            self.upsert()
        self.assertEqual(self.store.rollbacks, 1)
        self.assertEqual(self.store.commits, 0)

    def test_a_change_to_an_employee_testifield_hr_may_not_read_is_refused(self):
        self.upsert()
        self.store.unreadable.add("HR-EMP-00001")
        with self.assertRaises(self.f.PermissionError):
            self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})

    def test_the_caller_the_refs_and_a_non_unique_tf_ref_are_checked(self):
        self.f.session.user = "Administrator"
        with self.assertRaises(self.f.PermissionError):
            self.upsert()
        self.f.session.user = "testifield-hr@erp.internal"
        for bad in ({"tf_ref": ""}, {"tf_ref": ["like", "%"]}, {"tf_user": None}, {"tf_user": "<b>x</b>"}, {"tf_user": "a" * 141}):
            with self.assertRaises(_Throw):
                self.upsert(**bad)
        self.store.tf_ref_unique = False
        with self.assertRaisesRegex(_Throw, "not unique"):
            self.upsert()
        self.assertEqual(self.store.rows, {})

    def test_no_error_text_holds_the_name(self):
        texts = []
        for kw in ({"fields": {**NEW, "bank_ac_no": "Ramesh"}}, {"fields": {k: v for k, v in NEW.items() if k != "company"}}):
            try:
                self.upsert(**kw)
            except _Throw as e:
                texts.append(str(e))
        self.assertEqual(len(texts), 2)
        self.assertFalse(any("Ramesh" in t for t in texts), texts)

    def test_employee_carries_the_trade_and_category_fields_read_only(self):
        hr = importlib.import_module("testifield_bridge.hr")
        fields = {f["fieldname"]: f for f in hr.extra_fields("Employee")}
        self.assertEqual(sorted(fields), ["esi_no", "tf_category", "tf_trade", "uan"], "and #281's two number fields")
        self.assertTrue(all(f["fieldtype"] == "Data" and f["read_only"] == 1 for f in fields.values()))


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(REAL, "runs without a site")
class Hardening(unittest.TestCase):
    """testifield#291: the notes from PR 289's reviews."""
    setUp = Employee.setUp
    upsert = Employee.upsert

    def test_a_repeat_create_names_the_fields_that_differ_never_their_values(self):
        self.upsert()
        out = self.upsert(fields={**NEW, "company": "Other Co Pvt Ltd", "date_of_joining": "2026-12-15"})
        self.assertEqual(out, {"employee": "HR-EMP-00001", "created": False, "differs": ["company", "date_of_joining"]})
        self.assertNotIn("Other Co", repr(out))
        self.assertEqual(self.store.rows["HR-EMP-00001"]["company"], NEW["company"], "nothing written")

    def test_a_refused_key_list_is_a_count_not_the_names(self):
        with self.assertRaises(_Throw) as e:
            self.upsert(fields={**NEW, "bank_ac_no": "1", "pan_number": "x"})
        self.assertIn("2 of the fields", str(e.exception))
        self.assertNotIn("bank_ac_no", str(e.exception))
        self.assertNotIn("pan_number", str(e.exception))

    def test_surrogates_private_use_and_unassigned_code_points_are_refused(self):
        for n, bad in enumerate(("Ram\ud800", "Ram\ue000", "Ram\U000f0000", "Ram\u0378")):
            with self.assertRaises(_Throw, msg=repr(bad)):
                self.upsert(fields={**NEW, "first_name": bad}, tf_ref=f"worker:c{n}")
        self.assertEqual(self.store.rows, {})

    def test_a_name_that_draws_nothing_is_blank(self):
        for n, bad in enumerate(("\u3164", "\u3164\u3164", "\u115f\u1160", "\uffa0", "\u2800", "\u200d\u200c", "\u3164 \u200e")):
            with self.assertRaises(_Throw, msg=repr(bad)) as e:
                self.upsert(fields={**NEW, "first_name": bad}, tf_ref=f"worker:b{n}")
            self.assertIn("blank", str(e.exception))
        self.upsert(fields={**NEW, "first_name": "\u0930\u093e\u092e"}, tf_ref="worker:dev")   # a Devanagari name passes
        self.assertEqual(len(self.store.rows), 1)

    def test_every_hr_method_is_post_only(self):
        # a name never rides in a URL a web server logs; the adapter posts already (review 7283829755)
        import pathlib, re
        here = pathlib.Path(__file__).parent
        for mod in ("employee.py", "hr.py", "recruitment.py", "api.py"):
            src = (here / mod).read_text()
            marks = re.findall(r"@frappe\.whitelist\(([^)]*)\)", src)
            self.assertTrue(marks, mod)
            for m in marks:
                self.assertEqual(m.replace(" ", ""), 'methods=["POST"]', f"{mod}: @frappe.whitelist({m})")


@unittest.skipIf(REAL, "runs without a site")
class Ready(unittest.TestCase):
    """testifield#362: employee_ready answers whether gender and date_of_birth are set, never a value."""
    setUp = Employee.setUp
    upsert = Employee.upsert

    def test_it_answers_set_or_not_set_for_each_field_and_never_a_value(self):
        self.upsert()
        row = self.store.rows["HR-EMP-00001"]
        self.assertEqual(self.e.employee_ready(REF), {"employee": "HR-EMP-00001", "gender": False, "date_of_birth": False})
        row.update({"gender": "Female", "date_of_birth": "1990-04-01"})
        out = self.e.employee_ready(REF)
        self.assertEqual(out, {"employee": "HR-EMP-00001", "gender": True, "date_of_birth": True})
        self.assertNotIn("Female", repr(out))
        self.assertNotIn("1990", repr(out))
        row.update({"gender": "   ", "date_of_birth": None})
        self.assertEqual(self.e.employee_ready(REF), {"employee": "HR-EMP-00001", "gender": False, "date_of_birth": False})
        self.assertEqual(len(self.store.set_values) + len(self.store.saved), 0, "it writes nothing")

    def test_an_unknown_tf_ref_or_an_employee_testifield_hr_may_not_read_is_refused_with_ids_only(self):
        with self.assertRaises(_Throw) as e:
            self.e.employee_ready("worker:none")
        self.assertIn("worker:none", str(e.exception))
        self.upsert()
        self.store.rows["HR-EMP-00001"].update({"gender": "Male", "date_of_birth": "1985-01-01"})
        self.store.unreadable.add("HR-EMP-00001")
        with self.assertRaises(_Throw) as e:
            self.e.employee_ready(REF)
        self.assertNotIn("Male", str(e.exception))
        self.assertNotIn("Ramesh", str(e.exception))

    def test_a_non_unique_tf_ref_or_a_row_gone_between_reads_is_refused_never_read_as_not_set(self):
        self.upsert()
        self.store.tf_ref_unique = False
        with self.assertRaises(_Throw):
            self.e.employee_ready(REF)
        self.store.tf_ref_unique = True
        real = self.f.db.get_value
        def vanishing(dt, filters, fields, as_dict=False, for_update=False):
            return None if isinstance(fields, list) else real(dt, filters, fields, as_dict, for_update)
        self.f.db.get_value = vanishing
        with self.assertRaises(_Throw) as e:
            self.e.employee_ready(REF)
        self.assertIn("ask again", str(e.exception))

    def test_only_testifield_hr_may_ask_and_the_ref_must_be_text(self):
        self.f.session.user = "someone@erp.internal"
        with self.assertRaises(_Throw):
            self.e.employee_ready(REF)
        self.f.session.user = "testifield-hr@erp.internal"
        for bad in ("", ["x"], {"tf_ref": REF}):
            with self.assertRaises(_Throw):
                self.e.employee_ready(bad)


@unittest.skipIf(REAL, "runs without a site")
class NextRelease(unittest.TestCase):
    """testifield#369: the notes of PR 357's and PR 368's reviews."""
    setUp = Employee.setUp
    upsert = Employee.upsert

    def test_two_employees_carrying_one_tf_ref_refuse_though_the_flag_says_unique(self):
        self.upsert()
        self.store.rows["HR-EMP-00001"].update({"gender": "Male", "date_of_birth": "1980-01-01"})
        self.store.extra_carriers = 1
        for call in (lambda: self.e.employee_ready(REF), lambda: self.upsert(),
                     lambda: self.upsert(fields={"tf_trade": "Foreman"}, expected={"tf_trade": "Lineman"})):
            with self.assertRaises(_Throw) as e:
                call()
            self.assertIn("not unique", str(e.exception))
        self.assertEqual(self.store.rows["HR-EMP-00001"]["tf_trade"], "Lineman", "nothing written")

    def test_a_repeat_create_checks_read_access_itself(self):
        self.upsert()
        self.store.unreadable.add("HR-EMP-00001")
        with self.assertRaises(_Throw):
            self.e._repeat("HR-EMP-00001", dict(NEW))


@unittest.skipIf(REAL, "runs without a site")
class Followups(unittest.TestCase):
    """testifield#375: the notes of PR 374's security review."""
    setUp = Employee.setUp
    upsert = Employee.upsert

    def test_employee_ready_takes_the_same_lock_and_always_releases_it(self):
        self.upsert()
        before = list(self.store.locks)
        self.e.employee_ready(REF)
        self.assertEqual(self.store.locks[len(before):], ["get_lock", "release_lock"])
        before = list(self.store.locks)
        with self.assertRaises(_Throw):
            self.e.employee_ready("worker:none")
        self.assertEqual(self.store.locks[len(before):], ["get_lock", "release_lock"], "released on a refusal too")

    def test_the_not_unique_refusal_logs_the_count_and_the_id_never_a_name(self):
        self.upsert()
        self.store.extra_carriers = 1
        commits = self.store.commits
        with self.assertRaises(_Throw):
            self.e.employee_ready(REF)
        self.assertEqual(self.store.commits, commits + 1, "the log row is committed before the refusal rolls back")
        self.assertEqual(len(self.store.logged), 1)
        title, message = self.store.logged[0]
        self.assertIn("2 rows carry tf_ref worker:41", message)
        self.assertNotIn("Ramesh", repr(self.store.logged))


    def test_a_repeated_refusal_logs_once_and_a_tf_ref_is_bounded_text(self):
        self.upsert()
        self.store.extra_carriers = 1
        for _ in range(3):
            with self.assertRaises(_Throw):
                self.e.employee_ready(REF)
        self.assertEqual(len(self.store.logged), 1, "one row for one message, not one per call")
        self.store.extra_carriers = 0
        for bad in ("w" * 141, "worker:41\nforged line", "worker 41", "worker:<b>"):
            with self.assertRaises(_Throw):
                self.e.employee_ready(bad)
            with self.assertRaises(_Throw):
                self.upsert(tf_ref=bad)


GOOD = {"bank_name": "State Bank of India", "bank_ac_no": "123456789012", "ifsc_code": "sbin0001234",
        "pan_number": "abcde1234f", "uan": "100200300400", "esi_no": "3112345678"}


@unittest.skipIf(REAL, "runs without a site")
class Numbers(unittest.TestCase):
    """testifield#281: the bank, PAN, UAN and ESI numbers, written on the Employee only, never echoed."""
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("employee", "recruitment", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.e = importlib.import_module("testifield_bridge.employee")
        self.store.rows["HR-EMP-00007"] = {"tf_ref": REF}
        self.store.levels = [0, 1]
        meta = self.f.get_meta("Employee")
        self.f.get_meta = lambda dt: types.SimpleNamespace(fields=meta.fields, get_field=meta.get_field, has_field=lambda f: True,
                                                           get_permlevel_access=lambda ptype, user=None: self.store.levels)

    def ask(self, numbers=None, **k):
        a = dict(employee="HR-EMP-00007", tf_ref=REF, tf_user="person:52", numbers=dict(GOOD) if numbers is None else numbers)
        a.update(k)
        return self.e.set_employee_numbers(**a)

    def refused(self, numbers=None, **k):
        with self.assertRaises(_Throw) as c:
            self.ask(numbers, **k)
        return str(c.exception)

    def test_the_six_are_written_once_and_only_their_keys_come_back(self):
        self.assertEqual(self.ask(), {"set": ["bank_name", "bank_ac_no", "ifsc_code", "pan_number", "uan", "esi_no"]})
        (name, written), = self.store.set_values
        self.assertEqual(written, {**GOOD, "ifsc_code": "SBIN0001234", "pan_number": "ABCDE1234F"})
        (_n, kind, text), = self.store.comments
        self.assertEqual(kind, "Info")
        self.assertEqual(text, "set by Testifield (bank name, account ending 9012, IFSC ending 1234, PAN ending 234F, "
                               "UAN ending 0400, ESI number ending 5678) by person:52")
        self.assertEqual(self.store.commits, 1)
        self.assertEqual(self.store.locks[-1], "release_lock")

    def test_no_comment_or_answer_holds_a_whole_number(self):
        out = repr(self.ask())
        for v in ("123456789012", "SBIN0001234", "ABCDE1234F", "100200300400", "3112345678"):
            self.assertNotIn(v, out)
            self.assertNotIn(v, self.store.comments[0][2])

    def test_a_number_out_of_its_form_is_refused_by_kind_writing_nothing(self):
        for key, bad, kind in (("pan_number", "ABCD12345F", "the PAN"), ("ifsc_code", "SBIN1001234", "the IFSC"),
                               ("uan", "10020030040", "the UAN"), ("esi_no", "31123456781234567", "the ESI number"),
                               ("esi_no", "311234567", "the ESI number"), ("bank_ac_no", "12345678", "the account number"),
                               ("bank_ac_no", "1234 5678 9012", "the account number"), ("uan", "１００２００３００４００", "the UAN"),
                               ("bank_name", "  ", "the bank name"), ("bank_name", "Bank<script>", "the bank name")):
            msg = self.refused({key: bad})
            self.assertIn(kind, msg, key)
            if bad.strip():
                self.assertNotIn(bad.strip(), msg, f"{key}: the value never in the refusal")
        self.assertEqual((self.store.set_values, self.store.comments), ([], []))

    def test_only_the_six_keys_and_text_values(self):
        msg = self.refused({"pan_number": "ABCDE1234F", "salary": "90000"})
        self.assertNotIn("salary", msg)
        self.assertNotIn("90000", msg)
        for bad in ({}, [], "not json", {"uan": 100200300400}):
            self.refused(bad)
        self.assertEqual(self.store.set_values, [])

    def test_a_wrong_tf_ref_writes_nothing(self):
        self.assertIn("does not carry", self.refused(tf_ref="worker:42"))
        self.assertEqual(self.store.set_values, [])
        self.assertEqual(self.store.locks[-1], "release_lock")

    def test_only_testifield_hr_with_the_numbers_level(self):
        self.store.levels = [0]
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.store.levels = [0, 1]
        self.store.unwritable.add("HR-EMP-00007")
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.f.session.user = "hr.user@example.com"
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.assertEqual(self.store.set_values, [])

    def test_a_lock_timeout_or_a_missing_argument_is_refused_by_class_never_a_500(self):
        real = self.f.db.get_value
        def slow(dt, filters, fields, as_dict=False, for_update=False):
            if for_update:
                raise TimeoutError(f"Lock wait timeout exceeded while writing {GOOD['pan_number']}")
            return real(dt, filters, fields, as_dict, for_update)
        self.f.db.get_value = slow
        msg = self.refused()
        self.assertIn("TimeoutError", msg)
        self.assertNotIn("ABCDE1234F", msg)
        with self.assertRaises(self.f.ValidationError) as c:
            self.ask()
        self.assertIsNone(c.exception.__context__, "raised outside the handler: no chained exception carries a number")
        self.assertEqual(self.store.locks[-1], "release_lock")
        self.f.db.get_value = real
        self.assertIn("tf_user", self.refused(tf_user=None))

    def test_a_desk_edits_version_row_keeps_no_number(self):
        import json
        v = types.SimpleNamespace(ref_doctype="Employee", data=json.dumps({"changed": [["pan_number", "OLDPN1234X", "ABCDE1234F"],
                                  ["designation", "Lineman", "Foreman"], ["uan", "1", "2"]]}))
        v.get = lambda k: getattr(v, k, None)
        self.e.version_without_numbers(v)
        self.assertEqual(json.loads(v.data)["changed"], [["designation", "Lineman", "Foreman"]])
        other = types.SimpleNamespace(ref_doctype="Customer", data='{"changed": [["pan_number", "a", "b"]]}')
        other.get = lambda k: getattr(other, k, None)
        self.e.version_without_numbers(other)
        self.assertIn("pan_number", other.data, "only an Employee's Version row is touched")

    # PR 34 review: Frappe blanks the slip's level-1 bank copies on a save by anyone without that level; they come back
    def test_a_slips_bank_copies_are_filled_again_from_the_employee(self):
        self.store.rows["HR-EMP-00007"].update(bank_name="State Bank of India", bank_ac_no="123456789012")
        written = []
        self.f.db.set_value = lambda dt, name, values, update_modified=True: written.append((dt, name, values, update_modified))
        slip = types.SimpleNamespace(name="Sal Slip/HR-EMP-00007/00001", employee="HR-EMP-00007", bank_name=None, bank_account_no=None)
        slip.get = lambda k: getattr(slip, k, None)
        slip.set = lambda k, v: setattr(slip, k, v)
        self.e.slip_bank_from_employee(slip)
        self.assertEqual(written, [("Salary Slip", slip.name, {"bank_name": "State Bank of India", "bank_account_no": "123456789012"}, False)])
        self.assertEqual(slip.bank_account_no, "123456789012")
        self.e.slip_bank_from_employee(slip)
        self.assertEqual(len(written), 1, "already right: nothing written")

    def test_a_slips_version_row_keeps_no_bank_copy(self):
        import json
        v = types.SimpleNamespace(ref_doctype="Salary Slip", data=json.dumps({"changed": [["bank_account_no", "1", "2"], ["net_pay", 1, 2]]}))
        v.get = lambda k: getattr(v, k, None)
        self.e.version_without_numbers(v)
        self.assertEqual(json.loads(v.data)["changed"], [["net_pay", 1, 2]])
        d = types.SimpleNamespace(ref_doctype="Employee", data={"changed": []})
        d.get = lambda k: getattr(d, k, None)
        self.e.version_without_numbers(d)      # data that is not a string never breaks the save

    def test_a_database_error_goes_back_as_its_class_only(self):
        def boom(dt, name, values, update_modified=True):
            raise ValueError(f"Data too long for column 'pan_number' value {values['pan_number']}")
        self.f.db.set_value = boom
        msg = self.refused()
        self.assertIn("ValueError", msg)
        self.assertNotIn("ABCDE1234F", msg)
        self.assertEqual((self.store.rollbacks, self.store.commits), (1, 0))
