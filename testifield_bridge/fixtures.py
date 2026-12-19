"""The HR pack's masters on a Frappe HR site (testifield#400; hr handoff of 2 Dec): the fixtures that
ops/erpnext/hr-fixtures/build.mjs makes, loaded the same way every time.

Every record is matched on tf_ref, never on its name. A record the site lacks is made. A record the site
holds is changed (a changed label renames it, frappe.rename_doc, so its links follow) only when the load is
asked to apply changes: these are live pay and leave rules (what counts as wages, whether a leave is paid),
so by default the changes are reported, by tf_ref and field, and nothing on an existing record is written
(PR 423 review). A link is resolved through the tf_ref of the record it names in the same file. Nothing is
deleted: a record the file omits is left as it is, and a row the file marks disabled is disabled where the
doctype has the field. Labels and descriptions are loaded as plain text. The whole file is checked and
planned first: a refusal there writes nothing, not even the custom fields, which are added just before the
first record is written; the records then load in one transaction. Loading the same file twice changes
nothing.
"""
import json
import re

import frappe
from frappe import _

# load order: a record is loaded after every record it links to
ORDER = ["Department", "Employee Grade", "Leave Type", "Expense Claim Type", "Salary Component", "Skill",
         "Interview Type", "Employee Onboarding Template", "Employee Separation Template", "Interview Round",
         "Holiday List"]

# the fields a record of each doctype may carry (build.mjs's output), beyond doctype and tf_ref
ALLOWED = {
    "Department": {"department_name", "disabled"},
    "Employee Grade": {"name"},
    "Leave Type": {"leave_type_name", "tf_statutory", "is_lwp", "is_earned_leave", "is_compensatory", "max_leaves_allowed"},
    "Expense Claim Type": {"expense_type"},
    "Salary Component": {"salary_component", "salary_component_abbr", "type", "tf_wage", "disabled"},
    "Skill": {"skill_name", "description"},
    "Interview Type": {"name", "description"},
    "Employee Onboarding Template": {"title", "activities"},
    "Employee Separation Template": {"title", "activities"},
    "Interview Round": {"round_name", "interview_type", "expected_skill_set"},
    # testifield#447: one per state and year of the company's overlay; its tf_ref field is hr.py's (HR_DOCTYPES)
    "Holiday List": {"holiday_list_name", "from_date", "to_date", "weekly_off", "holidays"},
}
HOLIDAY = {"holiday_date", "description", "weekly_off"}
WEEKDAYS = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"}
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z", re.ASCII)   # \d is 0-9 only, never another script's digits
ACTIVITY = {"activity_name", "begin_on", "duration", "required_for_employee_creation", "description"}

# what names a record: the field its name is taken from; "name" for a name set by the user (Prompt);
# None for a series (the templates), which a label change never renames
NAME_FROM = {"Employee Grade": "name", "Leave Type": "leave_type_name", "Expense Claim Type": "expense_type",
             "Salary Component": "salary_component", "Skill": "skill_name", "Interview Type": "name",
             "Interview Round": "round_name", "Employee Onboarding Template": None, "Employee Separation Template": None,
             "Holiday List": "holiday_list_name"}

TF_REF = re.compile(r"hr-pack:(?:[a-z_]+:[a-z0-9_.]+|holidays:[A-Z]{2}:\d{4})\Z", re.ASCII)
OWNER = re.compile(r"Owner: ([a-z_]+)\.")
FREQUENCIES = {"Monthly", "Quarterly", "Half-Yearly", "Yearly"}
ROUNDINGS = {"", "0.25", "0.5", "1.0"}


def _plain(v):
    """Labels and descriptions as plain text: tags stripped, any < or > left removed."""
    if not isinstance(v, str):
        return v
    return re.sub(r"[<>]", "", re.sub(r"<[^>]*>", "", v)).strip()


