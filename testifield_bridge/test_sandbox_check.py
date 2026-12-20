"""The Gratuity submit check's decisions, without a site (testifield#217). On the box
it runs against the real sandbox; here the fixtures are stand-ins.

    python3 -B -m unittest testifield_bridge.test_sandbox_check
"""
import importlib, sys, types, unittest


class _PermissionError(Exception):
    pass


def _stub():
    f = types.ModuleType("frappe")
    f.PermissionError = _PermissionError
    f.ValidationError = type("ValidationError", (Exception,), {})
    f._ = lambda s: s
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    log = []
    f.log = log
    f.session = types.SimpleNamespace(user="Administrator")
    def set_user(u):
        f.session.user = u
        log.append(("user", u))
    f.set_user = set_user
    def throw(msg, exc=None):
        raise (exc or Exception)(msg)
    f.throw = throw
    f.db = types.SimpleNamespace(commit=lambda: log.append(("commit",)), rollback=lambda: log.append(("rollback",)))
    f.conf = {"tf_sandbox": 1}
    f.companies = ["INOV IT Solutions Pvt Ltd"]
    f.leftover = []
    f.get_all = lambda dt, pluck=None, **k: list(f.companies) if dt == "Company" else (list(f.leftover) if dt == "Gratuity" else [])
    f.get_roles = lambda user=None: ["HR Manager", "All", "Guest"]
    utils = types.ModuleType("frappe.utils")
    pw = types.ModuleType("frappe.utils.password")
    sys.modules.update({"frappe": f, "frappe.utils": utils, "frappe.utils.password": pw})
    return f


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False


