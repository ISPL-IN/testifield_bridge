"""Attendance in a paid period (testifield#484; finance-core-bridge.md, Attendance and leave), without a site:
paid_slip reads the slip from the database for testifield-hr only, on a readable Employee Testifield made; the guard
refuses testifield-hr's submit or cancel of an Attendance on a covered day, and never a person's in Desk.

    python3 -B -m unittest testifield_bridge.test_attendance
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
    f.session = types.SimpleNamespace(user="testifield-hr@erp.internal")
    # slips: (employee, start, end, docstatus)
    store = types.SimpleNamespace(slips=[], unreadable=set(), not_ours=set(), asked=[])
    f.store = store
    def exists(dt, filters=None):
        if dt != "Salary Slip":
            return True
        store.asked.append(filters)
        for i, (e, s, t, ds) in enumerate(store.slips):
            if (e == filters["employee"] and ds != filters["docstatus"][1]
                    and s <= filters["start_date"][1] and t >= filters["end_date"][1]):
                return f"Sal Slip/{e}/{i:05d}"
        return None
    f.db = types.SimpleNamespace(exists=exists,
                                 get_value=lambda dt, name, field: None if name in store.not_ours else "worker:1")
    f.has_permission = lambda dt, ptype, doc=None, user=None: doc not in store.unreadable
    sys.modules["frappe"] = f
    return f, store


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False


@unittest.skipIf(REAL, "runs without a site")
class PaidSlip(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("attendance", "leave", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.m = importlib.import_module("testifield_bridge.attendance")

    def ask(self, **k):
        a = dict(employee="HR-EMP-00001", from_date="2026-12-10", to_date="2026-12-12")
        a.update(k)
        return self.m.paid_slip(**a)

    def test_a_slip_that_meets_the_dates_is_named_draft_or_submitted(self):
        self.store.slips = [("HR-EMP-00001", "2026-12-01", "2026-12-10", 0)]
        self.assertEqual(self.ask(), {"slip": "Sal Slip/HR-EMP-00001/00000"})
        self.store.slips = [("HR-EMP-00001", "2026-12-12", "2026-12-31", 1)]
        self.assertEqual(self.ask(), {"slip": "Sal Slip/HR-EMP-00001/00000"})

    def test_none_a_cancelled_one_or_another_employees_is_no_slip(self):
        self.assertEqual(self.ask(), {"slip": None})
        self.store.slips = [("HR-EMP-00001", "2026-12-01", "2026-12-31", 2), ("HR-EMP-00002", "2026-12-01", "2026-12-31", 1),
                            ("HR-EMP-00001", "2026-11-01", "2026-11-30", 1)]
        self.assertEqual(self.ask(), {"slip": None})

    def test_only_the_hr_user(self):
        self.f.session.user = "testifield@erp.internal"
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.assertEqual(self.store.asked, [])

    def test_an_employee_it_may_not_read_or_testifield_did_not_make_is_refused(self):
        self.store.unreadable.add("HR-EMP-00001")
        with self.assertRaises(self.f.PermissionError):
            self.ask()
        self.store.unreadable.clear()
        self.store.not_ours.add("HR-EMP-00001")
        with self.assertRaisesRegex(_Throw, "not an Employee Testifield made"):
            self.ask()
        self.assertEqual(self.store.asked, [])

    def test_dates_are_iso_and_in_order_and_the_employee_is_text(self):
        for k in (dict(from_date="2026-13-01"), dict(to_date="12/12/2026"), dict(from_date="2026-12-12", to_date="2026-12-10"),
                  dict(employee={"like": "%"}), dict(employee="")):
            with self.assertRaises(_Throw, msg=str(k)):
                self.ask(**k)
        self.assertEqual(self.store.asked, [])


@unittest.skipIf(REAL, "runs without a site")
class Guard(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        import testifield_bridge
        for m in ("attendance", "leave", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)
        self.m = importlib.import_module("testifield_bridge.attendance")
        self.doc = types.SimpleNamespace(name="HR-ATT-0001", get=lambda k: {"employee": "HR-EMP-00001", "attendance_date": "2026-12-10"}.get(k))

    def test_testifield_hr_never_submits_or_cancels_a_covered_day(self):
        self.store.slips = [("HR-EMP-00001", "2026-12-01", "2026-12-31", 0)]
        for event in ("before_submit", "before_cancel"):
            with self.assertRaisesRegex(self.m.PaidPeriodError, "a person corrects a paid day", msg=event):
                self.m.guard(self.doc, event)
        self.assertTrue(issubclass(self.m.PaidPeriodError, self.f.ValidationError), "a 417 refusal, held for a person")

    def test_no_day_or_no_employee_is_refused_never_read_as_no_slip(self):
        for missing in ("attendance_date", "employee"):
            doc = types.SimpleNamespace(name="HR-ATT-0002", get=lambda k, m=missing: None if k == m else {"employee": "HR-EMP-00001", "attendance_date": "2026-12-10"}.get(k))
            with self.assertRaisesRegex(self.m.PaidPeriodError, "no employee or date", msg=missing):
                self.m.guard(doc, "before_submit")

    def test_an_uncovered_day_passes(self):
        self.store.slips = [("HR-EMP-00001", "2026-11-01", "2026-11-30", 1), ("HR-EMP-00001", "2026-12-01", "2026-12-31", 2)]
        self.m.guard(self.doc, "before_submit")

    def test_a_person_in_desk_is_not_held(self):
        self.store.slips = [("HR-EMP-00001", "2026-12-01", "2026-12-31", 1)]
        self.f.session.user = "hr.manager@example.com"
        self.m.guard(self.doc, "before_cancel")
        self.assertEqual(self.store.asked, [])

    # testifield#589: Frappe HR's own On Leave Attendance is inserted with validation skipped, which skips the
    # before_ hooks; on_submit and on_cancel still run, and the leave is guarded itself
    def test_the_hooks_are_registered_on_the_four_attendance_events_and_the_leave(self):
        hooks = importlib.import_module("testifield_bridge.hooks")
        self.assertEqual(hooks.doc_events["Attendance"], {e: "testifield_bridge.attendance.guard"
                                                          for e in ("before_submit", "before_cancel", "on_submit", "on_cancel")})
        self.assertEqual(hooks.doc_events["Leave Application"], {e: "testifield_bridge.attendance.leave_guard"
                                                                 for e in ("before_submit", "before_cancel")})

    def _leave(self, frm="2026-12-09", to="2026-12-11"):
        v = {"employee": "HR-EMP-00001", "from_date": frm, "to_date": to}
        return types.SimpleNamespace(name="HR-LAP-0001", get=lambda k: v.get(k))

    def test_testifield_hr_never_grants_or_withdraws_leave_over_a_paid_day(self):
        self.store.slips = [("HR-EMP-00001", "2026-12-01", "2026-12-10", 0)]
        for event in ("before_submit", "before_cancel"):
            with self.assertRaisesRegex(self.m.PaidPeriodError, "a person corrects a paid period", msg=event):
                self.m.leave_guard(self._leave(), event)

    def test_a_leave_outside_any_slip_passes_and_a_person_in_desk_is_not_held(self):
        self.store.slips = [("HR-EMP-00001", "2026-11-01", "2026-11-30", 1), ("HR-EMP-00001", "2026-12-01", "2026-12-31", 2)]
        self.m.leave_guard(self._leave(), "before_submit")
        self.store.slips = [("HR-EMP-00001", "2026-12-01", "2026-12-31", 1)]
        self.f.session.user = "hr.manager@example.com"
        self.m.leave_guard(self._leave(), "before_submit")

    def test_a_leave_with_no_dates_or_employee_is_refused(self):
        doc = types.SimpleNamespace(name="HR-LAP-0002", get=lambda k: None)
        with self.assertRaisesRegex(self.m.PaidPeriodError, "no employee or dates"):
            self.m.leave_guard(doc, "before_submit")


if __name__ == "__main__":
    unittest.main()
