"""Recruitment's bridge parts (testifield#257), without a site: Job Applicants named
by series, and dename_applicant clearing exactly the listed fields.

    python3 -B -m unittest testifield_bridge.test_recruitment
"""
import importlib, sys, types, unittest


class _Throw(Exception):
    pass


def _stub(today="2026-12-10"):
    f = types.ModuleType("frappe")
    f.PermissionError = type("PermissionError", (_Throw,), {})
    f.ValidationError = type("ValidationError", (_Throw,), {})
    f._ = lambda s: s
    f.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) else (lambda fn: fn))
    def throw(msg, exc=None):
        raise (exc or _Throw)(msg)
    f.throw = throw
    f.session = types.SimpleNamespace(user="testifield-hr@erp.internal")
    store = types.SimpleNamespace(docs={}, comments=[], commits=0, unreadable=set(), employees_from={})
    f.store = store

    store.locked = []
    def get_value(dt, name, fields=None, as_dict=False, for_update=False):
        if for_update:
            store.locked.append((dt, name))
        if dt == "Employee":
            return store.employees_from.get(name.get("job_applicant"))
        d = store.docs.get((dt, name))
        if d is None:
            return None
        if isinstance(fields, str):
            return d.get(fields)
        return types.SimpleNamespace(**{k: d.get(k) for k in fields}) if as_dict else [d.get(k) for k in fields]

    def set_value(dt, name, values, update_modified=True):
        store.docs[(dt, name)].update(values)
        store.docs[(dt, name)]["_set"] = store.docs[(dt, name)].get("_set", 0) + 1

    def exists(dt, filters):
        if dt == "Employee":
            return filters.get("job_applicant") in store.employees_from
        return (dt, filters) in store.docs

    def commit():
        store.commits += 1
    store.rollbacks = 0
    def rollback():
        store.rollbacks += 1
        for k, v in store.snapshot.items():
            store.docs[k] = dict(v)
        store.comments[:] = store.comments_at
    def snap():
        store.snapshot = {k: dict(v) for k, v in store.docs.items()}
        store.comments_at = list(store.comments)
    store.snap = snap
    f.db = types.SimpleNamespace(get_value=get_value, set_value=set_value, exists=exists, commit=commit, rollback=rollback)

    def get_all(dt, filters=None, pluck=None, **k):
        out = []
        for (t, n), d in store.docs.items():
            if t != dt:
                continue
            if dt == "File":
                if d["attached_to_doctype"] in filters["attached_to_doctype"][1] and d["attached_to_name"] in filters["attached_to_name"][1]:
                    out.append(n)
            elif dt == "Communication":
                if d["reference_doctype"] in filters["reference_doctype"][1] and d["reference_name"] in filters["reference_name"][1]:
                    out.append(n)
            elif dt == "Version":
                if d["ref_doctype"] in filters["ref_doctype"][1] and d["docname"] in filters["docname"][1]:
                    out.append(n)
            elif all(d.get(key) == val for key, val in (filters or {}).items()):
                out.append(n)
        return out
    f.get_all = get_all

    class Doc:
        def __init__(self, dt, name):
            self.doctype, self.name = dt, name
        def add_comment(self, kind, text):
            store.comments.append((self.doctype, self.name, kind, text))
    f.get_doc = lambda dt, name: Doc(dt, name)
    store.no_field = set()
    f.get_meta = lambda dt: types.SimpleNamespace(has_field=lambda fn: (dt, fn) not in store.no_field)
    f.has_permission = lambda dt, ptype, doc=None, user=None: doc not in store.unreadable

    utils = types.ModuleType("frappe.utils")
    utils.today = lambda: today
    utils.getdate = lambda v: v if not isinstance(v, str) else __import__("datetime").date.fromisoformat(v)
    naming = types.ModuleType("frappe.model.naming")
    naming.made = []
    def make_autoname(series, doc=None):
        naming.made.append(series)
        return "HR-APP-2026-00001"
    naming.make_autoname = make_autoname
    model = types.ModuleType("frappe.model")
    sys.modules.update({"frappe": f, "frappe.utils": utils, "frappe.model": model, "frappe.model.naming": naming})
    return f, store, naming


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False

