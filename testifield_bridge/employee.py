"""The Employee sync, part 1 (testifield#278; finance-core-bridge.md, The Employee sync, 1).

One Employee per own-staff worker, found or made by tf_ref (the worker's id). Testifield is
master of three fields only: first_name, tf_trade and tf_category; company and the date of
joining are set once, when the Employee is made. A change carries the values Testifield last
saw, and is refused, writing nothing, where Desk changed one since: Testifield then raises the
conflict for HR with both values, which it holds. No error names a person or a value.
"""
import datetime
import hashlib
import json
import re

import frappe
from frappe import _

from testifield_bridge import hr
from testifield_bridge.recruitment import _tf_user

MASTERED = ("first_name", "tf_trade", "tf_category")      # Testifield's, on creation and on change
AT_CREATION = ("company", "date_of_joining")              # Testifield's once; Frappe HR's from then on
NEEDED_AT_CREATION = ("first_name", "company", "date_of_joining")
# mandatory on ERPNext's Employee, but entered by HR in Desk on day one against the originals
# (Ashish, PR 274): the only fields the insert may leave empty
LEFT_TO_HR = ("gender", "date_of_birth")


class EmployeeConflict(frappe.ValidationError):
    """A field Testifield is master of was changed in Desk since Testifield last saw it."""


def _values(fields):
    """Each value checked before anything is written (PR 289 reviews): the name, trade and
    category trimmed, never blank, at most 140 characters, without control characters or < >;
    the date of joining an ISO date."""
    out = dict(fields)
    for k in MASTERED:
        if k in out:
            v = out[k].strip()
            if len(v) > 140 or any(hr.unsafe_char(c) for c in v):
                frappe.throw(_("{0} must be at most 140 characters, without control characters or < >").format(k))
            if not any(hr.visible(c) for c in v):     # a Hangul filler alone is blank (testifield#291)
                frappe.throw(_("{0} may not be blank").format(k))
            out[k] = v
    if "date_of_joining" in out:
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", out["date_of_joining"]):
                raise ValueError
            datetime.date.fromisoformat(out["date_of_joining"])
        except ValueError:
            frappe.throw(_("date_of_joining must be a date, YYYY-MM-DD"))
    return out


def _one_by_tf_ref(tf_ref):
    """tf_ref unique on the site, by Frappe's flag and by the data: a site where two Employees carry
    it (the flag set, the index missing) refuses, so nothing answers for or writes to the wrong person
    (testifield#369, PR 368 review). Call it before any write: on a refusal it commits its log row, and
    with it anything the request had pending (PR 376 review)."""
    field = frappe.get_meta("Employee").get_field("tf_ref")
    flagged = bool(field and field.unique)
    carriers = frappe.db.count("Employee", {"tf_ref": tf_ref}) if flagged else 0
    if not flagged or carriers > 1:
        # the pointer the refusal names: the doctype, the id and the count, never a name or a value (#375);
        # one row an hour for one message, so a retrying caller cannot flood the log (PR 376 review)
        title = "Testifield: Employee tf_ref not unique"
        message = (f"Employee: {carriers} rows carry tf_ref {tf_ref}" if flagged
                   else "Employee: the tf_ref field is not marked unique on this site")
        from frappe.utils import add_to_date, now_datetime
        if not frappe.db.exists("Error Log", {"method": title, "error": message,
                                              "creation": [">", add_to_date(now_datetime(), hours=-1)]}):
            frappe.log_error(title=title, message=message)
            # committed before the refusal rolls the request back, so the row the message points to is
            # there; the check runs before anything is written, so nothing else is committed with it
            frappe.db.commit()
        frappe.throw(_("Employee: tf_ref is not unique on this site (see the error log); a person must clean it first"))


def _tf_ref(tf_ref):
    """The Employee's tf_ref: text, at most 140 characters, without a control character or < >, since it
    goes into a lock name and, on a refusal, a log row (PR 376 review)."""
    hr._ref(tf_ref, "tf_ref")
    if len(tf_ref) > 140 or any(hr.unsafe_char(c) or c.isspace() for c in tf_ref):
        frappe.throw(_("tf_ref must be at most 140 characters, without spaces, control characters or < >"))
    return tf_ref