@unittest.skipIf(REAL, "runs without a site")
class GratuityCheck(unittest.TestCase):
    def setUp(self):
        self.f = _stub()
        for m in ("testifield_bridge.sandbox_check", "testifield_bridge.hr"):
            sys.modules.pop(m, None)
        self.sc = importlib.import_module("testifield_bridge.sandbox_check")
        self.draft = types.SimpleNamespace(name="GRA-1", tf_ref="tf-sandbox-check:gratuity:x", employee="EMP-9",
                                           amount=51923.08, modified="2026-11-29 07:30:00.000001", docstatus=0)
        self.cancelled = []
        self.sc._fixtures = lambda: {"employee": "EMP-9", "company": "C", "abbr": "A"}
        self.sc._hr_manager = lambda: "tf-sandbox-hr-manager@erp.internal"
        self.disabled = []
        self.sc._disable = lambda user: self.disabled.append(user)
        self.events = []
        self.sc._enable = lambda user: self.events.append(("enable", user))
        self.sc._draft = lambda fx: self.draft.name
        self.sc._load = lambda name: self.draft
        self.sc._cancel = lambda name: self.cancelled.append(name)
        self.submitted_by = []

    def hr_manager_submit(self, refused=True):
        def submit(name):
            self.events.append(("submit as", self.f.session.user))
            self.submitted_by.append(self.f.session.user)
            if refused:
                raise _PermissionError("no submit")
        self.sc._submit_as_session_user = submit

    def bridge_submit(self, docstatus=1):
        def submit_gratuity(name, tf_ref, tf_user, employee, amount, modified):
            self.submitted_by.append(self.f.session.user)
            self.assertEqual((name, tf_ref, employee, amount, modified),
                             (self.draft.name, self.draft.tf_ref, self.draft.employee, self.draft.amount, self.draft.modified))
            return {"name": name, "docstatus": docstatus, "existing": False}
        self.sc.hr.submit_gratuity = submit_gratuity

    def test_only_on_a_sandbox(self):
        for s in (0, None, "0"):
            with self.assertRaisesRegex(Exception, "sandbox only"):
                self.sc.gratuity_submit_check(sandbox=s)

    def test_only_on_a_site_whose_own_config_says_sandbox_whatever_the_argument(self):
        # bench execute on a client site with sandbox=1 must still make nothing (PR 221 review)
        for conf in ({}, {"tf_sandbox": 0}, {"tf_sandbox": "yes"}):
            self.f.conf = conf
            made = []
            self.sc._fixtures = lambda: made.append(1)
            with self.assertRaisesRegex(Exception, "tf_sandbox"):
                self.sc.gratuity_submit_check(sandbox=1)
            self.assertEqual(made, [])

    def test_never_on_a_site_with_any_company_but_the_sandbox_one(self):
        # one config key is not enough: a site holding a client's company is refused (PR 221 review)
        self.f.companies = ["INOV IT Solutions Pvt Ltd", "Some Client Ltd"]
        made = []
        self.sc._fixtures = lambda: made.append(1)
        with self.assertRaisesRegex(Exception, "Some Client Ltd"):
            self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(made, [])

    def test_the_hr_manager_user_is_enabled_only_around_its_own_submit(self):
        # made disabled, enabled just before its submit, disabled right after (PR 221 fourth review)
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        real = self.sc._disable
        self.sc._disable = lambda user: (self.events.append(("disable", user)), real(user))
        self.sc.gratuity_submit_check(sandbox=1)
        u = "tf-sandbox-hr-manager@erp.internal"
        i = self.events.index(("enable", u))
        self.assertEqual(self.events[i:i + 3], [("enable", u), ("submit as", u), ("disable", u)])
        self.assertEqual([e for e in self.events if e[0] == "enable"], [("enable", u)], "enabled once, for that submit only")

    def test_never_on_a_site_without_the_sandbox_company(self):
        self.f.companies = []
        made = []
        self.sc._fixtures = lambda: made.append(1)
        with self.assertRaisesRegex(Exception, "not a sandbox"):
            self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(made, [])

    def test_a_stranded_hr_manager_and_a_stranded_submitted_check_gratuity_are_cleaned_first(self):
        # a run killed after enabling the user or before its cancel is put right by the next run (PR 221 third review)
        self.f.leftover = ["GRA-OLD"]
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        order = []
        self.sc._disable = lambda user: (self.disabled.append(user), order.append("disable"))
        self.sc._cancel = lambda name: (self.cancelled.append(name), order.append("cancel " + name))
        self.sc._fixtures = lambda: (order.append("fixtures"), {"employee": "EMP-9", "company": "C", "abbr": "A"})[1]
        self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(order[:3], ["disable", "cancel GRA-OLD", "fixtures"])
        self.assertEqual(self.cancelled, ["GRA-OLD", "GRA-1"])

    def test_the_hr_manager_user_is_disabled_even_when_enabling_it_fails_half_way(self):
        def half(*a):
            raise RuntimeError("commit failed")
        self.sc._hr_manager = half
        with self.assertRaises(RuntimeError):
            self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(self.disabled, ["tf-sandbox-hr-manager@erp.internal"] * 2, "at the start and at the end")

    def test_the_hr_manager_user_is_disabled_again_after_the_check(self):
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(self.disabled, ["tf-sandbox-hr-manager@erp.internal"] * 3, "at the start, after its submit, at the end")

    def test_the_hr_manager_user_is_disabled_even_when_the_check_fails(self):
        self.hr_manager_submit(refused=True)
        def broken(*a):
            raise RuntimeError("site error")
        self.sc._load = broken
        with self.assertRaises(RuntimeError):
            self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(self.disabled, ["tf-sandbox-hr-manager@erp.internal"] * 3, "at the start, after its submit, at the end")

    def test_a_refusal_counts_only_when_the_user_really_holds_hr_manager(self):
        self.f.get_roles = lambda user=None: ["All", "Guest"]
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        out = self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(out["hr_manager_submit"], "not checked: the user does not hold HR Manager")
        self.assertFalse(out["ok"])

    def test_a_cancel_that_fails_is_reported_and_fails_the_check(self):
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        def stuck(name):
            raise type("LinkExistsError", (Exception,), {})("linked")
        self.sc._cancel = stuck
        out = self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(out["cancel"], "failed: LinkExistsError")
        self.assertFalse(out["ok"])

    def test_the_hr_manager_is_refused_and_testifield_hr_submits_then_the_draft_is_cancelled(self):
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        out = self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual((out["hr_manager_submit"], out["testifield_hr_submit"], out["ok"]), ("refused", "submitted", True))
        self.assertEqual(self.submitted_by, ["tf-sandbox-hr-manager@erp.internal", self.sc.hr.HR_USER])
        self.assertEqual(self.cancelled, ["GRA-1"], "the sandbox is left as it was: cancelled, never deleted")
        self.assertEqual(out["cancel"], "cancelled")
        self.assertEqual(self.f.session.user, "Administrator")

    def test_an_hr_manager_submit_that_goes_through_fails_the_check_and_is_rolled_back(self):
        self.hr_manager_submit(refused=False)
        self.bridge_submit(docstatus=1)
        out = self.sc.gratuity_submit_check(sandbox=1)
        self.assertEqual(out["hr_manager_submit"], "NOT REFUSED")
        self.assertFalse(out["ok"])
        i = self.f.log.index(("user", "tf-sandbox-hr-manager@erp.internal"))
        self.assertIn(("rollback",), self.f.log[i:], "whatever the HR Manager did is undone")

    def test_a_bridge_submit_that_is_refused_fails_the_check_and_says_why(self):
        self.hr_manager_submit(refused=True)
        def refused(*a):
            raise Exception("Gratuity GRA-1 is not the one that was approved (amount changed)")
        self.sc.hr.submit_gratuity = refused
        out = self.sc.gratuity_submit_check(sandbox=1)
        self.assertFalse(out["ok"])
        self.assertTrue(out["testifield_hr_submit"].startswith("not submitted: Exception"), out)
        self.assertEqual(self.cancelled, [], "nothing submitted, nothing to cancel")
        self.assertEqual(self.f.session.user, "Administrator")

    def test_the_output_names_no_person_and_no_amount(self):
        self.hr_manager_submit(refused=True)
        self.bridge_submit(docstatus=1)
        out = self.sc.gratuity_submit_check(sandbox=1)
        text = repr(out)
        self.assertNotIn("51923", text)
        self.assertNotIn("EMP-9", text)


