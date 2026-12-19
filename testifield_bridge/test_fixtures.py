"""The HR fixtures loader (testifield#400), without a site: matched on tf_ref, renamed on a label change,
links through tf_ref, plain text, nothing deleted, a second load changes nothing, refusals write nothing.

    python3 -B -m unittest testifield_bridge.test_fixtures
"""
import copy, importlib, sys, types, unittest


class _Throw(Exception):
    pass


NAMING = {"Leave Type": "leave_type_name", "Expense Claim Type": "expense_type", "Salary Component": "salary_component",
          "Skill": "skill_name", "Interview Round": "round_name", "Holiday List": "holiday_list_name"}
SERIES = {"Employee Onboarding Template": "HR-EMP-ONT-", "Employee Separation Template": "HR-EMP-STP-"}


def _stub():
    f = types.ModuleType("frappe")
    f.PermissionError = type("PermissionError", (_Throw,), {})
    f._ = lambda s: s
    def throw(msg, exc=None):
        raise (exc or _Throw)(msg)
    f.throw = throw
    f.session = types.SimpleNamespace(user="Administrator")
    f.get_roles = lambda: ["System Manager"]
    store = types.SimpleNamespace(docs={}, writes=[], fields=None, commits=0, rollbacks=0, series={})
    store.docs[("Company", "Acme Infra")] = {"abbr": "AI"}
    for role in ("HR User", "Stock User", "Projects Manager", "System Manager", "Administrator"):
        store.docs[("Role", role)] = {}
    f.store = store

    def find(dt, name):
        for (t, n) in store.docs:
            if t == dt and n.lower() == str(name).lower():
                return n
        return None
    def get_value(dt, filters, field):
        if isinstance(filters, dict):
            for (t, n), d in store.docs.items():
                if t == dt and all(d.get(k) == v for k, v in filters.items()):
                    return n if field == "name" else d.get(field)
            return None
        n = find(dt, filters)
        return (n if field == "name" else store.docs[(dt, n)].get(field)) if n else None
    def exists(dt, name):
        return (dt == "DocType") or find(dt, name) is not None
    def snapshot():
        store.saved = copy.deepcopy(store.docs)
    def rollback():
        store.rollbacks += 1
        store.docs = copy.deepcopy(store.saved)
    def commit():
        store.commits += 1
        snapshot()
    store.columns = False
    f.db = types.SimpleNamespace(get_value=get_value, exists=exists, commit=commit, rollback=rollback,
                                 has_column=lambda dt, col: store.columns)
    f.get_all = lambda dt, pluck=None: [n for (t, n) in store.docs if t == dt]

    class Doc(dict):
        def __getattr__(self, k):
            return self.get(k)
        def save(self, ignore_permissions=False):
            store.docs[(self["doctype"], self["name"])] = {k: v for k, v in self.items() if k not in ("doctype", "name")}
            store.writes.append(("save", self["doctype"], self["name"]))
        def insert(self, ignore_permissions=False):
            dt = self["doctype"]
            if dt == "Department":
                name = f'{self["department_name"]} - {store.docs[("Company", self["company"])]["abbr"]}'
            elif dt in SERIES:
                store.series[dt] = store.series.get(dt, 0) + 1
                name = f"{SERIES[dt]}{store.series[dt]:05d}"
            elif dt in NAMING:
                name = self[NAMING[dt]]
            else:
                name = self.pop("__newname")
            self.pop("__newname", None)
            if find(dt, name):
                raise _Throw(f"Duplicate {dt} {name}")
            self["name"] = name
            store.docs[(dt, name)] = {k: v for k, v in self.items() if k not in ("doctype", "name")}
            store.writes.append(("insert", dt, name))
    def get_doc(dt, name=None):
        if isinstance(dt, dict):
            return Doc(dt)
        n = find(dt, name)
        return Doc({"doctype": dt, "name": n, **copy.deepcopy(store.docs[(dt, n)])})
    f.get_doc = get_doc
    def rename_doc(dt, old, new, force=False):
        if find(dt, new) and find(dt, new) != old:
            raise _Throw("exists")
        d = store.docs.pop((dt, old))
        if dt in NAMING:
            d[NAMING[dt]] = new
        store.docs[(dt, new)] = d
        # links follow a rename, as Frappe's rename_doc updates them
        for (t, n), doc in store.docs.items():
            if t == "Interview Round":
                if dt == "Interview Type" and doc.get("interview_type") == old:
                    doc["interview_type"] = new
                if dt == "Skill":
                    for s in doc.get("expected_skill_set") or []:
                        if s["skill"] == old:
                            s["skill"] = new
        store.writes.append(("rename", dt, old, new))
    f.rename_doc = rename_doc

    cf = types.ModuleType("frappe.custom.doctype.custom_field.custom_field")
    def create_custom_fields(fields, ignore_validate=False, update=False):
        store.fields = fields
        store.columns = True
    cf.create_custom_fields = create_custom_fields
    for m in ("frappe.custom", "frappe.custom.doctype", "frappe.custom.doctype.custom_field"):
        sys.modules[m] = types.ModuleType(m)
    sys.modules.update({"frappe": f, "frappe.custom.doctype.custom_field.custom_field": cf})
    snapshot()
    return f, store


