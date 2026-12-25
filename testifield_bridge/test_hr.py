"""The HR side's logic (hr.py, #149), without a site: a small stand-in for the
frappe module records what hr.py asks of it. Only installed when the real
frappe cannot be imported, so bench run-tests on a site is unaffected.

    python3 -B -m unittest testifield_bridge.test_hr
"""
import sys
import types
import unittest


class _Throw(Exception):
    pass


class _Doc(dict):
    """A document: attribute access, flags, insert / save / submit recorded."""
    def __init__(self, doctype, store, **kw):
        super().__init__(kw)
        self.doctype = doctype
        self.flags = types.SimpleNamespace(ignore_permissions=False, name_set=False)
        self._store = store
        self.setdefault("docstatus", 0)
        self.setdefault("roles", [])

    def __getattr__(self, k):
        if k.startswith("_") or k in ("doctype", "flags"):
            raise AttributeError(k)
        return self.get(k)

    def __setattr__(self, k, v):
        if k in ("doctype", "flags", "_store"):
            object.__setattr__(self, k, v)
        else:
            self[k] = v

    def set(self, k, v):
        self[k] = v

    def append(self, k, v):
        self.setdefault(k, []).append(types.SimpleNamespace(**v))

    def update(self, d):
        for k, v in d.items():
            self[k] = v

    def insert(self):
        self._store.events.append(("insert", self.doctype, self.flags.ignore_permissions))
        self.setdefault("name", f"{self.doctype}-{len(self._store.docs) + 1}")
        self._store.docs[(self.doctype, self["name"])] = self
        return self

    def save(self):
        self._store.events.append(("save", self.doctype, self.flags.ignore_permissions))
        self.setdefault("name", self.get("email"))    # a User is named by its email
        self._store.docs[(self.doctype, self.get("name") or self.get("email"))] = self

    def run_method(self, m):
        self._store.events.append(("run_method", m))
        if self.doctype == "User" and m == "validate":
            # Frappe's User.validate reads the email from the name (validate_email_type(self.name)),
            # and a new User has no name until it is given one: the 29 Nov box run (#208)
            self.get("name").strip()

    def calculate_work_experience_and_amount(self):
        # hrms recomputes from salary slips and the rule; a test sets "recomputed" to differ
        return {"current_work_experience": 1, "amount": self.get("recomputed", self.get("amount"))}

    def submit(self):
        self._store.events.append(("submit", self.doctype, self.flags.ignore_permissions))
        self["docstatus"] = 1


def _stub_frappe():
    store = types.SimpleNamespace(docs={}, events=[], perms=[], roles={"HR User", "HR Manager", "Expense Approver",
                                                                       "Leave Approver", "Interviewer", "System Manager"},
                                  doctypes={"Job Requisition", "Employee Separation", "Exit Interview", "Gratuity", "Employee"},
                                  readable_employees={"EMP-1", "EMP-2"}, unreadable={"Other Company Ltd", "PROJ-OTHER"}, rolled_back=[])
    f = types.ModuleType("frappe")
    f.PermissionError = type("PermissionError", (_Throw,), {})
    f.DuplicateEntryError = type("DuplicateEntryError", (Exception,), {})
    f.ValidationError = type("ValidationError", (_Throw,), {})
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    f._ = lambda s: s

    def throw(msg, exc=None):
        raise (exc or _Throw)(msg)
    f.throw = throw
    f.session = types.SimpleNamespace(user="Guest")
    f.parse_json = __import__("json").loads
    f.generate_hash = lambda length=10: "h" * length
    f.get_installed_apps = lambda: ["frappe", "erpnext", "hrms", "testifield_bridge"]
    f.new_doc = lambda dt: _Doc(dt, store)
    store.not_unique = set()
    f.get_meta = lambda dt: types.SimpleNamespace(get_field=lambda fn: types.SimpleNamespace(unique=0 if dt in store.not_unique else 1))

    def get_doc(dt, name, for_update=False):
        if for_update:
            store.events.append(("for_update", dt, name))
        d = store.docs.get((dt, name))
        if d is None:
            raise _Throw(f"{dt} {name} not found")
        return d
    f.get_doc = get_doc

    def exists(dt, name):
        if dt == "Role":
            return name in store.roles
        if dt == "DocType":
            return name in store.doctypes
        return (dt, name) in store.docs
    def get_value(dt, filters, fields, as_dict=False):
        for (t, _n), d in store.docs.items():
            if t == dt and all(d.get(k) == v for k, v in filters.items()):
                return types.SimpleNamespace(name=d["name"], docstatus=d["docstatus"])
        return None
    f.db = types.SimpleNamespace(exists=exists, get_value=get_value, commit=lambda: store.events.append(("commit",)),
                                 rollback=lambda: store.rolled_back.append(True),
                                 sql=lambda q, *a: store.events.append(("sql", q.split("(")[0])) or [[1]])
    store.versions = {}      # name -> data, an Employee's Version rows
    f.get_all = lambda table, filters, fields, or_filters=None: (
        [{"name": n} for n in store.versions if filters.get("ref_doctype") == "Employee"] if table == "Version" else
        [types.SimpleNamespace(role=r) for (t, p, r, sub) in store.perms
         if t == table and p == filters["parent"] and sub == filters.get("submit", sub)])
    f.has_permission = lambda dt, ptype, doc=None, user=None: doc in store.readable_employees if dt == "Employee" else doc not in store.unreadable
    pw = types.ModuleType("frappe.utils.password")
    pw.get_decrypted_password = lambda *a, **k: "SECRET"
    sys.modules.update({"frappe": f, "frappe.utils": types.ModuleType("frappe.utils"), "frappe.utils.password": pw})
    return f, store