def _tf_lock(tf_ref):
    """The named lock every call for one Employee takes, so a read never sits between another call's
    check and write (#375). Never nested: MySQL's get_lock is re-entrant per connection, and one
    release would leave a nested hold taken (PR 376 review)."""
    lock = "tf:" + hashlib.sha1(f"Employee\0{tf_ref}".encode()).hexdigest()
    if not frappe.db.sql("select get_lock(%s, 10)", lock)[0][0]:
        frappe.throw(_("another call for {0} is running; retry").format(tf_ref))
    return lock


def _missing(doc):
    """What Frappe's own check finds missing on the document, conditional fields (mandatory_depends_on)
    included, apart from the two HR enters: ignore_mandatory skips them all, so this runs first."""
    return sorted(f for f, _msg in doc._get_missing_mandatory_fields() if f not in LEFT_TO_HR)


def _plain(value, what):
    """A dict of text values, given as a dict or as its JSON."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            frappe.throw(_("{0} must be an object of text values").format(what))
    if not isinstance(value, dict):
        frappe.throw(_("{0} must be an object of text values").format(what))
    for k, v in value.items():
        if not isinstance(v, str):
            frappe.throw(_("{0}: {1} must be a single text value").format(what, k))
    return value


@frappe.whitelist(methods=["POST"])     # a name never rides in a URL a web server logs (testifield#291)
def upsert_employee(tf_ref, tf_user, fields, expected=None):
    """Find the Employee carrying tf_ref, or make it. Without expected it is the create (a repeat
    returns the Employee and writes nothing); with expected it is a change of the three fields
    Testifield is master of, refused over a Desk edit."""
    hr._caller_is_hr_user()
    _tf_ref(tf_ref)
    _tf_user(tf_user)
    fields = _plain(fields, "fields")
    if expected is not None:
        expected = _plain(expected, "expected")
    extra = sorted(set(fields) - set(MASTERED) - set(AT_CREATION))
    if extra:
        frappe.throw(_("Employee does not accept {0} of the fields sent from Testifield").format(len(extra)))
    fields = _values(fields)

    lock = _tf_lock(tf_ref)
    try:
        _one_by_tf_ref(tf_ref)         # under the lock, so no overlapping call makes the second
        name = frappe.db.get_value("Employee", {"tf_ref": tf_ref}, "name", for_update=True)
        if expected is None:
            if not name:
                return _make(tf_ref, tf_user, fields)
            return _repeat(name, fields)
        if not name:
            frappe.throw(_("no Employee carries tf_ref {0}: nothing to change").format(tf_ref))
        return _change(name, tf_user, fields, expected)
    finally:
        frappe.db.sql("select release_lock(%s)", lock)


def _repeat(name, fields):
    """A repeat create writes nothing; where what it sent differs from what the Employee holds, it says
    which fields (names only, never a value), so Testifield can notice drift (testifield#291). The read
    check is here, so no caller can skip it (testifield#369)."""
    hr._readable("Employee", name, "employee")
    row = frappe.db.get_value("Employee", name, list(fields), as_dict=True) or {}
    differs = sorted(f for f in fields if str(getattr(row, f, None) or "") != fields[f])
    out = {"employee": name, "created": False}
    if differs:
        out["differs"] = differs
    return out


def _make(tf_ref, tf_user, fields):
    missing = [f for f in NEEDED_AT_CREATION if not fields.get(f)]
    if missing:
        frappe.throw(_("an Employee is made only with {0}").format(missing))
    hr._readable("Company", fields["company"], "company")
    # the insert goes past permissions: testifield-hr must hold create on Employee (PR 289 review)
    if not frappe.has_permission("Employee", "create", user=hr.HR_USER):
        frappe.throw(_("{0} may not create an Employee").format(hr.HR_USER), frappe.PermissionError)
    new = frappe.new_doc("Employee")
    new.update(fields)
    new.tf_ref = tf_ref
    new.tf_user = tf_user
    # ignore_mandatory lets the two HR fields be empty, and would skip any other: Frappe's own check
    # is asked first, and a site that requires one more (even conditionally) refuses, naming it
    unset = _missing(new)
    if unset:
        frappe.throw(_("Employee on this site also requires {0}, which Testifield does not send").format(unset))
    new.flags.ignore_permissions = True
    new.flags.ignore_mandatory = True
    try:
        new.insert()
    except frappe.DuplicateEntryError:
        # the unique tf_ref: a row an overlapping call made is the one, as a retry would find it
        frappe.db.rollback()
        name = frappe.db.get_value("Employee", {"tf_ref": tf_ref}, "name")
        if not name:
            raise
        return _repeat(name, fields)
    except Exception:
        frappe.db.rollback()    # any other failure, outside a web request too, leaves nothing behind
        raise
    frappe.db.commit()          # before the lock goes: the next caller must see this row
    return {"employee": new.name, "created": True}


def _change(name, tf_user, fields, expected):
    once = sorted(set(fields) & set(AT_CREATION))
    if once:
        frappe.throw(_("{0} is set by Testifield only when the Employee is made").format(once))
    if set(expected) != set(fields):
        frappe.throw(_("a change names in expected exactly the fields it sends"))
    # trimmed as the values are, so a stray space is no Desk edit (PR 289 reviews)
    expected = {k: (v.strip() if k in MASTERED else v) for k, v in expected.items()}
    hr._readable("Employee", name, "employee")
    # the write goes past permissions: testifield-hr must hold write on this Employee (PR 289 review)
    if not frappe.has_permission("Employee", "write", doc=name, user=hr.HR_USER):
        frappe.throw(_("{0} may not change Employee {1}").format(hr.HR_USER, name), frappe.PermissionError)
    row = frappe.db.get_value("Employee", name, list(fields) + ["middle_name", "last_name"], as_dict=True, for_update=True)
    now = {f: (getattr(row, f, None) or "") for f in fields}
    if all(now[f] == fields[f] for f in fields):
        return {"employee": name, "created": False, "changed": []}     # a retry: already so
    stale = sorted(f for f in fields if now[f] != expected[f])
    if stale:
        frappe.throw(_("Employee {0}: {1} changed since Testifield last saw it; nothing written").format(name, stale),
                     EmployeeConflict)
    changed = sorted(f for f in fields if now[f] != fields[f])
    values = {f: fields[f] for f in changed}
    if "first_name" in values:
        # what Employee's own validate would make of it, since no save runs
        values["employee_name"] = " ".join(x for x in (values["first_name"], row.middle_name, row.last_name) if x)
    # set_value, never a full save (PR 289 review): Employee's hooks would give a linked Desk user
    # back a role HR removed, and a Version row would keep the earlier name out of Testifield's
    # erasure. The Info comment, naming the fields and the actor only, is the change log; tf_user
    # stays who made the Employee. The change lands with its comment or not at all.
    try:
        frappe.db.set_value("Employee", name, values, update_modified=True)
        frappe.get_doc("Employee", name).add_comment("Info", f"changed by Testifield ({', '.join(changed)}) by {tf_user}")
    except Exception:
        frappe.db.rollback()
        raise
    frappe.db.commit()
    return {"employee": name, "created": False, "changed": changed}


@frappe.whitelist(methods=["POST"])
def employee_ready(tf_ref):
    """Whether the Employee carrying tf_ref has gender and date_of_birth set, for HR's payroll step
    (testifield#362, hr's #358): two booleans, never a value. Empty or spaces only is not set."""
    hr._caller_is_hr_user()
    _tf_ref(tf_ref)
    # under the same lock as upsert_employee (#375): no create or change sits between the check and the read
    lock = _tf_lock(tf_ref)
    try:
        # one Employee per tf_ref, as upsert_employee requires: a duplicate never answers for the wrong person
        _one_by_tf_ref(tf_ref)
        name = frappe.db.get_value("Employee", {"tf_ref": tf_ref}, "name")
        if not name:
            frappe.throw(_("no Employee carries tf_ref {0}").format(tf_ref))
        hr._readable("Employee", name, "employee")
        row = frappe.db.get_value("Employee", name, ["gender", "date_of_birth"], as_dict=True)
        if not row:      # gone between the two reads: never read as "not set" (testifield PR 368 review)
            frappe.throw(_("Employee {0} could not be read; ask again").format(name))
    finally:
        frappe.db.sql("select release_lock(%s)", lock)
    return {"employee": name,
            "gender": bool(str(getattr(row, "gender", None) or "").strip()),
            "date_of_birth": bool(str(getattr(row, "date_of_birth", None) or "").strip())}


# ---- the direct path for bank, PAN, UAN and ESI numbers (testifield#281; finance-core-bridge.md, The Employee
# sync, 3). The numbers arrive in a POST body from the person's own joining page and rest only on the Employee.

# each number's form, checked before anything else can raise a message holding it; the kind a refusal names
NUMBER_FORMS = {
    "bank_ac_no": (re.compile(r"[0-9]{9,18}", re.ASCII), "the account number"),
    "ifsc_code": (re.compile(r"[A-Z]{4}0[A-Z0-9]{6}", re.ASCII), "the IFSC"),
    "pan_number": (re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]", re.ASCII), "the PAN"),
    "uan": (re.compile(r"[0-9]{12}", re.ASCII), "the UAN"),
    # the employee's Insurance Number, exactly 10 digits; 17 is the employer's ESIC code, never an Employee's (hr, 30 Nov)
    "esi_no": (re.compile(r"[0-9]{10}", re.ASCII), "the ESI number"),
}
KINDS = {"bank_name": "bank name", "bank_ac_no": "account", "ifsc_code": "IFSC", "pan_number": "PAN", "uan": "UAN",
         "esi_no": "ESI number"}


def _number(key, value):
    """The number as it is written, or a refusal naming its kind only, never the value."""
    if key == "bank_name":
        v = value.strip()
        if not v or len(v) > 140 or any(hr.unsafe_char(c) for c in v) or not any(hr.visible(c) for c in v):
            frappe.throw(_("the bank name is not in its form"))
        return v
    pattern, kind = NUMBER_FORMS[key]
    v = value.strip().upper() if key in ("ifsc_code", "pan_number") else value.strip()
    if not pattern.fullmatch(v):
        frappe.throw(_("{0} is not in its form").format(kind))
    return v


@frappe.whitelist(methods=["POST"])     # the numbers ride in the body only, never in a URL a web server logs
def set_employee_numbers(employee=None, tf_ref=None, tf_user=None, numbers=None):
    """Write any of bank_name, bank_ac_no, ifsc_code, pan_number, uan and esi_no on the Employee carrying tf_ref
    (testifield#281). testifield-hr only, under the Employee's lock, on an Employee it may read and write at the
    numbers' permission level. Each value's form is checked first and a refusal names the kind only. Written
    with set_value, so no Version row holds a number, and one Info comment names the kinds, the last four of
    each number and who; it returns the keys set, never a value.

    Every argument defaults to None, so a call missing one is this method's own refusal, never Frappe's
    TypeError (a 500, whose error snapshot would keep the request). Anything else that fails inside (a lock
    timeout, a deadlock, the database) is rolled back and refused by its class alone, raised outside the
    handler, so no traceback, chained exception or Error Log row carries a number (PR 34 review)."""
    failed = None
    try:
        return _set_employee_numbers(employee, tf_ref, tf_user, numbers)
    except (frappe.ValidationError, frappe.PermissionError):
        # the method's own refusals and its helpers' (an id or a kind, never a value), and Frappe's
        # DoesNotExistError (a doctype and an id); nothing on this path raises one holding a value (PR 34 review)
        raise
    except Exception as e:
        failed = type(e).__name__
    frappe.db.rollback()
    frappe.throw(_("the numbers could not be written ({0}); nothing written").format(failed))


def _set_employee_numbers(employee, tf_ref, tf_user, numbers):
    hr._caller_is_hr_user()
    hr._ref(employee, "employee")
    _tf_ref(tf_ref)
    _tf_user(tf_user)
    if isinstance(numbers, str):
        try:
            numbers = json.loads(numbers)
        except ValueError:
            numbers = None
    if not isinstance(numbers, dict) or not numbers:
        frappe.throw(_("numbers must be an object of one to six text values"))
    if not set(numbers) <= set(hr.NUMBER_FIELDS):
        frappe.throw(_("numbers takes only bank_name, bank_ac_no, ifsc_code, pan_number, uan and esi_no ({0} other keys)")
                     .format(len(set(numbers) - set(hr.NUMBER_FIELDS))))
    values = {}
    for key in hr.NUMBER_FIELDS:            # a fixed order, so the first refusal is the same on every try
        if key in numbers:
            if not isinstance(numbers[key], str):
                frappe.throw(_("the {0} must be text").format(KINDS[key]))
            values[key] = _number(key, numbers[key])
    lock = _tf_lock(tf_ref)
    try:
        _one_by_tf_ref(tf_ref)
        if frappe.db.get_value("Employee", employee, "tf_ref") != tf_ref:
            frappe.throw(_("Employee {0} does not carry tf_ref {1}; nothing written").format(employee, tf_ref))
        hr._readable("Employee", employee, "employee")
        if not frappe.has_permission("Employee", "write", doc=employee, user=hr.HR_USER):
            frappe.throw(_("{0} may not change Employee {1}").format(hr.HR_USER, employee), frappe.PermissionError)
        # the numbers sit at permission level 1 (hr.ensure_numbers_hr_manager_only): set_value goes past it, so the
        # caller must hold that level itself
        if 1 not in frappe.get_meta("Employee").get_permlevel_access("write", user=hr.HR_USER):
            frappe.throw(_("{0} may not write the numbers' level on Employee").format(hr.HR_USER), frappe.PermissionError)
        missing = [k for k in values if not frappe.get_meta("Employee").has_field(k)]
        if missing:
            frappe.throw(_("Employee has no field for {0} on this site; run the bridge's HR set-up").format(missing))
        frappe.db.get_value("Employee", employee, "name", for_update=True)
        said = ", ".join(KINDS[k] if k == "bank_name" else f"{KINDS[k]} ending {values[k][-4:]}" for k in values)
        # set_value, never a save: no Version row keeps the old or the new number, no hook or webhook runs; a
        # failure here is refused by its class by the caller above
        frappe.db.set_value("Employee", employee, values, update_modified=True)
        frappe.get_doc("Employee", employee).add_comment("Info", f"set by Testifield ({said}) by {tf_user}")
        frappe.db.commit()
    finally:
        frappe.db.sql("select release_lock(%s)", lock)
    return {"set": list(values)}


def version_without_numbers(doc, method=None):
    """before_insert on Version (testifield#281, PR 34 review): a Desk edit of an Employee's bank, PAN, UAN or ESI
    field, or of a Salary Slip's bank copies, writes its Version row without those fields' old and new values,
    which docinfo would otherwise send to anyone who may read the document, whatever the fields' level."""
    hidden = hr.HIDDEN_BY_DOCTYPE.get(doc.get("ref_doctype"))
    if not hidden or not doc.get("data"):
        return
    try:
        data = json.loads(doc.data)
    except (TypeError, ValueError):
        return
    if not isinstance(data, dict) or not isinstance(data.get("changed"), list):
        return
    kept = [c for c in data["changed"] if not (isinstance(c, (list, tuple)) and c and c[0] in hidden)]
    if len(kept) != len(data["changed"]):
        data["changed"] = kept
        doc.data = json.dumps(data)


def slip_bank_from_employee(doc, method=None):
    """on_update and on_submit of Salary Slip (testifield#281, PR 34 review): the slip's bank name and account
    number are at permission level 1 (Ashish, 25 Dec), so Frappe blanks them on a save by anyone without write at
    that level, a Payroll Entry's run included. They are copied again from the Employee, as their fetch would
    have, so the bank remittance always has the account. Written with set_value, so no Version row holds them."""
    if not doc.get("employee"):
        return
    row = frappe.db.get_value("Employee", doc.employee, ["bank_name", "bank_ac_no"], as_dict=True)
    if not row:
        return
    want = {"bank_name": row.bank_name or None, "bank_account_no": row.bank_ac_no or None}
    if all((doc.get(k) or None) == v for k, v in want.items()):
        return
    frappe.db.set_value("Salary Slip", doc.name, want, update_modified=False)
    for k, v in want.items():
        doc.set(k, v)