try:
    import frappe  # noqa: F401
    REAL = True
except ImportError:
    REAL = False

# build.mjs's shape, one or two of each doctype
FIX = [
    {"doctype": "Department", "tf_ref": "hr-pack:department:operations", "department_name": "Operations", "disabled": 0},
    {"doctype": "Department", "tf_ref": "hr-pack:department:old", "department_name": "Old <b>dept</b>", "disabled": 1},
    {"doctype": "Employee Grade", "tf_ref": "hr-pack:grade:g1", "name": "G1"},
    {"doctype": "Leave Type", "tf_ref": "hr-pack:leave:casual", "leave_type_name": "Casual leave", "tf_statutory": 0,
     "is_lwp": 0, "is_earned_leave": 0, "is_compensatory": 0, "max_leaves_allowed": 8},
    {"doctype": "Leave Type", "tf_ref": "hr-pack:leave:earned", "leave_type_name": "Earned leave", "tf_statutory": 1,
     "is_lwp": 0, "is_earned_leave": 1, "is_compensatory": 0, "max_leaves_allowed": 15},
    {"doctype": "Expense Claim Type", "tf_ref": "hr-pack:expense:fuel", "expense_type": "Fuel"},
    {"doctype": "Salary Component", "tf_ref": "hr-pack:component:basic", "salary_component": "Basic", "salary_component_abbr": "B",
     "type": "Earning", "tf_wage": 1, "disabled": 0},
    {"doctype": "Skill", "tf_ref": "hr-pack:skill:experience", "skill_name": "Experience", "description": "Years"},
    {"doctype": "Interview Type", "tf_ref": "hr-pack:kit:tech", "name": "Technician", "description": "Field"},
    {"doctype": "Employee Onboarding Template", "tf_ref": "hr-pack:checklist:pre_joining", "title": "Pre-joining",
     "activities": [{"activity_name": "Photograph", "begin_on": 0, "duration": 1, "required_for_employee_creation": 1,
                     "description": "Owner: hr. Due: 7 days from offer_accepted"},
                    {"activity_name": "Tools", "begin_on": 0, "duration": 1, "required_for_employee_creation": 0,
                     "description": "Owner: stores. Due: day one"}]},
    {"doctype": "Interview Round", "tf_ref": "hr-pack:interview:tech.hr", "round_name": "Technician: HR screen",
     "interview_type": "Technician", "expected_skill_set": [{"skill": "Experience"}]},
]
ROLES = {"hr": "HR User", "stores": "Stock User", "in_charge": "Projects Manager"}
EL = {"frequency": "Monthly", "rounding": "0.5"}