try:
    import frappe  # noqa: F401  (on a real site: leave it alone)
    REAL = True
except ImportError:
    REAL = False


@unittest.skipIf(REAL, "runs without a site; on a site the bridge is exercised by the smoke")
class HrBridge(unittest.TestCase):
    def setUp(self):
        self.frappe, self.store = _stub_frappe()
        import importlib
        import testifield_bridge
        sys.modules.pop("testifield_bridge.hr", None)
        if hasattr(testifield_bridge, "hr"):
            delattr(testifield_bridge, "hr")
        self.hr = importlib.import_module("testifield_bridge.hr")    # bound to this test's stand-in

    def as_hr(self):
        self.frappe.session.user = self.hr.HR_USER

    def test_only_the_hr_user_may_call_the_methods(self):
        self.frappe.session.user = "testifield@erp.internal"     # the finance user
        with self.assertRaises(self.frappe.PermissionError):
            self.hr.create_job_requisition({"tf_ref": "r1", "tf_user": "u"})
        self.assertEqual(self.store.events, [])

    def test_tf_ref_and_tf_user_are_required(self):
        self.as_hr()
        with self.assertRaises(_Throw):
            self.hr.create_employee_separation({"tf_user": "u"})
        with self.assertRaises(_Throw):
            self.hr.create_exit_interview({"tf_ref": "x1"})

    def test_create_finds_before_it_creates_and_inserts_with_ignore_permissions(self):
        self.as_hr()
        with self.assertRaisesRegex(_Throw, "does not accept"):
            self.hr.create_job_requisition('{"tf_ref": "jr:1", "tf_user": "asha", "designation": "Surveyor", "docstatus": 1}')
        first = self.hr.create_job_requisition('{"tf_ref": "jr:1", "tf_user": "asha", "designation": "Surveyor"}')
        again = self.hr.create_job_requisition({"tf_ref": "jr:1", "tf_user": "asha", "designation": "Surveyor"})
        self.assertFalse(first["existing"])
        self.assertTrue(again["existing"])
        self.assertEqual(first["name"], again["name"])
        self.assertEqual(first["docstatus"], 0, "made as a draft")
        self.assertEqual([e for e in self.store.events if e[0] == "insert"], [("insert", "Job Requisition", True)])

    def _draft_gratuity(self):
        g = self.frappe.new_doc("Gratuity")
        g.update({"name": "GR-1", "tf_ref": "gr:1", "employee": "EMP-1", "amount": 48076.92, "modified": "2026-11-27 10:00:00"})
        g.insert()
        return g

    def test_submit_gratuity_checks_the_tf_ref_and_submits_once(self):
        self.as_hr()
        self._draft_gratuity()
        approved = ("EMP-1", 48076.92, "2026-11-27 10:00:00")
        with self.assertRaises(_Throw):
            self.hr.submit_gratuity("GR-1", "gr:other", "asha", *approved)
        out = self.hr.submit_gratuity("GR-1", "gr:1", "asha", *approved)
        self.assertEqual(out["docstatus"], 1)
        self.assertEqual(self.store.docs[("Gratuity", "GR-1")]["tf_user"], "asha")
        again = self.hr.submit_gratuity("GR-1", "gr:1", "asha", *approved)
        self.assertTrue(again["existing"])
        self.assertEqual([e for e in self.store.events if e[0] == "submit"], [("submit", "Gratuity", True)])

    def test_submit_gratuity_refuses_a_draft_edited_after_it_was_approved(self):
        self.as_hr()
        g = self._draft_gratuity()
        g["amount"] = 96153.84           # someone in Desk changed the rule or the amount
        with self.assertRaisesRegex(_Throw, "amount changed"):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")
        g["amount"] = 48076.92; g["modified"] = "2026-11-27 10:05:00"
        with self.assertRaisesRegex(_Throw, "modified changed"):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")
        self.assertFalse([e for e in self.store.events if e[0] == "submit"])

    def test_submit_gratuity_refuses_when_frappe_hr_would_post_another_amount(self):
        self.as_hr()
        g = self._draft_gratuity()
        g["recomputed"] = 52000.00       # a salary slip or the relieving date changed after approval
        with self.assertRaisesRegex(_Throw, "amount changed"):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")
        with self.assertRaisesRegex(_Throw, "name is required"):
            self.hr.submit_gratuity({"tf_ref": "gr:1"}, "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")
        self.assertFalse([e for e in self.store.events if e[0] == "submit"])

    def test_submit_gratuity_refuses_when_submit_itself_recomputes_another_amount(self):
        self.as_hr()
        g = self._draft_gratuity()
        def submit_recomputes():          # a salary slip changed between the check and the submit
            g["docstatus"] = 1; g["amount"] = 50000.00
        object.__setattr__(g, "submit", submit_recomputes)
        with self.assertRaisesRegex(_Throw, "would post 50000.0, not the 48076.92 approved"):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")

    def test_the_new_row_is_committed_before_the_lock_is_released(self):
        self.as_hr()
        self.hr.create_exit_interview({"tf_ref": "x:2", "tf_user": "u", "employee": "EMP-1"})
        order = [e[0] if e[0] != "sql" else e[1] for e in self.store.events if e[0] in ("insert", "commit", "sql")]
        self.assertEqual(order, ["select get_lock", "insert", "commit", "select release_lock"])

    def test_a_duplicate_tf_ref_at_insert_returns_the_row_that_holds_it(self):
        self.as_hr()
        held = self.frappe.new_doc("Exit Interview"); held.update({"name": "EXIT-7", "tf_ref": "x:7"})
        real_get_value = self.frappe.db.get_value
        calls = []
        def unseen_once(*a, **k):        # the first find misses it (read before the row was visible)
            calls.append(1)
            return None if len(calls) == 1 else real_get_value(*a, **k)
        self.frappe.db.get_value = unseen_once
        def insert_clashes():
            self.store.docs[("Exit Interview", "EXIT-7")] = held
            raise self.frappe.DuplicateEntryError("Duplicate entry 'x:7' for key 'tf_ref'")
        orig_new = self.frappe.new_doc
        def new_doc(dt):
            d = orig_new(dt); object.__setattr__(d, "insert", insert_clashes); return d
        self.frappe.new_doc = new_doc
        out = self.hr.create_exit_interview({"tf_ref": "x:7", "tf_user": "u", "employee": "EMP-1"})
        self.assertEqual(out, {"name": "EXIT-7", "docstatus": 0, "existing": True})
        self.assertEqual(self.store.rolled_back, [True])

    def test_create_refuses_a_company_or_project_testifield_hr_may_not_read(self):
        self.as_hr()
        with self.assertRaisesRegex(self.frappe.PermissionError, "Company Other Company Ltd"):
            self.hr.create_job_requisition({"tf_ref": "jr:5", "tf_user": "u", "designation": "Surveyor", "company": "Other Company Ltd"})
        with self.assertRaisesRegex(self.frappe.PermissionError, "Project PROJ-OTHER"):
            self.hr.create_employee_separation({"tf_ref": "s:5", "tf_user": "u", "employee": "EMP-1", "project": "PROJ-OTHER"})
        with self.assertRaises(self.frappe.PermissionError):
            self.hr.create_exit_interview({"tf_ref": "x:5", "tf_user": "u", "employee": "EMP-1",
                                           "reference_document_type": "Employee", "reference_document_name": "EMP-OTHER-COMPANY"})
        self.assertFalse([e for e in self.store.events if e[0] == "insert"])
        out = self.hr.create_job_requisition({"tf_ref": "jr:6", "tf_user": "u", "designation": "Surveyor", "company": "INOV IT Solutions Pvt Ltd"})
        self.assertFalse(out["existing"])

    def test_submit_gratuity_refuses_a_gratuity_testifield_hr_may_not_read(self):
        self.as_hr()
        self._draft_gratuity()
        self.store.unreadable.add("GR-1")
        with self.assertRaisesRegex(self.frappe.PermissionError, "Gratuity GR-1"):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")
        self.assertFalse([e for e in self.store.events if e[0] == "submit"])

    def test_an_exit_interview_reference_type_needs_its_name(self):
        self.as_hr()
        with self.assertRaisesRegex(_Throw, "only with reference_document_name"):
            self.hr.create_exit_interview({"tf_ref": "x:8", "tf_user": "u", "employee": "EMP-1", "reference_document_type": "User"})

    def test_submit_gratuity_reads_the_draft_for_update(self):
        self.as_hr()
        self._draft_gratuity()
        self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-1", 48076.92, "2026-11-27 10:00:00")
        self.assertIn(("for_update", "Gratuity", "GR-1"), self.store.events)

    def test_create_refuses_a_doctype_whose_tf_ref_a_migrate_left_not_unique(self):
        self.as_hr()
        self.store.not_unique.add("Exit Interview")
        with self.assertRaisesRegex(_Throw, "not unique on this site"):
            self.hr.create_exit_interview({"tf_ref": "x:9", "tf_user": "u", "employee": "EMP-1"})
        self.assertFalse([e for e in self.store.events if e[0] == "insert"])

    def test_create_checks_value_types_and_every_employee_it_names(self):
        self.as_hr()
        with self.assertRaisesRegex(_Throw, "single value"):
            self.hr.create_exit_interview({"tf_ref": "x:3", "tf_user": "u", "employee": {"name": "EMP-1"}})
        with self.assertRaises(self.frappe.PermissionError):
            self.hr.create_job_requisition({"tf_ref": "jr:9", "tf_user": "u", "designation": "Surveyor",
                                            "requested_by": "EMP-OTHER-COMPANY"})
        with self.assertRaisesRegex(_Throw, "does not accept"):
            self.hr.create_employee_separation({"tf_ref": "s:2", "tf_user": "u", "employee": "EMP-1",
                                                "notify_users_by_email": 1})
        self.assertFalse([e for e in self.store.events if e[0] == "insert"])

    def test_hr_webhooks_fire_only_for_records_testifield_made(self):
        import importlib
        import testifield_bridge
        for m in ("setup", "api"):
            sys.modules.pop(f"testifield_bridge.{m}", None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        setup = importlib.import_module("testifield_bridge.setup")
        _Doc.get_password = lambda self, *a, **k: None
        self.frappe.get_meta = lambda dt: types.SimpleNamespace(is_submittable=dt in ("Purchase Receipt", "Journal Entry", "Gratuity"))
        self.addCleanup(lambda: delattr(_Doc, "get_password"))
        setup.ensure_webhooks(url="https://tf.example/api/finance/webhook", secret="s")
        hooks = {d["webhook_doctype"]: d for (t, _n), d in self.store.docs.items() if t == "Webhook"}
        self.assertEqual(hooks["Employee Separation"]["condition"], "doc.tf_ref")
        self.assertEqual(hooks["Gratuity"]["condition"], "doc.tf_ref")
        # a journal reaches Testifield whoever made it (project-finance.md 11); a receipt only if Testifield made it (#564)
        self.assertEqual(hooks["Journal Entry"]["condition"], "")
        self.assertEqual(hooks["Purchase Receipt"]["condition"], "doc.tf_ref")

    def test_the_employee_and_salary_structure_assignment_webhooks_carry_their_own_fields(self):
        # #279: the Employee's twelve fields; a salary structure assigned in Desk reaches Testifield
        # (no tf_ref on it, so no condition), its body without base or amount
        import importlib
        import testifield_bridge
        for m in ("setup", "api"):
            sys.modules.pop(f"testifield_bridge.{m}", None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        setup = importlib.import_module("testifield_bridge.setup")
        _Doc.get_password = lambda self, *a, **k: None
        self.frappe.get_meta = lambda dt: types.SimpleNamespace(is_submittable=dt in ("Purchase Receipt", "Salary Structure Assignment"))
        self.store.doctypes = set(self.store.doctypes) | {"Salary Structure Assignment"}
        self.addCleanup(lambda: delattr(_Doc, "get_password"))
        setup.ensure_webhooks(url="https://tf.example/api/finance/webhook", secret="s")
        hooks = {(d["webhook_doctype"], d["webhook_docevent"]): d for (t, _n), d in self.store.docs.items() if t == "Webhook"}
        emp = hooks[("Employee", "on_update")]
        self.assertEqual(emp["condition"], "doc.tf_ref")
        self.assertIn("date_of_birth", emp["webhook_json"])
        self.assertNotIn("approval_status", emp["webhook_json"])
        ssa = hooks[("Salary Structure Assignment", "on_submit")]
        # only an assignment to an Employee Testifield made: its tf_ref, fetched onto the assignment
        # (a webhook condition sees only doc and utils, PR 297 review)
        # doc.get, not doc.tf_employee_ref: a site whose field is missing reads it as empty, never
        # raises inside the Desk submit (PR 297 review); the body itself is pinned in test_webhook_body
        self.assertEqual(ssa["condition"], 'doc.get("tf_employee_ref")')
        # a submitted assignment only: never a draft (PR 297 review)
        self.assertEqual(sorted(ev for dt, ev in hooks if dt == "Salary Structure Assignment"), ["on_cancel", "on_submit"])

    def test_a_salary_structure_assignment_carries_its_employee_tf_ref_fetched_read_only(self):
        made, _logged = self._fields_stub({})
        self.store.doctypes = set(self.store.doctypes) | {"Salary Structure Assignment"}
        self.hr.ensure_hr_custom_fields()
        (f,) = made["Salary Structure Assignment"]
        self.assertEqual((f["fieldname"], f["fetch_from"], f["read_only"], f["fieldtype"]),
                         ("tf_employee_ref", "employee.tf_ref", 1, "Data"))

    def test_a_leave_application_carries_its_employee_tf_ref_fetched_read_only(self):
        # its webhook goes only for an Employee Testifield made (testifield PR 458 security review)
        made, _logged = self._fields_stub({})
        self.store.doctypes = set(self.store.doctypes) | {"Leave Application"}
        self.hr.ensure_hr_custom_fields()
        f = made["Leave Application"][-1]
        self.assertEqual((f["fieldname"], f["fetch_from"], f["read_only"], f["insert_after"]),
                         ("tf_employee_ref", "employee.tf_ref", 1, "tf_user"))

    def test_leaves_saved_before_the_field_get_their_employee_tf_ref_once_and_only_where_empty(self):
        made, _logged = self._fields_stub({})
        rows, written = {"Employee": [types.SimpleNamespace(name="HR-EMP-1", tf_ref="emp:1")],
                         "Leave Application": [types.SimpleNamespace(name="LA-1", employee="HR-EMP-1")]}, []
        asked = []
        def get_all(dt, filters, fields):
            asked.append((dt, filters))
            return rows[dt]
        self.frappe.get_all = get_all
        self.frappe.db.set_value = lambda *a, **k: written.append((a, k))
        self.assertEqual(self.hr.backfill_leave_employee_ref(), 1)
        self.assertEqual(asked[1], ("Leave Application", {"employee": ["in", ["HR-EMP-1"]], "tf_employee_ref": ["is", "not set"]}))
        self.assertEqual(written, [(("Leave Application", "LA-1", "tf_employee_ref", "emp:1"), {"update_modified": False})])
        rows["Employee"] = []
        self.assertEqual(self.hr.backfill_leave_employee_ref(), 0)

    def _fields_stub(self, shared_counts):
        made = {}
        cf = types.ModuleType("frappe.custom.doctype.custom_field.custom_field")
        cf.create_custom_fields = lambda fields, **k: made.update(fields)
        for m in ("frappe.custom", "frappe.custom.doctype", "frappe.custom.doctype.custom_field"):
            sys.modules[m] = types.ModuleType(m)
        sys.modules["frappe.custom.doctype.custom_field.custom_field"] = cf
        self.frappe.get_meta = lambda dt: types.SimpleNamespace(fields=[types.SimpleNamespace(fieldname="employee")],
                                                                has_field=lambda f: f != "ifsc_code")
        self.frappe.db.has_column = lambda dt, col: True
        self.store.setters, self.store.perms = [], []
        self.frappe.make_property_setter = lambda d, validate_fields_for_doctype=True: self.store.setters.append(d)
        self.frappe.clear_cache = lambda doctype=None: None
        perms = types.ModuleType("frappe.permissions")
        perms.add_permission = lambda dt, role, permlevel=0, ptype=None: self.store.perms.append(("add", dt, role, permlevel))
        perms.update_permission_property = lambda dt, role, permlevel, ptype, value: self.store.perms.append((ptype, dt, role, permlevel, value))
        sys.modules["frappe.permissions"] = perms
        self.store.level1_roles = ["HR Manager"]
        self.frappe.db.exists = (lambda orig: lambda dt, *a, **k: True if dt in ("Custom DocPerm", "DocType") else orig(dt, *a, **k))(self.frappe.db.exists)
        logged = []
        self.frappe.log_error = lambda title, message: logged.append(message)
        def sql(q, *a):
            self.store.events.append(("sql", q.split(" ")[0]))
            dt = q.split("`tab")[1].split("`")[0]
            return [[shared_counts.get(dt, (0, 0))[0 if "having" in q else 1]]]
        self.frappe.db.sql = sql
        self.frappe.get_all = lambda dt, *a, **k: [{"role": r} for r in self.store.level1_roles] if dt in ("Custom DocPerm", "DocPerm") else []
        return made, logged

    def test_tf_ref_is_unique_where_no_records_share_one_and_nothing_is_rewritten(self):
        made, logged = self._fields_stub({"Employee": (2, 0)})
        self.hr.ensure_hr_custom_fields()                       # after_migrate: never stops the upgrade
        self.assertEqual(made["Employee"][0]["unique"], 0)
        self.assertEqual(made["Gratuity"][0]["unique"], 1)
        self.assertIn("shared_values", logged[0])
        self.assertNotIn("update", [e[1] for e in self.store.events if e[0] == "sql"])
        with self.assertRaisesRegex(_Throw, "a person must look"):
            self.hr.ensure_hr_custom_fields(strict=True)        # setup_hr: may fail, and says why

    # testifield#281 (Ashish, 25 Dec): the bank, PAN, UAN and ESI fields are HR Manager's alone
    def test_the_number_fields_are_hr_managers_alone(self):
        made, _ = self._fields_stub({})
        self.hr.ensure_hr_custom_fields()
        new = {f["fieldname"]: f for f in made["Employee"]}
        for f in ("uan", "esi_no"):
            self.assertEqual((new[f]["permlevel"], new[f]["read_only"], new[f]["no_copy"]), (1, 1, 1), f)
        self.assertEqual((new["uan"]["length"], new["esi_no"]["length"]), (12, 10))
        self.assertEqual([(d["doctype"], d["fieldname"]) for d in self.store.setters],
                         [("Employee", f) for f in ("bank_name", "bank_ac_no", "pan_number", "uan", "esi_no", "provident_fund_account", "iban")]
                         + [("Salary Slip", "bank_name"), ("Salary Slip", "bank_account_no")],
                         "every number field the site has, at level 1 (ifsc_code absent here); the PF account and IBAN too, "
                         "and the slip's copies (Ashish, 25 Dec)")
        self.assertTrue(all(d["property"] == "permlevel" and d["value"] == "1" for d in self.store.setters))
        self.assertEqual(self.store.perms, [("add", "Employee", "HR Manager", 1), ("read", "Employee", "HR Manager", 1, 1),
                                            ("write", "Employee", "HR Manager", 1, 1),
                                            ("add", "Salary Slip", "HR Manager", 1), ("read", "Salary Slip", "HR Manager", 1, 1)])

    # PR 34 review: another role holding the numbers' level stops the HR set-up, and never an upgrade
    def test_another_role_at_the_numbers_level_is_refused_on_setup_logged_on_migrate(self):
        made, logged = self._fields_stub({})
        self.store.level1_roles = ["HR Manager", "HR User"]
        with self.assertRaisesRegex(_Throw, "HR User"):
            self.hr.ensure_hr_custom_fields(strict=True)
        self.hr.ensure_hr_custom_fields()
        self.assertTrue(logged and logged[-1].startswith("_Throw: Employee") and "HR User" in logged[-1],
                        "after_migrate logs the class, the doctype and the role, and goes on")

    # Ashish, 25 Dec: an Employee's history written before 0.1.38 loses the numbers' values, nothing else
    def test_old_history_loses_the_numbers_and_nothing_else(self):
        import json
        self.store.versions = {"V1": json.dumps({"changed": [["pan_number", "OLDPN1234X", "ABCDE1234F"], ["designation", "A", "B"]]}),
                               "V2": json.dumps({"changed": [["iban", "x", "y"]]}), "V3": json.dumps({"changed": [["status", "Active", "Left"]]}),
                               "V4": "not json"}
        written = {}
        self.frappe.db.get_value = lambda dt, name, field: self.store.versions[name]
        self.frappe.db.set_value = lambda dt, name, field, value, update_modified=True: written.update({name: (json.loads(value), update_modified)})
        self.assertEqual(self.hr.strip_number_history(), 2)
        self.assertEqual(written, {"V1": ({"changed": [["designation", "A", "B"]]}, False), "V2": ({"changed": []}, False)})

    def test_the_hr_secret_is_returned_only_when_the_key_is_made(self):
        first = self.hr.make_hr_integration_user()
        self.assertEqual(first["api_secret"], "SECRET")
        again = self.hr.make_hr_integration_user()
        self.assertNotIn("api_secret", again, "a re-run never prints the secret again")

    def test_submit_gratuity_never_confirms_a_submitted_one_for_another_employee(self):
        self.as_hr()
        g = self._draft_gratuity(); g["docstatus"] = 1
        with self.assertRaisesRegex(_Throw, "employee changed"):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-2", 48076.92, "2026-11-27 10:00:00")
        g["employee"] = "EMP-OTHER-COMPANY"
        with self.assertRaises(self.frappe.PermissionError):
            self.hr.submit_gratuity("GR-1", "gr:1", "asha", "EMP-OTHER-COMPANY", 48076.92, "2026-11-27 10:00:00")

    def test_the_fixed_term_rule_is_built_on_basic_when_the_standard_rule_names_no_earnings(self):
        std = self.frappe.new_doc("Gratuity Rule"); std.update({"name": "Indian Standard Gratuity Rule", "minimum_year_for_gratuity": 5}); std.insert()
        self.frappe.copy_doc = lambda d: _Doc(d.doctype, self.store, **{k: v for k, v in d.items() if k != "name"})
        self.assertEqual(self.hr.ensure_fixed_term_gratuity_rule(sandbox=1), "made")
        rule = self.store.docs[("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE)]
        self.assertEqual(rule["minimum_year_for_gratuity"], 1)
        self.assertEqual([r.salary_component for r in rule["applicable_earnings_component"]], ["Basic"])
        self.assertEqual(self.store.docs[("Salary Component", "Salary Component-2")]["type"], "Earning")

    def _rule_with_existing_basic(self, basic):
        std = self.frappe.new_doc("Gratuity Rule"); std.update({"name": "Indian Standard Gratuity Rule"}); std.insert()
        self.frappe.copy_doc = lambda d: _Doc(d.doctype, self.store, **{k: v for k, v in d.items() if k != "name"})
        real = self.frappe.db.get_value
        basic = {"statistical_component": 0, "depends_on_payment_days": 1, **basic} if basic else basic
        self.frappe.db.get_value = lambda dt, f, fields=None, as_dict=False: (types.SimpleNamespace(**basic) if basic else None) if dt == "Salary Component" else real(dt, f, fields, as_dict)
        return self.hr.ensure_fixed_term_gratuity_rule(sandbox=1)

    def test_a_basic_this_fixture_did_not_make_is_never_used_for_the_gratuity_rule(self):
        own = {k: self.hr.SANDBOX_EARNING[k] for k in ("type", "salary_component_abbr", "description")}
        for basic in ({"type": "Deduction", "salary_component_abbr": "B", "description": self.hr.SANDBOX_EARNING["description"]},
                      {"type": "Earning", "salary_component_abbr": "BAS", "description": "Basic pay (payroll)"},
                      {**own, "disabled": 1}, {**own, "amount_based_on_formula": 1}):
            basic = {"disabled": 0, "amount_based_on_formula": 0, **basic}
            self.setUp()
            self.assertIn("this fixture did not make", self._rule_with_existing_basic(basic), basic)
            self.assertNotIn(("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE), self.store.docs)

    def test_frappe_hr_stock_basic_is_used_for_the_gratuity_rule(self):
        # the Basic Frappe HR makes at site set-up (Earning, B, "Basic"): Ashish's choice (a), #208
        stock = {"type": "Earning", "salary_component_abbr": "B", "description": "Basic", "disabled": 0, "amount_based_on_formula": 0}
        self.assertEqual(self._rule_with_existing_basic(stock), "made")
        rule = self.store.docs[("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE)]
        self.assertEqual([r.salary_component for r in rule["applicable_earnings_component"]], ["Basic"])
        self.assertFalse([e for e in self.store.events if e[0] == "insert" and e[1] == "Salary Component"], "nothing new made")

    def test_a_stock_looking_basic_that_is_disabled_formula_based_or_described_otherwise_is_refused(self):
        stock = {"type": "Earning", "salary_component_abbr": "B", "description": "Basic", "disabled": 0, "amount_based_on_formula": 0}
        for basic in ({**stock, "disabled": 1}, {**stock, "amount_based_on_formula": 1},
                      {**stock, "description": "Basic pay (payroll)"}, {**stock, "type": "Deduction"}):
            self.setUp()
            self.assertIn("this fixture did not make", self._rule_with_existing_basic(basic), basic)
            self.assertNotIn(("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE), self.store.docs)

    def test_the_gratuity_rule_is_made_only_on_a_sandbox_even_when_called_directly(self):
        # setup_hr's sandbox gate is not the only guard: the function refuses by itself (#216)
        std = self.frappe.new_doc("Gratuity Rule"); std.update({"name": "Indian Standard Gratuity Rule"}); std.insert()
        for call in (lambda: self.hr.ensure_fixed_term_gratuity_rule(), lambda: self.hr.ensure_fixed_term_gratuity_rule(sandbox=0)):
            self.assertIn("not a sandbox", call())
        self.assertNotIn(("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE), self.store.docs)
        self.assertFalse([e for e in self.store.events if e[0] == "insert" and e[1] == "Salary Component"])

    def test_a_basic_that_is_statistical_or_not_paid_by_payment_days_is_refused(self):
        stock = {"type": "Earning", "salary_component_abbr": "B", "description": "Basic", "disabled": 0, "amount_based_on_formula": 0}
        for basic in ({**stock, "statistical_component": 1}, {**stock, "depends_on_payment_days": 0}):
            self.setUp()
            self.assertIn("this fixture did not make", self._rule_with_existing_basic(basic), basic)
            self.assertNotIn(("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE), self.store.docs)

    def test_the_fixture_own_basic_is_reused(self):
        own = {**{k: self.hr.SANDBOX_EARNING[k] for k in ("type", "salary_component_abbr", "description")}, "disabled": 0, "amount_based_on_formula": 0}
        self.assertEqual(self._rule_with_existing_basic(own), "made")
        rule = self.store.docs[("Gratuity Rule", self.hr.FIXED_TERM_GRATUITY_RULE)]
        self.assertEqual([r.salary_component for r in rule["applicable_earnings_component"]], ["Basic"])

    def test_a_fixture_error_that_is_not_a_validation_still_stops_the_set_up(self):
        settings = self.frappe.new_doc("HR Settings")
        settings.meta = types.SimpleNamespace(has_field=lambda f: True)
        self.frappe.get_single = lambda dt: settings
        self.hr.ensure_hr_custom_fields = lambda **k: []
        def denied(**k):
            raise self.frappe.PermissionError("not permitted")
        self.hr.ensure_fixed_term_gratuity_rule = denied
        with self.assertRaises(self.frappe.PermissionError):
            self.hr.setup_hr(sandbox=1)

    def test_a_sandbox_fixture_that_fails_is_reported_and_the_set_up_goes_on(self):
        settings = self.frappe.new_doc("HR Settings")
        settings.meta = types.SimpleNamespace(has_field=lambda f: True)
        self.frappe.get_single = lambda dt: settings
        self.hr.ensure_hr_custom_fields = lambda **k: []
        def refused(**k):
            raise type("MandatoryError", (self.frappe.ValidationError,), {})("[Gratuity Rule]: applicable_earnings_component")
        self.hr.ensure_fixed_term_gratuity_rule = refused
        self.frappe.db.rollback = lambda: (self.store.rolled_back.append(True), self.store.events.append(("rollback",)))
        out = self.hr.setup_hr(sandbox=1)
        self.assertTrue(out["gratuity_rule"].startswith("not made: MandatoryError"))
        self.assertIn("gratuity_submit_roles", out, "the set-up went on past the fixture")
        self.assertEqual(self.store.rolled_back, [True], "only the fixture's own work is undone")
        self.assertEqual(out["components"], {"made": ["ESI (Employee)", "Labour Welfare Fund (Employee)"]})
        # the components were committed after they were made and before the rule failed, so its
        # rollback cannot undo them: a commit lies between the last component insert and the rollback
        ev = self.store.events
        last_insert = max(i for i, e in enumerate(ev) if e[0] == "insert" and e[1] == "Salary Component")
        rollback = next(i for i, e in enumerate(ev) if e[0] == "rollback")
        self.assertTrue(any(e[0] == "commit" for e in ev[last_insert:rollback]), "the components are committed before the next fixture")

    def test_the_hr_user_gets_the_five_hr_roles_and_never_system_manager(self):
        out = self.hr.make_hr_integration_user()
        self.assertEqual(out["roles"], sorted(self.hr.HR_ROLES))
        self.assertNotIn("System Manager", out["roles"])
        self.assertEqual(out["user"], self.hr.HR_USER)

    def test_a_new_hr_user_is_named_by_its_email_before_it_is_validated(self):
        out = self.hr.make_hr_integration_user()
        self.assertEqual(out["user"], self.hr.HR_USER)
        self.assertIn("api_secret", out, "made now, so its secret is returned once")

    def test_an_existing_hr_user_keeps_its_name_and_its_key(self):
        user = self.frappe.new_doc("User"); user.update({"name": self.hr.HR_USER, "email": self.hr.HR_USER, "api_key": "kept"}); user.insert()
        out = self.hr.make_hr_integration_user()
        self.assertEqual((out["user"], out["api_key"]), (self.hr.HR_USER, "kept"))
        self.assertNotIn("api_secret", out, "a re-run without rotate never prints a secret")

    def test_submit_roles_reads_docperm_and_custom_docperm(self):
        self.store.perms += [("DocPerm", "Gratuity", "HR Manager", 1), ("Custom DocPerm", "Gratuity", "Accounts Manager", 1),
                             ("DocPerm", "Gratuity", "HR User", 0), ("DocPerm", "Leave Application", "Leave Approver", 1)]
        self.assertEqual(self.hr.submit_roles("Gratuity"), ["Accounts Manager", "HR Manager"])
        self.assertEqual(self.hr.submit_roles("Exit Interview"), [])

    def test_create_refuses_fields_outside_its_list_and_a_tf_ref_that_is_not_text(self):
        self.as_hr()
        for bad in ({"tf_ref": "s:1", "tf_user": "u", "employee": "EMP-1", "amended_from": "SEP-9"},
                    {"tf_ref": "s:1", "tf_user": "u", "employee": "EMP-1", "naming_series": "X-"}):
            with self.assertRaisesRegex(_Throw, "does not accept"):
                self.hr.create_employee_separation(bad)
        with self.assertRaisesRegex(_Throw, "as text"):
            self.hr.create_employee_separation({"tf_ref": ["is", "set"], "tf_user": "u", "employee": "EMP-1"})
        self.assertFalse([e for e in self.store.events if e[0] == "insert"])

    def test_create_refuses_an_employee_testifield_hr_may_not_read(self):
        self.as_hr()
        with self.assertRaises(self.frappe.PermissionError):
            self.hr.create_exit_interview({"tf_ref": "x:1", "tf_user": "u", "employee": "EMP-OTHER-COMPANY"})
        out = self.hr.create_exit_interview({"tf_ref": "x:1", "tf_user": "u", "employee": "EMP-1"})
        self.assertFalse(out["existing"])

    def test_the_hr_user_is_refused_when_a_role_is_missing_on_the_site(self):
        self.store.roles.discard("Interviewer")
        with self.assertRaisesRegex(_Throw, "Roles missing"):
            self.hr.make_hr_integration_user()
        self.assertFalse([e for e in self.store.events if e[0] == "save"])

    def test_the_components_and_the_rule_only_on_a_sandbox(self):
        settings = self.frappe.new_doc("HR Settings")
        settings.meta = types.SimpleNamespace(has_field=lambda f: True)
        self.frappe.get_single = lambda dt: settings
        self.hr.ensure_hr_custom_fields = lambda **k: []       # needs a site's meta; covered on the box
        out = self.hr.setup_hr(sandbox=0)
        self.assertIn("not on a site that is not a sandbox", out["components"])
        self.assertFalse(self.frappe.db.exists("Salary Component", "ESI (Employee)"))

    def test_find_by_tf_ref_on_hr_doctypes_is_for_testifield_hr_only_and_takes_text(self):
        import importlib
        import testifield_bridge
        sys.modules.pop("testifield_bridge.api", None)
        if hasattr(testifield_bridge, "api"):
            delattr(testifield_bridge, "api")
        api = importlib.import_module("testifield_bridge.api")
        used = []
        self.frappe.get_all = lambda dt, filters, fields, limit: used.append("get_all") or []
        self.frappe.get_list = lambda dt, filters, fields, limit: used.append("get_list") or []
        self.frappe.session.user = "testifield@erp.internal"      # the finance key
        with self.assertRaises(self.frappe.PermissionError):
            api.find_by_tf_ref("Employee Separation", "sep:1")
        self.as_hr()
        self.assertIsNone(api.find_by_tf_ref("Employee Separation", "sep:1"))
        self.assertEqual(used, ["get_list"], "an HR record through the HR user's own permissions")
        with self.assertRaisesRegex(_Throw, "as text"):
            api.find_by_tf_ref("Employee Separation", ["like", "sep:%"])
        # a finance doctype too, through the caller's own permissions (#375)
        used.clear()
        self.frappe.session.user = "testifield@erp.internal"
        self.assertIsNone(api.find_by_tf_ref("Purchase Receipt", "store_verification:1:verified"))
        self.assertEqual(used, ["get_list"], "a finance record through the caller's own permissions")
        # a caller who may not read the doctype is refused, never answered none (PR 376 review)
        self.frappe.has_permission = lambda dt, ptype="read", doc=None, user=None: False
        with self.assertRaises(self.frappe.PermissionError):
            api.find_by_tf_ref("Purchase Receipt", "store_verification:1:verified")


if __name__ == "__main__":
    unittest.main()