@unittest.skipIf(REAL, "runs without a site")
class OwnDocumentsOnly(unittest.TestCase):
    """The cancel and the box-up clean-up touch only the check's own records (#226)."""
    def setUp(self):
        self.f = _stub()
        sys.modules.pop("testifield_bridge.sandbox_check", None)
        self.sc = importlib.import_module("testifield_bridge.sandbox_check")
        self.cancelled = []
        test = self

        class Doc(types.SimpleNamespace):
            def cancel(self):
                test.cancelled.append(self.name)
        self.Doc = Doc

    def doc(self, **kw):
        base = dict(name="GRA-1", tf_ref=self.sc.TF_REF_PREFIX + "abc", tf_user=self.sc.TF_USER,
                    company=self.sc.COMPANY, flags=types.SimpleNamespace())
        base.update(kw)
        d = self.Doc(**base)
        self.f.get_doc = lambda dt, name: d
        return d

    def test_tf_sandbox_is_read_as_an_integer(self):
        # only the integer 1, which set-config -p writes; a text "1" is a hand edit and refused (PR 268 second review)
        for value, sandbox in ((1, True), ("1", False), (" 1 ", False), ("01", False), ("+1", False), ("\uff11", False),
                               (True, False), (1.0, False), (0, False), ("0", False),
                               ("yes", False), (None, False), (2, False), (1.5, False)):
            self.f.conf = {} if value is None else {"tf_sandbox": value}
            self.assertEqual(self.sc._is_sandbox(), sandbox, value)

    def test_the_cancel_cancels_the_check_own_gratuity(self):
        self.doc()
        self.sc._cancel("GRA-1")
        self.assertEqual(self.cancelled, ["GRA-1"])

    def test_the_cancel_refuses_on_a_site_that_is_not_a_sandbox_even_the_check_own(self):
        # it re-checks the site's own config, not only its callers (#231)
        for conf in ({}, {"tf_sandbox": 0}):
            self.f.conf = conf
            self.doc()
            with self.assertRaisesRegex(Exception, "not a sandbox"):
                self.sc._cancel("GRA-1")
        self.assertEqual(self.cancelled, [])

    def test_the_cancel_refuses_a_gratuity_that_is_not_the_check_own(self):
        for kw in ({"tf_user": "asha"}, {"company": "Some Client Ltd"}, {"tf_ref": "gr:1"}, {"tf_ref": None}):
            self.cancelled.clear()
            self.doc(**kw)
            with self.assertRaisesRegex(Exception, "not the check's own"):
                self.sc._cancel("GRA-1")
            self.assertEqual(self.cancelled, [], kw)

    def test_disable_test_user_does_nothing_on_a_site_that_is_not_a_sandbox(self):
        # a public entry point: gated like the check itself (PR 230 review)
        seen = []
        self.sc._disable = lambda user: seen.append(user)
        for conf in ({}, {"tf_sandbox": 0}):
            self.f.conf = conf
            self.sc.disable_test_user()
        self.assertEqual(seen, [])

    def test_disable_test_user_disables_the_check_user_and_commits(self):
        seen = []
        self.sc._disable = lambda user: seen.append(user)
        self.sc.disable_test_user()
        self.assertEqual(seen, [self.sc.HR_MANAGER])
        self.assertIn(("commit",), self.f.log)