def ensure_fixture_fields():
    """tf_ref (unique) on every fixture doctype present, tf_statutory on Leave Type, tf_wage on Salary
    Component. Masters made before carry none, and an empty tf_ref is stored as NULL, so unique holds."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    fields = {}
    for dt in ORDER:
        # Holiday List's tf_ref is made with the other HR doctypes' (hr.ensure_hr_custom_fields), not here
        if dt == "Holiday List" or not frappe.db.exists("DocType", dt):
            continue
        fields[dt] = [{"fieldname": "tf_ref", "label": "Testifield ref", "fieldtype": "Data", "length": 140,
                       "read_only": 1, "unique": 1, "no_copy": 1, "in_standard_filter": 1,
                       "description": "The HR pack row this record is loaded from; the loader matches on it"}]
    if "Leave Type" in fields:
        fields["Leave Type"].append({"fieldname": "tf_statutory", "label": "Statutory (Testifield)", "fieldtype": "Check",
                                     "insert_after": "tf_ref", "read_only": 1})
    if "Salary Component" in fields:
        fields["Salary Component"].append({"fieldname": "tf_wage", "label": "Counts as wages (Testifield)", "fieldtype": "Check",
                                           "insert_after": "tf_ref", "read_only": 1})
    create_custom_fields(fields, ignore_validate=True, update=True)
    return sorted(fields)


def _company(company):
    if company:
        if not frappe.db.exists("Company", company):
            frappe.throw(_("company {0} is not on this site").format(company))
        return company
    companies = frappe.get_all("Company", pluck="name")
    if len(companies) != 1:
        frappe.throw(_("this site holds {0} companies: name the one the masters are for").format(len(companies)))
    return companies[0]


def _read(records):
    if isinstance(records, str):
        records = json.loads(records)
    if not isinstance(records, list) or not records:
        frappe.throw(_("the fixtures are a non-empty list of records"))
    return records


def _plan(records, company, role_map, earned_leave):
    """Check every record and work out what each needs, before anything is written."""
    abbr = frappe.db.get_value("Company", company, "abbr")
    seen, by_label = set(), {}
    planned = []
    for i, r in enumerate(records):
        at = f"record {i + 1}"
        if not isinstance(r, dict):
            frappe.throw(_("{0} is not a record").format(at))
        dt, ref = r.get("doctype"), r.get("tf_ref")
        if dt not in ALLOWED:
            frappe.throw(_("{0}: {1} is not a doctype the HR fixtures load").format(at, dt))
        if not isinstance(ref, str) or not TF_REF.match(ref):
            frappe.throw(_("{0}: tf_ref is not hr-pack:<kind>:<id>").format(at))
        if (dt, ref) in seen:
            frappe.throw(_("{0}: tf_ref {1} appears twice").format(at, ref))
        seen.add((dt, ref))
        extra = set(r) - ALLOWED[dt] - {"doctype", "tf_ref"}
        if extra:
            frappe.throw(_("{0} ({1}): fields the loader does not take: {2}").format(at, ref, sorted(extra)))
        vals = {k: _plain(v) for k, v in r.items() if k not in ("doctype", "tf_ref", "activities", "expected_skill_set", "holidays")}
        if dt == "Holiday List":
            vals["holidays"] = _holidays(at, ref, r, vals)
        if dt in ("Employee Onboarding Template", "Employee Separation Template"):
            acts = []
            for a in r.get("activities") or []:
                if not isinstance(a, dict) or set(a) - ACTIVITY:
                    frappe.throw(_("{0} ({1}): an activity holds fields the loader does not take").format(at, ref))
                m = OWNER.search(a.get("description") or "")
                if not m:
                    frappe.throw(_("{0} ({1}): an activity names no owner").format(at, ref))
                role = (role_map or {}).get(m.group(1))
                # the site's own name for it: the lookup ignores case, so the block below must too (PR 423 review)
                role = frappe.db.get_value("Role", role.strip(), "name") if isinstance(role, str) and role.strip() else None
                if not role:
                    frappe.throw(_("the owner role {0} is not mapped to a role on this site: give it in the role map").format(m.group(1)))
                if role.strip().lower() in ("system manager", "administrator"):
                    frappe.throw(_("the owner role {0} may not be mapped to {1}").format(m.group(1), role))
                acts.append({**{k: _plain(v) for k, v in a.items()}, "role": role})
            vals["activities"] = acts
        if dt == "Interview Round":
            vals["expected_skill_set"] = [{"skill": _plain(s.get("skill"))} for s in r.get("expected_skill_set") or [] if isinstance(s, dict)]
        if dt == "Leave Type" and vals.get("is_earned_leave"):
            el = earned_leave or {}
            if el.get("frequency") not in FREQUENCIES or "rounding" not in el or str(el["rounding"]) not in ROUNDINGS:
                frappe.throw(_("{0} is earned leave: its frequency and rounding are the company's choice, never guessed; give them before the load").format(ref))
            vals["earned_leave_frequency"], vals["rounding"] = el["frequency"], str(el["rounding"])
        if dt == "Department":
            vals["company"] = company
            want = f"{vals['department_name']} - {abbr}"
        else:
            field = NAME_FROM[dt]
            want = vals.get(field) if field else None
        if dt != "Department" and NAME_FROM[dt] and not want:
            frappe.throw(_("{0} ({1}): no label").format(at, ref))
        # before the first load the column is not there yet: nothing can carry this tf_ref
        found = frappe.db.get_value(dt, {"tf_ref": ref}, "name") if frappe.db.has_column(dt, "tf_ref") else None
        if found and dt == "Department" and frappe.db.get_value(dt, found, "company") != company:
            frappe.throw(_("{0} carries tf_ref {1} for another company: one company's masters per site").format(found, ref))
        # a name already taken by a record that is not this one: never adopted by name, a person decides
        if want and (not found or found.lower() != want.lower()) and frappe.db.exists(dt, want):
            frappe.throw(_("{0} {1} exists and is not the record of {2}: a person links it (its tf_ref) or renames it").format(dt, want, ref))
        planned.append({"doctype": dt, "tf_ref": ref, "found": found, "want": want, "vals": vals})
        if dt in ("Skill", "Interview Type"):          # what an Interview Round's links name
            by_label[(dt, want)] = ref
    # a link names a record in the same file by its label; it is resolved through that record's tf_ref
    for p in planned:
        if p["doctype"] != "Interview Round":
            continue
        t = p["vals"].get("interview_type")
        if t and ("Interview Type", t) not in by_label:
            frappe.throw(_("{0}: its interview type is not in the fixtures").format(p["tf_ref"]))
        for s in p["vals"]["expected_skill_set"]:
            if ("Skill", s["skill"]) not in by_label:
                frappe.throw(_("{0}: a skill it expects is not in the fixtures").format(p["tf_ref"]))
        p["links"] = {"interview_type": by_label.get(("Interview Type", t)),
                      "skills": [by_label[("Skill", s["skill"])] for s in p["vals"]["expected_skill_set"]]}
    planned.sort(key=lambda p: ORDER.index(p["doctype"]))
    return planned


NAME_INNER = set(" .,'\u2019&()/-")
NAME_LAST = set(".)'\u2019")


def _plain_name(v):
    """A holiday's name in plain words, as the core's hr pack schema has it (PLAIN_NAME, testifield#447): 1 to 80
    characters, a letter or digit first, then letters, marks, digits, spaces and . , ' & ( ) / -, ending in a letter,
    mark, digit, . ) or an apostrophe. No markup, template or control character gets as far as Desk."""
    import unicodedata
    if not isinstance(v, str) or not 1 <= len(v) <= 80:
        return False
    word = lambda c: unicodedata.category(c)[0] in "LN"
    mark = lambda c: unicodedata.category(c)[0] == "M"
    if not word(v[0]):
        return False
    if len(v) > 1 and not (word(v[-1]) or mark(v[-1]) or v[-1] in NAME_LAST):
        return False
    return all(word(c) or mark(c) or c in NAME_INNER for c in v[1:])


def _holidays(at, ref, r, vals):
    """A Holiday List's rows, checked (testifield#447): ISO dates within the list's year, each date once, a plain
    description, weekly_off 0 or 1; the list over one calendar year, its weekly off a day name."""
    year = ref.rsplit(":", 1)[-1]
    if vals.get("from_date") != f"{year}-01-01" or vals.get("to_date") != f"{year}-12-31":
        frappe.throw(_("{0} ({1}): a holiday list runs over its calendar year").format(at, ref))
    if "weekly_off" in vals and vals["weekly_off"] not in WEEKDAYS:
        frappe.throw(_("{0} ({1}): weekly_off is a day of the week").format(at, ref))
    rows, seen = [], set()
    for h in r.get("holidays") or []:
        if not isinstance(h, dict) or set(h) - HOLIDAY:
            frappe.throw(_("{0} ({1}): a holiday row holds fields the loader does not take").format(at, ref))
        d = h.get("holiday_date")
        if not isinstance(d, str) or not ISO_DATE.match(d) or not d.startswith(f"{year}-") or d in seen:
            frappe.throw(_("{0} ({1}): a holiday date outside its year, not a date, or given twice").format(at, ref))
        seen.add(d)
        desc = h.get("description")
        if not _plain_name(desc):
            frappe.throw(_("{0} ({1}): a holiday's name is plain words (letters, digits, spaces and . , ' & ( ) / -, "
                           "no space at either end), at most 80").format(at, ref))
        if h.get("weekly_off") not in (0, 1):
            frappe.throw(_("{0} ({1}): weekly_off on a row is 0 or 1").format(at, ref))
        rows.append({"holiday_date": d, "description": desc, "weekly_off": h["weekly_off"]})
    if not rows:
        frappe.throw(_("{0} ({1}): a holiday list holds at least one date").format(at, ref))
    return rows


def _rows(rows, keys):
    """Child rows as plain values, text compared as plain text (a Text Editor may wrap it on save)."""
    return [{k: _plain(r.get(k) if isinstance(r, dict) else getattr(r, k, None)) for k in keys} for r in rows or []]


def _same(doc, vals):
    for k, v in vals.items():
        if k == "activities":
            keys = sorted(ACTIVITY | {"role"})
            if _rows(doc.get(k), keys) != _rows(v, keys):
                return False
        elif k == "expected_skill_set":
            if _rows(doc.get(k), ["skill"]) != _rows(v, ["skill"]):
                return False
        elif k == "holidays":
            # compared by date, whatever order the site keeps them in; a date from the site may be a date object
            keys = sorted(HOLIDAY)
            norm = lambda rows: sorted(({**x, "holiday_date": str(x["holiday_date"]), "weekly_off": int(x["weekly_off"] or 0)}
                                        for x in _rows(rows, keys)), key=lambda x: x["holiday_date"])
            if norm(doc.get(k)) != norm(v):
                return False
        elif k in ("from_date", "to_date"):
            if str(doc.get(k)) != v:
                return False
        elif k != "name" and doc.get(k) != v:
            return False
    return True


def load_fixtures(records, company=None, role_map=None, earned_leave=None, apply_changes=False):
    """Load the HR fixtures (the records, or their JSON, as hr-setup.sh passes them) for company. role_map
    maps each pack owner role (hr, stores, in_charge ...) to a role on this site; earned_leave gives the
    company's {frequency, rounding}. apply_changes writes the changes to records the site already holds;
    without it they are only reported (pending). Returns the counts. Run by bench execute only: it is not whitelisted,
    so no request reaches it."""
    if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
        frappe.throw(_("Only a System Manager loads the HR fixtures"), frappe.PermissionError)
    if isinstance(role_map, str):
        role_map = json.loads(role_map)
    if isinstance(earned_leave, str):
        earned_leave = json.loads(earned_leave)
    records = _read(records)
    company = _company(company)
    planned = _plan(records, company, role_map, earned_leave)
    ensure_fixture_fields()
    out = {"made": [], "renamed": [], "changed": [], "unchanged": 0, "pending": []}
    names = {}                                  # tf_ref -> the record's name on this site, as loaded
    try:
        for p in planned:
            dt, vals = p["doctype"], dict(p["vals"])
            if dt == "Interview Round":
                vals["interview_type"] = names.get(p["links"]["interview_type"]) if p["links"]["interview_type"] else None
                vals["expected_skill_set"] = [{"skill": names[s]} for s in p["links"]["skills"]]
            name = p["found"]
            if name and not apply_changes:
                doc = frappe.get_doc(dt, name)
                diff = sorted(k for k in vals if k != "name" and not _same(doc, {k: vals[k]}))
                rename = p["want"] and name != p["want"]
                if rename:
                    diff = ["name"] + diff
                if diff:
                    out["pending"].append({"tf_ref": p["tf_ref"], "fields": diff, **({"rename": [name, p["want"]]} if rename else {})})
                else:
                    out["unchanged"] += 1
                names[p["tf_ref"]] = name
                continue
            if name and p["want"] and name != p["want"]:
                frappe.rename_doc(dt, name, p["want"], force=True)
                # the old and the new name, in the run's own record (testifield PR 423 review)
                out["renamed"].append({"tf_ref": p["tf_ref"], "from": name, "to": p["want"]})
                name = p["want"]
            if name:
                doc = frappe.get_doc(dt, name)
                if _same(doc, vals):
                    out["unchanged"] += 1
                else:
                    doc.update({k: v for k, v in vals.items() if k != "name"})
                    doc.save(ignore_permissions=True)
                    out["changed"].append(p["tf_ref"])
            else:
                fields = {k: v for k, v in vals.items() if k != "name"}
                doc = frappe.get_doc({"doctype": dt, "tf_ref": p["tf_ref"], **fields,
                                      **({"__newname": p["want"], "name": p["want"]} if NAME_FROM.get(dt) == "name" else {})})
                doc.insert(ignore_permissions=True)
                out["made"].append(p["tf_ref"])
                name = doc.name
            names[p["tf_ref"]] = name
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        raise
    out["changes"] = len(out["made"]) + len(out["renamed"]) + len(out["changed"])
    return out