APP = "HR-APP-2026-00007"
PERSONAL = {"applicant_name": "Ramesh Kumar", "email_id": "ramesh@example.invalid", "phone_number": "9000000001",
            "cover_letter": "I am Ramesh", "resume_attachment": "/private/files/ramesh-cv.pdf",
            "resume_link": "https://example.invalid/ramesh", "notes": "met at site"}
KEPT = {"job_title": "OPEN-1", "source": "Walk In", "status": "Rejected", "designation": "Lineman",
        "country": "India", "applicant_rating": 0.6, "lower_range": 18000, "upper_range": 22000}


@unittest.skipIf(REAL, "runs without a site")
class Recruitment(unittest.TestCase):
    def setUp(self):
        self.f, self.store, self.naming = _stub()
        import testifield_bridge
        for m in ("recruitment", "hr"):
            sys.modules.pop("testifield_bridge." + m, None)
            if hasattr(testifield_bridge, m):
                delattr(testifield_bridge, m)      # bound to an earlier test's stand-in
        self.r = importlib.import_module("testifield_bridge.recruitment")
        d = self.store.docs
        d[("Job Applicant", APP)] = {"tf_ref": "hire:1:app:7", "tf_retain_until": "2026-12-01", "employee_referral": "HR-REF-0003", **PERSONAL, **KEPT}
        d[("Employee Referral", "HR-REF-0003")] = {"first_name": "Ramesh", "last_name": "Kumar", "full_name": "Ramesh Kumar",
                                                  "contact_no": "9000000001", "email": "ramesh@example.invalid", "current_employer": "ABC Ltd",
                                                  "current_job_title": "Fitter", "resume": "/private/files/r.pdf", "resume_link": "x",
                                                  "work_references": "refs", "qualification_reason": "good", "referrer": "EMP-1", "status": "Accepted"}
        d[("Interview", "HR-INT-2026-0001")] = {"job_applicant": APP, "interview_summary": "Ramesh did well", "resume_link": "x", "average_rating": 0.8}
        d[("Interview Feedback", "HR-INT-FEED-0001")] = {"job_applicant": APP, "feedback": "Ramesh was late", "average_rating": 0.6, "result": "Cleared"}
        d[("Job Offer", "HR-OFF-2026-00001")] = {"job_applicant": APP, "applicant_name": "Ramesh Kumar", "applicant_email": "ramesh@example.invalid", "status": "Rejected"}
        d[("Job Offer", "HR-OFF-2026-00002")] = {"job_applicant": "HR-APP-2026-00099", "applicant_name": "Someone Else", "applicant_email": "else@example.invalid"}
        d[("File", "f1")] = {"attached_to_doctype": "Job Applicant", "attached_to_name": APP}
        d[("File", "f2")] = {"attached_to_doctype": "Employee Referral", "attached_to_name": "HR-REF-0003"}
        d[("Version", "v1")] = {"ref_doctype": "Interview", "docname": "HR-INT-2026-0001"}
        d[("Version", "v2")] = {"ref_doctype": "Job Applicant", "docname": APP}
        d[("Communication", "c1")] = {"reference_doctype": "Job Applicant", "reference_name": APP}
        d[("Communication", "c2")] = {"reference_doctype": "Job Applicant", "reference_name": "HR-APP-2026-00099"}

    def dename(self, **kw):
        args = dict(job_applicant=APP, tf_ref="hire:1:app:7", tf_user="asha", retain_until="2026-12-01")
        args.update(kw)
        return self.r.dename_applicant(**args)

    def test_a_job_applicant_is_named_by_series_never_by_email(self):
        cls = self.r.JobApplicant
        doc = cls.__new__(cls)
        doc.email_id = "ramesh@example.invalid"
        doc.autoname()
        self.assertEqual(doc.name, "HR-APP-2026-00001")
        self.assertEqual(self.naming.made, ["HR-APP-.YYYY.-.#####"])

    def test_the_override_is_registered_for_job_applicant(self):
        hooks = importlib.import_module("testifield_bridge.hooks")
        self.assertEqual(hooks.override_doctype_class, {"Job Applicant": "testifield_bridge.recruitment.JobApplicant"})

    def test_dename_clears_exactly_the_listed_fields_and_keeps_the_fact_of_the_application(self):
        out = self.dename()
        app = self.store.docs[("Job Applicant", APP)]
        self.assertEqual(app["applicant_name"], "(de-named)")
        for k in ("email_id", "phone_number", "cover_letter", "resume_attachment", "resume_link", "notes"):
            self.assertFalse(app[k], k)
        for k, v in KEPT.items():
            self.assertEqual(app[k], v, k)
        ref = self.store.docs[("Employee Referral", "HR-REF-0003")]
        self.assertEqual((ref["first_name"], ref["full_name"]), ("(de-named)", "(de-named)"))
        for k in ("last_name", "contact_no", "email", "current_employer", "current_job_title", "resume", "resume_link", "work_references", "qualification_reason"):
            self.assertFalse(ref[k], k)
        self.assertEqual((ref["referrer"], ref["status"]), ("EMP-1", "Accepted"))
        interview = self.store.docs[("Interview", "HR-INT-2026-0001")]
        self.assertEqual((interview["interview_summary"], interview["resume_link"], interview["average_rating"]), (None, None, 0.8))
        fb = self.store.docs[("Interview Feedback", "HR-INT-FEED-0001")]
        self.assertEqual((fb["feedback"], fb["average_rating"], fb["result"]), (None, 0.6, "Cleared"))
        offer = self.store.docs[("Job Offer", "HR-OFF-2026-00001")]
        self.assertEqual((offer["applicant_name"], offer["applicant_email"], offer["status"]), ("(de-named)", None, "Rejected"))
        other = self.store.docs[("Job Offer", "HR-OFF-2026-00002")]
        self.assertEqual(other["applicant_name"], "Someone Else", "another applicant's offer is untouched")
        self.assertEqual(out, {"Job Applicant": 1, "Employee Referral": 1, "Interview": 1, "Interview Feedback": 1,
                               "Job Offer": 1, "files_kept": 2, "versions_kept": 2, "communications_kept": 1})

    def test_dename_returns_and_records_no_personal_value(self):
        out = self.dename()
        text = repr(out) + repr(self.store.comments)
        for v in ("Ramesh", "ramesh@", "9000000001", "ABC Ltd"):
            self.assertNotIn(v, text)
        self.assertEqual(len(self.store.comments), 5)
        self.assertTrue(all(c[2] == "Info" and c[3] == "de-named (retention) on 2026-12-10 by asha" for c in self.store.comments))

    def test_running_it_twice_changes_nothing_the_second_time(self):
        self.dename()
        before = (len(self.store.comments), {k: dict(v) for k, v in self.store.docs.items()})
        out = self.dename()
        self.assertEqual((len(self.store.comments), {k: dict(v) for k, v in self.store.docs.items()}), before)
        self.assertEqual({k: v for k, v in out.items() if not k.endswith("_kept")},
                         {"Job Applicant": 0, "Employee Referral": 0, "Interview": 0, "Interview Feedback": 0, "Job Offer": 0})

    def test_dename_refuses_before_the_retention_date_and_without_one(self):
        for until, why in (("2026-12-10", "retention"), ("2027-01-01", "retention"), (None, "no retention date")):
            self.store.docs[("Job Applicant", APP)]["tf_retain_until"] = until
            with self.assertRaisesRegex(_Throw, why):
                self.dename(retain_until=until or "2026-12-01")
        self.assertEqual(self.store.docs[("Job Applicant", APP)]["applicant_name"], "Ramesh Kumar")

    def test_dename_refuses_a_wrong_tf_ref_a_caller_that_is_not_testifield_hr_and_bad_arguments(self):
        with self.assertRaisesRegex(_Throw, "does not carry"):
            self.dename(tf_ref="hire:9")
        self.f.session.user = "Administrator"
        with self.assertRaises(self.f.PermissionError):
            self.dename()
        self.f.session.user = "testifield-hr@erp.internal"
        for bad in ({"job_applicant": ["like", "%"]}, {"tf_ref": ""}, {"tf_user": None}):
            with self.assertRaises(_Throw):
                self.dename(**bad)
        self.assertEqual(self.store.comments, [])

    def test_dename_refuses_a_retention_date_testifield_did_not_set(self):
        # tf_retain_until is writable by any HR role through the API: an earlier date set on
        # the site must not let an erasure through (PR 269 review)
        self.store.docs[("Job Applicant", APP)]["tf_retain_until"] = "2026-11-01"
        with self.assertRaisesRegex(_Throw, "not the retention date"):
            self.dename(retain_until="2027-06-01")
        for bad in (None, "", ["2026-12-01"], "not-a-date"):
            with self.assertRaises(Exception):
                self.dename(retain_until=bad)
        self.assertEqual(self.store.docs[("Job Applicant", APP)]["applicant_name"], "Ramesh Kumar")
        self.assertEqual(self.store.comments, [])

    def test_dename_refuses_a_tf_user_that_is_long_or_carries_markup_or_control_characters(self):
        for bad in ("a" * 141, "<b>asha</b>", "asha>", "asha\n", "asha\x00", "asha\x7f"):
            with self.assertRaisesRegex(_Throw, "tf_user"):
                self.dename(tf_user=bad)
        self.assertEqual(self.store.comments, [])
        self.assertEqual(self.dename(tf_user="a" * 140)["Job Applicant"], 1)

    def test_dename_locks_the_applicant_and_checks_joined_after_the_other_checks(self):
        # the Job Applicant row is read for update, and the joined check is the last before the
        # first write, so an Employee made meanwhile is seen (PR 269 review)
        calls = []
        real_get, real_has = self.f.db.get_value, self.f.has_permission
        self.f.db.get_value = lambda dt, *a, **k: ((calls.append("joined") if dt == "Employee" else None), real_get(dt, *a, **k))[1]
        self.f.has_permission = lambda *a, **k: (calls.append("readable"), real_has(*a, **k))[1]
        self.dename()
        self.assertIn(("Job Applicant", APP), self.store.locked)
        self.assertEqual(calls[-2:], ["joined", "joined"])          # before the first write, and before the commit
        self.assertNotIn("joined", calls[:-2])

    def test_dename_refuses_an_applicant_still_named_by_email(self):
        # made before 0.1.18: the email is the record's key and every link to it, so clearing
        # email_id would report a de-naming that left the email in place (PR 269 review)
        old = "ramesh@example.invalid"
        self.store.docs[("Job Applicant", old)] = dict(self.store.docs[("Job Applicant", APP)])
        for name in (old, "HR-APP-26-00007", "HR-APP-2026-0007", "HR-APP-2026-00007x"):
            with self.assertRaisesRegex(_Throw, "not named by series"):
                self.dename(job_applicant=name)
        self.assertEqual(self.store.docs[("Job Applicant", old)]["applicant_name"], "Ramesh Kumar")
        self.assertEqual(self.store.comments, [])

    def test_an_employee_made_during_the_writes_rolls_the_whole_call_back(self):
        # the lock is on the Job Applicant only: the joined check runs again before the commit,
        # and an Employee seen then undoes every write (PR 269 review)
        self.store.snap()
        real_set = self.f.db.set_value
        def set_and_join(dt, name, values, update_modified=True):
            real_set(dt, name, values, update_modified)
            self.store.employees_from[APP] = "EMP-9"
        self.f.db.set_value = set_and_join
        with self.assertRaisesRegex(_Throw, "joined"):
            self.dename()
        self.assertEqual(self.store.rollbacks, 1)
        self.assertEqual(self.store.commits, 0)
        self.assertEqual(self.store.docs[("Job Applicant", APP)]["applicant_name"], "Ramesh Kumar")

    def test_the_joined_checks_are_locking_reads(self):
        # a plain read sees the transaction's snapshot (REPEATABLE READ), not an Employee
        # committed since; a locking read sees the latest row (PR 269 review)
        self.f.db.exists = lambda *a, **k: self.fail("the joined check must not be a plain read")
        self.dename()
        self.assertEqual([x for x in self.store.locked if x[0] == "Employee"],
                         [("Employee", {"job_applicant": APP})] * 2)

    def test_a_failure_part_way_through_the_writes_rolls_them_all_back(self):
        # outside a web request (bench execute) nothing else would roll them back (PR 269 review)
        self.store.snap()
        real_set, n = self.f.db.set_value, []
        def fail_on_third(dt, name, values, update_modified=True):
            n.append(1)
            if len(n) == 3:
                raise RuntimeError("disk full")
            real_set(dt, name, values, update_modified)
        self.f.db.set_value = fail_on_third
        with self.assertRaises(RuntimeError):
            self.dename()
        self.assertEqual(self.store.rollbacks, 1)
        self.assertEqual(self.store.commits, 0)
        self.assertEqual(self.store.docs[("Job Applicant", APP)]["applicant_name"], "Ramesh Kumar")

    def test_dename_refuses_an_applicant_who_joined(self):
        self.store.employees_from[APP] = "EMP-9"
        with self.assertRaisesRegex(_Throw, "joined"):
            self.dename()

    def test_dename_refuses_when_it_cannot_tell_whether_the_applicant_joined(self):
        # no job_applicant field on Employee: fail closed, never skip the check (PR 269 review)
        self.store.no_field.add(("Employee", "job_applicant"))
        with self.assertRaisesRegex(_Throw, "cannot tell whether"):
            self.dename()
        self.assertEqual(self.store.docs[("Job Applicant", APP)]["applicant_name"], "Ramesh Kumar")

    def test_dename_refuses_the_whole_call_when_any_linked_document_is_not_readable(self):
        # every document it writes is checked first, not only the applicant (PR 269 review)
        for name in ("HR-REF-0003", "HR-INT-2026-0001", "HR-INT-FEED-0001", "HR-OFF-2026-00001"):
            self.setUp()
            self.store.unreadable.add(name)
            with self.assertRaises(self.f.PermissionError):
                self.dename()
            self.assertEqual(self.store.docs[("Job Applicant", APP)]["applicant_name"], "Ramesh Kumar", name)
            self.assertEqual(self.store.comments, [], name)

    def test_a_missing_frappe_hr_class_is_not_hidden_where_frappe_hr_is_installed(self):
        # falling back to a bare class there would break every Job Applicant save (PR 269 review)
        def missing(name, *a, **k):
            raise ImportError("moved")
        self.assertIs(self.r._base(importer=missing, installed=lambda: False), object)
        with self.assertRaises(ImportError):
            self.r._base(importer=missing, installed=lambda: True)

    def test_dename_refuses_an_applicant_testifield_hr_may_not_read(self):
        self.store.unreadable.add(APP)
        with self.assertRaises(self.f.PermissionError):
            self.dename()

    def test_job_applicant_carries_a_retention_date_field_and_offer_and_interview_carry_none(self):
        hr = importlib.import_module("testifield_bridge.hr")
        (f,) = hr.extra_fields("Job Applicant")
        self.assertEqual((f["fieldname"], f["fieldtype"], f["read_only"]), ("tf_retain_until", "Date", 1))
        for dt in ("Job Offer", "Interview"):
            self.assertEqual(hr.extra_fields(dt), [])

    def test_the_cv_files_are_kept_until_ashish_decides(self):
        out = self.dename()
        self.assertIn(("File", "f1"), self.store.docs)
        self.assertIn(("File", "f2"), self.store.docs)
        self.assertEqual(out["files_kept"], 2)


if __name__ == "__main__":
    unittest.main()