@unittest.skipIf(REAL, "runs without a site")
class AttendanceLeaveCheck(unittest.TestCase):
    """testifield#444: the four behaviours, recorded; only on a sandbox; everything it made cancelled."""

    def setUp(self):
        self.f = _stub()
        self.f.db.get_single_value = lambda dt, field: "Leave"
        for m in ("testifield_bridge.sandbox_check", "testifield_bridge.hr"):
            sys.modules.pop(m, None)
        self.sc = importlib.import_module("testifield_bridge.sandbox_check")
        self.undone = []
        self.sc._leave_fixtures = lambda: {"today": "2026-12-17", "employee": "HR-EMP-1", "inactive": "HR-EMP-2",
                                           "company": "C", "day": "d", "leave_day": "l", "future": "f", "before": "b"}
        self.sc._leftovers = lambda fx: [("Attendance", "ATT-OLD")]
        self.sc._undo = lambda made: (self.undone.append(list(made)), 0)[1]
        V = self.f.ValidationError

        def refuse(*a):
            raise V("no")
        self.draft_over_present = self.sc._draft_over_present
        self.sc._draft_over_present = lambda fx, made: (made.append(("Attendance", "ATT-1")), refuse())[1]
        self.sc._on_leave_on_submit = lambda fx, made: (made.append(("Leave Application", "LA-1")), "made")[1]

        def attendance(emp, day, fx, made):
            if emp == "HR-EMP-2" or day == "b":
                refuse()
            made.append(("Attendance", "ATT-F"))
            return "accepted"
        self.sc._attendance = attendance

    def test_only_on_a_sandbox(self):
        for s in (0, None, "0"):
            with self.assertRaisesRegex(Exception, "sandbox only"):
                self.sc.attendance_leave_check(sandbox=s)
        self.f.conf = {}
        with self.assertRaisesRegex(Exception, "tf_sandbox"):
            self.sc.attendance_leave_check(sandbox=1)
        self.f.conf, self.f.companies = {"tf_sandbox": 1}, ["INOV IT Solutions Pvt Ltd", "Client"]
        with self.assertRaisesRegex(Exception, "Client"):
            self.sc.attendance_leave_check(sandbox=1)
        self.assertEqual(self.undone, [])

    def test_records_each_behaviour_and_ok(self):
        out = self.sc.attendance_leave_check(sandbox=1)
        self.assertEqual(out, {"payroll_based_on": "Leave", "leave_draft_over_present": "refused", "on_leave_made_on_submit": "made",
                               "attendance_future_date": "accepted", "attendance_inactive_employee": "refused",
                               "attendance_before_joining": "refused", "run_on": "2026-12-17", "left_behind": 0, "ok": True})

    def test_a_document_it_could_not_cancel_is_counted_and_fails_ok(self):
        self.sc._undo = lambda made: 1 if made and made[0] == ("Attendance", "ATT-1") else 0
        out = self.sc.attendance_leave_check(sandbox=1)
        self.assertEqual((out["left_behind"], out["ok"]), (1, False))

    def test_leftovers_first_then_everything_it_made_is_cancelled(self):
        self.sc.attendance_leave_check(sandbox=1)
        self.assertEqual(self.undone[0], [("Attendance", "ATT-OLD")])
        self.assertEqual(self.undone[1], [("Attendance", "ATT-1"), ("Leave Application", "LA-1"), ("Attendance", "ATT-F")])

    def test_a_behaviour_other_than_the_spec_fails_ok_and_says_what_happened(self):
        self.sc._draft_over_present = lambda fx, made: "ACCEPTED"
        self.sc._on_leave_on_submit = lambda fx, made: (_ for _ in ()).throw(KeyError("x"))
        out = self.sc.attendance_leave_check(sandbox=1)
        self.assertEqual((out["leave_draft_over_present"], out["on_leave_made_on_submit"], out["ok"]), ("ACCEPTED", "error: KeyError", False))

    # testifield#484 (PR 458 code review): a refused setup Attendance is no refusal of the leave
    def test_a_failed_setup_attendance_is_an_error_never_the_leaves_refusal(self):
        self.sc._draft_over_present = self.draft_over_present
        self.sc._attendance = lambda emp, day, fx, made, status="Present": (_ for _ in ()).throw(self.f.ValidationError("joined later"))
        self.sc._leave = lambda *a: self.fail("the leave is never tried when its setup failed")
        out = self.sc.attendance_leave_check(sandbox=1)
        self.assertEqual(out["leave_draft_over_present"], "error: setup ValidationError")
        self.assertFalse(out["ok"])

    def test_the_output_names_no_person(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.sc.attendance_leave_check(sandbox=1)
        self.assertNotIn("HR-EMP", buf.getvalue())



@unittest.skipIf(REAL, "runs without a site")
class BridgeGuardsCheck(unittest.TestCase):
    """testifield#584: the 0.1.33 and 0.1.34 guards on the site's own ERPNext; only on a sandbox; nothing kept."""

    def setUp(self):
        self.f = _stub()
        for m in ("testifield_bridge.sandbox_check", "testifield_bridge.hr", "testifield_bridge.attendance",
                  "testifield_bridge.leave", "testifield_bridge.api"):
            sys.modules.pop(m, None)
        self.sc = importlib.import_module("testifield_bridge.sandbox_check")
        self.att = importlib.import_module("testifield_bridge.attendance")
        sc, P = self.sc, self.att.PaidPeriodError
        sc._guards_fixtures = lambda: {"today": "2026-12-20", "employee": "HR-EMP-9", "company": "C", "start": "2026-11-01",
                                       "day": "2026-11-10", "leave_day": "2026-11-11"}
        sc._draft_slip = lambda fx: self.f.log.append(("slip",))
        sc._paid_slip = lambda fx: (self.f.log.append(("paid_slip as", self.f.session.user)), "Sal Slip/HR-EMP-9/00001")[1]
        def refuse(*a):
            raise P("covered")
        sc._hr_attendance = lambda fx: (self.f.log.append(("attendance as", self.f.session.user)), refuse())[1]
        sc._hr_leave = lambda fx: refuse()
        sc._two_journals = lambda: "saved"
        sc._not_unique = lambda: []
        sc._unconditioned = lambda: []

    def test_only_on_a_sandbox(self):
        for v in (0, None, "0"):
            with self.assertRaisesRegex(Exception, "sandbox only"):
                self.sc.bridge_guards_check(sandbox=v)

    def test_records_each_guard_and_ok_and_rolls_everything_back(self):
        out = self.sc.bridge_guards_check(sandbox=1)
        self.assertEqual(out, {"paid_slip_names_the_slip": "named", "attendance_on_paid_day": "refused",
                               "leave_over_paid_day": "refused", "desk_journals_without_tf_ref": "saved",
                               "tf_ref_not_unique": [], "webhooks_without_condition": [], "run_on": "2026-12-20", "ok": True})
        self.assertIn(("paid_slip as", "testifield-hr@erp.internal"), self.f.log)
        self.assertIn(("attendance as", "testifield-hr@erp.internal"), self.f.log)
        log = self.f.log
        self.assertEqual(log[-1], ("rollback",), "everything after the test Employee is rolled back")
        self.assertEqual([x for x in log if x == ("commit",)], [("commit",)], "one commit: the fixtures, before anything is made")
        self.assertLess(log.index(("commit",)), log.index(("slip",)))
        self.assertEqual(self.f.session.user, "Administrator")

    def test_only_the_bridges_own_refusal_counts_another_validation_is_an_error(self):
        self.sc._hr_attendance = lambda fx: (_ for _ in ()).throw(self.f.ValidationError("joined later"))
        self.sc._hr_leave = lambda fx: "accepted"
        out = self.sc.bridge_guards_check(sandbox=1)
        self.assertEqual((out["attendance_on_paid_day"], out["leave_over_paid_day"], out["ok"]),
                         ("error: ValidationError", "accepted", False))

    def test_a_missing_index_or_condition_fails_ok_and_is_named_by_doctype(self):
        self.sc._not_unique = lambda: ["Journal Entry"]
        self.sc._unconditioned = lambda: ["Sales Invoice"]
        out = self.sc.bridge_guards_check(sandbox=1)
        self.assertEqual((out["tf_ref_not_unique"], out["webhooks_without_condition"], out["ok"]), (["Journal Entry"], ["Sales Invoice"], False))

    def test_a_failure_part_way_still_rolls_back_as_administrator(self):
        self.sc._draft_slip = lambda fx: (_ for _ in ()).throw(RuntimeError("no slip"))
        with self.assertRaises(RuntimeError):
            self.sc.bridge_guards_check(sandbox=1)
        self.assertEqual(self.f.log[-1], ("rollback",))
        self.assertEqual(self.f.session.user, "Administrator")

    def test_the_output_names_no_person(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.sc.bridge_guards_check(sandbox=1)
        self.assertNotIn("HR-EMP", buf.getvalue())
        self.assertNotIn("Sal Slip", buf.getvalue())

    def test_the_index_and_webhook_reads(self):
        sc = importlib.import_module("testifield_bridge.sandbox_check")
        importlib.reload(sc)
        api = importlib.import_module("testifield_bridge.api")
        # Project: tf_ref alone; Stock Entry: a unique index that merely includes tf_ref (not its own); the rest: none
        idx = {"Project": [{"Key_name": "tf_ref", "Column_name": "tf_ref"}],
               "Stock Entry": [{"Key_name": "pair", "Column_name": "tf_ref"}, {"Key_name": "pair", "Column_name": "name"}]}
        self.f.db.sql = lambda q, as_dict=False: idx.get(q.split("`tab", 1)[1].split("`", 1)[0], [])
        self.assertEqual(sorted(sc._not_unique()), sorted(set(api.TF_DOCTYPES) - {"Project"}))
        ok = lambda dt, ev="on_submit", en=1, c="doc.tf_ref": {"webhook_doctype": dt, "webhook_docevent": ev, "enabled": en, "condition": c}
        hooks = [ok("Sales Invoice"), ok("Sales Invoice", "on_cancel"),
                 ok("Purchase Order"), ok("Purchase Order", "after_insert", c=""),          # another event without it
                 ok("Purchase Invoice", en=0),                                              # only a disabled one
                 ok("Payment Entry"), ok("Stock Entry"), ok("Purchase Receipt", "on_cancel")]   # no submit hook
        self.f.get_all = lambda dt, **k: hooks if dt == "Webhook" else []
        self.assertEqual(sc._unconditioned(), ["Purchase Order", "Purchase Invoice", "Purchase Receipt"])


if __name__ == "__main__":
    unittest.main()
