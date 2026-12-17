"""The leave balance read (testifield#444; finance-core-bridge.md, Attendance and leave, The balance), without a
site: testifield-hr only, a readable Employee, an existing Leave Type, ISO dates; one number back.

    python3 -B -m unittest testifield_bridge.test_leave
"""
import importlib, sys, types, unittest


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
    store = types.SimpleNamespace(types={"Casual leave"}, unreadable=set(), asked=[], not_ours=set())
    f.store = store
    f.db = types.SimpleNamespace(exists=lambda dt, name=None: name in store.types if dt == "Leave Type" else True,
                                 get_value=lambda dt, name, field: None if name in store.not_ours else "emp:1")
    f.has_permission = lambda dt, ptype, doc=None, user=None: doc not in store.unreadable
    la = types.ModuleType("hrms.hr.doctype.leave_application.leave_application")
    def get_leave_balance_on(employee, leave_type, date, to_date=None, **k):
        store.asked.append((employee, leave_type, date, to_date))
        return 4.5
    la.get_leave_balance_on = get_leave_balance_on
    for m in ("hrms", "hrms.hr", "hrms.hr.doctype", "hrms.hr.doctype.leave_application"):
        sys.modules[m] = types.ModuleType(m)
    sys.modules.update({"frappe": f, "hrms.hr.doctype.leave_application.leave_application": la})
    return f, store


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False


@unittest.skipIf(REAL, "runs without a site")
class LeaveBalance(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("leave", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.m = importlib.import_module("testifield_bridge.leave")

    def ask(self, **k):
        a = dict(employee="HR-EMP-00001", leave_type="Casual leave", from_date="2026-12-20", to_date="2026-12-21")
        a.update(k)
        return self.m.leave_balance(**a)

    def test_returns_the_balance_and_nothing_else(self):
        self.assertEqual(self.ask(), {"balance": 4.5})
        self.assertEqual(self.store.asked, [("HR-EMP-00001", "Casual leave", "2026-12-20", "2026-12-21")])

    def test_only_the_hr_user(self):
        self.f.session.user = "someone@x"
        with self.assertRaises(self.f.PermissionError):
            self.ask()

    def test_an_employee_it_may_not_read_is_refused(self):
        self.store.unreadable.add("HR-EMP-00001")
        with self.assertRaises(self.f.PermissionError):
            self.ask()

    # PR 458 security review: as the webhook, only an Employee Testifield made
    def test_an_employee_testifield_did_not_make_is_refused(self):
        self.store.not_ours.add("HR-EMP-00001")
        with self.assertRaisesRegex(_Throw, "not an Employee Testifield made"):
            self.ask()
        self.assertEqual(self.store.asked, [])

    def test_an_unknown_leave_type_is_refused(self):
        with self.assertRaisesRegex(_Throw, "not a Leave Type"):
            self.ask(leave_type="Sabbatical")

    def test_dates_are_iso_and_in_order(self):
        for k in ({"from_date": "20/12/2026"}, {"to_date": "2026-02-30"}, {"from_date": "2026-12-22"}, {"to_date": None}):
            with self.assertRaisesRegex(_Throw, "date"):
                self.ask(**k)
        self.assertEqual(self.store.asked, [])

    def test_names_are_text(self):
        for k in ({"employee": ["x"]}, {"leave_type": ""}):
            with self.assertRaises(_Throw):
                self.ask(**k)

    def _payroll(self, slips=False):
        hr = importlib.import_module("testifield_bridge.hr")
        settings, commits, saved = {"payroll_based_on": "Leave", "consider_unmarked_attendance_as": "Present"}, [], []
        self.settings = settings
        self.f.db.get_single_value = lambda dt, field: settings[field]
        class Doc(types.SimpleNamespace):
            def save(self, ignore_permissions=False):
                settings["payroll_based_on"] = self.payroll_based_on
                saved.append(1)
        self.f.get_doc = lambda dt: Doc(payroll_based_on=settings["payroll_based_on"])
        self.f.db.set_single_value = lambda *a: self.fail("never a raw set_single_value: no change-log row")
        self.f.db.commit = lambda: commits.append(1)
        self.f.db.exists = lambda dt, filters=None: dt in (slips or ()) and filters == {"docstatus": ["<", 2]}
        return hr, commits, saved

    def test_payroll_based_on_set_to_attendance_once(self):
        hr, commits, saved = self._payroll()
        self.assertEqual(hr.payroll_based_on_attendance(),
                         {"before": "Leave", "changed": True, "unmarked_as": "Present", "payroll_based_on": "Attendance"})
        self.assertEqual(hr.payroll_based_on_attendance(),
                         {"before": "Attendance", "changed": False, "unmarked_as": "Present", "payroll_based_on": "Attendance"})
        self.assertEqual(len(commits), 1, "a second run changes nothing")
        self.assertEqual(len(saved), 1, "through the document's save, so a Version row records it")

    # PR 458 security review: every payroll run after it changes, so a site with pay already run waits for the flag
    def test_a_site_that_has_run_or_is_running_payroll_keeps_its_basis_without_the_apply_flag(self):
        for slips, why in ((("Salary Slip",), "salary slips exist"), (("Payroll Entry",), "a payroll entry exists")):
            hr, commits, saved = self._payroll(slips=slips)
            out = hr.payroll_based_on_attendance()
            self.assertEqual((out["before"], out["changed"], out["payroll_based_on"]), ("Leave", False, "Leave"))
            self.assertIn(why, out["held"])
            self.assertIn("TF_PAYROLL_ON_ATTENDANCE_APPLY", out["held"])
            self.assertEqual((commits, saved), ([], []))
            out = hr.payroll_based_on_attendance(apply_changes=True)
            self.assertEqual((out["changed"], out["payroll_based_on"]), (True, "Attendance"))

    def test_a_site_counting_unmarked_days_absent_keeps_its_basis_without_the_apply_flag(self):
        hr, commits, saved = self._payroll()
        self.settings["consider_unmarked_attendance_as"] = "Absent"
        out = hr.payroll_based_on_attendance()
        self.assertEqual((out["changed"], out["unmarked_as"], out["payroll_based_on"]), (False, "Absent", "Leave"))
        self.assertIn("unmarked days would be paid as absent", out["held"])
        self.assertEqual(hr.payroll_based_on_attendance(apply_changes=True)["payroll_based_on"], "Attendance")

if __name__ == "__main__":
    unittest.main()