@unittest.skipIf(REAL, "runs without a site")
class Fixtures(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        sys.modules.pop("testifield_bridge.fixtures", None)
        import testifield_bridge
        if hasattr(testifield_bridge, "fixtures"):
            delattr(testifield_bridge, "fixtures")
        self.m = importlib.import_module("testifield_bridge.fixtures")

    def load(self, fix=None, **k):
        a = dict(records=copy.deepcopy(FIX if fix is None else fix), role_map=ROLES, earned_leave=EL)
        a.update(k)
        return self.m.load_fixtures(**a)

    def doc(self, dt, name):
        return self.store.docs[(dt, name)]

    def test_the_fields_tf_ref_unique_and_the_two_checks(self):
        self.load()
        fs = self.store.fields
        # Holiday List's tf_ref is hr.py's (testifield#447), not made here
        self.assertEqual(sorted(fs), sorted(dt for dt in self.m.ORDER if dt != "Holiday List"))
        for dt in fs:
            self.assertEqual(fs[dt][0]["fieldname"], "tf_ref")
            self.assertEqual(fs[dt][0]["unique"], 1)
        self.assertEqual(fs["Leave Type"][1]["fieldname"], "tf_statutory")
        self.assertEqual(fs["Salary Component"][1]["fieldname"], "tf_wage")

    def test_loads_everything_with_the_company_roles_and_earned_leave(self):
        out = self.load()
        self.assertEqual(len(out["made"]), len(FIX))
        self.assertEqual(self.doc("Department", "Operations - AI")["company"], "Acme Infra")
        self.assertEqual(self.doc("Department", "Old dept - AI")["disabled"], 1)          # plain text, disabled
        self.assertEqual(self.doc("Leave Type", "Earned leave")["earned_leave_frequency"], "Monthly")
        acts = self.doc("Employee Onboarding Template", "HR-EMP-ONT-00001")["activities"]
        self.assertEqual([a["role"] for a in acts], ["HR User", "Stock User"])
        self.assertEqual(self.doc("Interview Round", "Technician: HR screen")["interview_type"], "Technician")
        self.assertEqual(self.store.commits, 1)

    def test_a_second_load_changes_nothing(self):
        self.load()
        n = len(self.store.writes)
        out = self.load()
        self.assertEqual(out["changes"], 0)
        self.assertEqual(out["unchanged"], len(FIX))
        self.assertEqual(len(self.store.writes), n)

    def test_matched_on_tf_ref_a_changed_label_renames_and_links_follow(self):
        self.load()
        fix = copy.deepcopy(FIX)
        fix[7]["skill_name"] = "Experience in years"                       # Skill renamed
        fix[8]["name"] = "Field technician"                                 # Interview Type renamed
        fix[10]["interview_type"], fix[10]["expected_skill_set"] = "Field technician", [{"skill": "Experience in years"}]
        fix[0]["department_name"] = "Site operations"                       # Department renamed
        fix[9]["title"] = "Before joining"                                  # a series: changed in place
        out = self.load(fix, apply_changes=True)
        self.assertEqual(sorted((r["tf_ref"], r["from"], r["to"]) for r in out["renamed"]),
                         [("hr-pack:department:operations", "Operations - AI", "Site operations - AI"),
                          ("hr-pack:kit:tech", "Technician", "Field technician"),
                          ("hr-pack:skill:experience", "Experience", "Experience in years")])
        self.assertIn(("Department", "Site operations - AI"), self.store.docs)
        self.assertNotIn(("Department", "Operations - AI"), self.store.docs)
        r = self.doc("Interview Round", "Technician: HR screen")
        self.assertEqual((r["interview_type"], r["expected_skill_set"]), ("Field technician", [{"skill": "Experience in years"}]))
        self.assertEqual(self.doc("Employee Onboarding Template", "HR-EMP-ONT-00001")["title"], "Before joining")
        self.assertEqual(self.load(fix, apply_changes=True)["changes"], 0)

    def test_a_record_the_file_omits_is_left_and_nothing_is_deleted(self):
        self.load()
        before = set(self.store.docs)
        self.load(FIX[:3] + FIX[4:])
        self.assertEqual(set(self.store.docs), before)

    def test_never_matched_on_name(self):
        self.store.docs[("Leave Type", "Casual Leave")] = {"leave_type_name": "Casual Leave"}   # a stock one, no tf_ref
        with self.assertRaisesRegex(_Throw, "Leave Type Casual leave exists and is not the record of hr-pack:leave:casual"):
            self.load()
        self.assertEqual(self.store.writes, [])                               # refused before any write

    def test_earned_leave_settings_are_asked_never_guessed(self):
        for el in (None, {"frequency": "Monthly"}, {"frequency": "Weekly", "rounding": "0.5"}):
            with self.assertRaisesRegex(_Throw, "never guessed"):
                self.load(earned_leave=el)
        self.assertEqual(self.store.writes, [])

    def test_an_unmapped_owner_role_stops_the_load(self):
        with self.assertRaisesRegex(_Throw, "owner role stores is not mapped"):
            self.load(role_map={"hr": "HR User"})
        with self.assertRaisesRegex(_Throw, "owner role hr is not mapped"):
            self.load(role_map={"hr": "No Such Role", "stores": "Stock User"})
        for admin in ("System Manager", "Administrator", "system manager", " ADMINISTRATOR "):
            with self.assertRaisesRegex(_Throw, "may not be mapped"):
                self.load(role_map={"hr": admin, "stores": "Stock User"})
        self.assertEqual(self.store.writes, [])

    def test_html_is_stripped_from_labels_and_descriptions(self):
        fix = copy.deepcopy(FIX)
        fix[7]["description"] = "<script>x()</script>Years <i>worked</i>"
        fix[9]["activities"][0]["activity_name"] = "Photo<img src=x onerror=y>"
        self.load(fix)
        self.assertEqual(self.doc("Skill", "Experience")["description"], "x()Years worked")
        self.assertEqual(self.doc("Employee Onboarding Template", "HR-EMP-ONT-00001")["activities"][0]["activity_name"], "Photo")

    def test_a_malformed_file_is_refused_before_any_write(self):
        for bad in ([], [{"doctype": "User", "tf_ref": "hr-pack:x:y"}], [dict(FIX[0], tf_ref="dept-1")],
                    [FIX[0], FIX[0]], [dict(FIX[5], account="x")],
                    [dict(FIX[10], interview_type="Nobody")]):
            with self.assertRaises(_Throw):
                self.load(bad)
        self.assertEqual(self.store.writes, [])

    def test_a_failure_mid_load_rolls_back(self):
        self.store.docs[("Department", "Operations - AI")] = {"company": "Acme Infra", "department_name": "Operations"}
        with self.assertRaises(_Throw):
            self.load()
        self.assertEqual(self.store.writes, [])

    def test_a_department_of_another_company_is_refused(self):
        self.store.docs[("Company", "Other Co")] = {"abbr": "OC"}
        self.load(company="Acme Infra")
        with self.assertRaisesRegex(_Throw, "another company"):
            self.load(company="Other Co")

    def test_the_company_is_the_sites_only_one_or_named(self):
        self.store.docs[("Company", "Other Co")] = {"abbr": "OC"}
        with self.assertRaisesRegex(_Throw, "2 companies"):
            self.load()

    def test_changes_to_existing_records_are_reported_not_written_unless_asked(self):
        self.load()
        fix = copy.deepcopy(FIX)
        fix[6]["tf_wage"] = 0                                               # Basic no longer counts as wages
        fix[3]["is_lwp"] = 1                                                # casual leave unpaid
        fix[7]["skill_name"] = "Experience in years"                        # a rename
        fix[10]["expected_skill_set"] = [{"skill": "Experience in years"}]
        before = copy.deepcopy(self.store.docs)
        out = self.load(fix)
        self.assertEqual(out["changes"], 0)
        self.assertEqual(self.store.docs, before)
        self.assertEqual(sorted((p["tf_ref"], tuple(p["fields"])) for p in out["pending"]),
                         [("hr-pack:component:basic", ("tf_wage",)), ("hr-pack:leave:casual", ("is_lwp",)),
                          ("hr-pack:skill:experience", ("name", "skill_name"))])
        self.assertEqual([p.get("rename") for p in out["pending"] if p["tf_ref"] == "hr-pack:skill:experience"],
                         [["Experience", "Experience in years"]])
        out = self.load(fix, apply_changes=True)
        self.assertEqual(out["changes"], 3)                                 # the round's link followed the rename
        self.assertEqual(self.doc("Salary Component", "Basic")["tf_wage"], 0)

    def test_a_refusal_in_the_checks_adds_no_field(self):
        self.store.docs[("Leave Type", "Casual Leave")] = {"leave_type_name": "Casual Leave"}
        with self.assertRaises(_Throw):
            self.load()
        self.assertIsNone(self.store.fields)

    def test_the_records_may_come_as_json(self):
        import json
        self.assertEqual(len(self.m.load_fixtures(json.dumps(FIX), role_map=json.dumps(ROLES), earned_leave=json.dumps(EL))["made"]), len(FIX))

    def test_only_a_system_manager(self):
        self.f.session.user, self.f.get_roles = "hr@x", lambda: ["HR User"]
        with self.assertRaises(self.f.PermissionError):
            self.load()


# testifield#447: a Holiday List as build.mjs makes it
HL = {"doctype": "Holiday List", "tf_ref": "hr-pack:holidays:MH:2026", "holiday_list_name": "MH 2026",
      "from_date": "2026-01-01", "to_date": "2026-12-31", "weekly_off": "Sunday",
      "holidays": [{"holiday_date": "2026-01-26", "description": "Republic Day", "weekly_off": 0},
                   {"holiday_date": "2026-01-04", "description": "Weekly off", "weekly_off": 1}]}


@unittest.skipIf(REAL, "runs without a site")
class HolidayLists(unittest.TestCase):
    def setUp(self):
        self.f, self.store = _stub()
        sys.modules.pop("testifield_bridge.fixtures", None)
        import testifield_bridge
        if hasattr(testifield_bridge, "fixtures"):
            delattr(testifield_bridge, "fixtures")
        self.m = importlib.import_module("testifield_bridge.fixtures")
        self.store.columns = True                       # hr.py made Holiday List's tf_ref

    def load(self, fix, **k):
        return self.m.load_fixtures(records=copy.deepcopy(fix), role_map=ROLES, earned_leave=EL, **k)

    def test_made_once_by_tf_ref_named_state_and_year_with_its_rows(self):
        out = self.load([HL])
        self.assertEqual(out["made"], ["hr-pack:holidays:MH:2026"])
        d = self.store.docs[("Holiday List", "MH 2026")]
        self.assertEqual((d["tf_ref"], d["from_date"], d["to_date"], d["weekly_off"]), ("hr-pack:holidays:MH:2026", "2026-01-01", "2026-12-31", "Sunday"))
        self.assertEqual([h["holiday_date"] for h in d["holidays"]], ["2026-01-26", "2026-01-04"])
        out = self.load([HL])
        self.assertEqual((out["changes"], out["unchanged"]), (0, 1), "a second load changes nothing")

    def test_a_correction_or_a_desk_change_is_pending_until_applied(self):
        self.load([HL])
        # changed in Desk since: a holiday added by hand
        self.store.docs[("Holiday List", "MH 2026")]["holidays"].append({"holiday_date": "2026-08-15", "description": "Independence Day", "weekly_off": 0})
        before = copy.deepcopy(self.store.docs)
        out = self.load([HL])
        self.assertEqual(out["pending"], [{"tf_ref": "hr-pack:holidays:MH:2026", "fields": ["holidays"]}])
        self.assertEqual(self.store.docs, before, "nothing written: the Desk change stands")
        # a corrected overlay: written only with the apply flag (Ashish, 18 Dec)
        fix = copy.deepcopy(HL)
        fix["holidays"].append({"holiday_date": "2026-10-02", "description": "Gandhi Jayanti", "weekly_off": 0})
        self.assertEqual(self.load([fix])["changes"], 0)
        out = self.load([fix], apply_changes=True)
        self.assertEqual(out["changed"], ["hr-pack:holidays:MH:2026"])
        self.assertIn("2026-10-02", [h["holiday_date"] for h in self.store.docs[("Holiday List", "MH 2026")]["holidays"]])

    def test_the_row_order_and_a_date_object_from_the_site_are_not_a_change(self):
        import datetime
        self.load([HL])
        d = self.store.docs[("Holiday List", "MH 2026")]
        d["holidays"] = [{"holiday_date": datetime.date(2026, 1, 4), "description": "Weekly off", "weekly_off": 1},
                         {"holiday_date": datetime.date(2026, 1, 26), "description": "Republic Day", "weekly_off": 0}]
        d["from_date"], d["to_date"] = datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)
        self.assertEqual(self.load([HL])["pending"], [])

    def test_a_bad_list_is_refused_before_any_write(self):
        for patch in ({"tf_ref": "hr-pack:holidays:mh:2026"}, {"from_date": "2026-02-01"}, {"weekly_off": "Funday"},
                      {"holidays": [{"holiday_date": "2027-01-01", "description": "x", "weekly_off": 0}]},
                      {"holidays": [{"holiday_date": "2026-01-26", "description": "a", "weekly_off": 0},
                                    {"holiday_date": "2026-01-26", "description": "b", "weekly_off": 0}]},
                      {"holidays": [{"holiday_date": "2026-01-26", "description": "", "weekly_off": 0}]},
                      {"holidays": [{"holiday_date": "2026-01-26", "description": "x", "weekly_off": 2}]},
                      {"holidays": [{"holiday_date": "2026-01-26", "description": "x", "weekly_off": 0, "reason": "r"}]},
                      {"holidays": []},
                      # testifield#484: a name in plain words, as the core's schema; a date in 0-9 digits only
                      *({"holidays": [{"holiday_date": "2026-01-26", "description": bad, "weekly_off": 0}]}
                        for bad in ("<b>Republic Day</b>", " Republic Day", "Republic Day ", "{{ doc.name }}", "Republic\nDay",
                                    "Day=1", "R" * 81, "-Republic Day", None)),
                      {"holidays": [{"holiday_date": "\u0968\u0966\u0968\u096c-\u0966\u0967-\u0968\u096c", "description": "x", "weekly_off": 0}]},
                      {"tf_ref": "hr-pack:holidays:MH:\u0968\u0966\u0968\u096c"}):
            fix = {**copy.deepcopy(HL), **patch}
            with self.assertRaises(_Throw, msg=str(patch)):
                self.load([fix])
            self.assertEqual(self.store.writes, [])

    def test_dates_and_refs_take_0_to_9_only(self):
        m = importlib.import_module("testifield_bridge.fixtures")
        dev = "\u0968\u0966\u0968\u096c"     # 2026 in Devanagari digits, which a bare \\d would take
        self.assertIsNone(m.ISO_DATE.match(f"{dev}-01-26"))
        self.assertIsNone(m.TF_REF.match(f"hr-pack:holidays:MH:{dev}"))
        self.assertIsNotNone(m.ISO_DATE.match("2026-01-26"))
        self.assertIsNotNone(m.TF_REF.match("hr-pack:holidays:MH:2026"))

    def test_a_holiday_name_in_plain_words_of_any_script_is_taken(self):
        fix = copy.deepcopy(HL)
        fix["holidays"] = [{"holiday_date": "2026-01-26", "description": "Ganesh Chaturthi (Day 1)", "weekly_off": 0},
                           {"holiday_date": "2026-11-08", "description": "\u0926\u093f\u0935\u093e\u0932\u0940", "weekly_off": 0},
                           {"holiday_date": "2026-03-04", "description": "Holi", "weekly_off": 0}]
        self.load([fix])
        self.assertNotEqual(self.store.writes, [])

    def test_a_list_of_the_same_name_made_by_hand_is_never_adopted(self):
        self.store.docs[("Holiday List", "MH 2026")] = {"holidays": []}
        with self.assertRaisesRegex(_Throw, "a person links it"):
            self.load([HL])


if __name__ == "__main__":
    unittest.main()
