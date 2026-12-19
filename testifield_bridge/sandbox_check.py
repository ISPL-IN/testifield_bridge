"""Sandbox only: prove the Gratuity submit path HR's spec relies on (testifield#217).

No role holds submit on Gratuity as Frappe HR ships it, and none is granted
(hr-lifecycle.md, *The integration account*, item 2): hr.submit_gratuity, called
as testifield-hr, is the only way a gratuity is submitted. This check shows both
halves on a sandbox site:

1. a plain HR Manager's own submit of a draft Gratuity is refused (and undone);
2. testifield-hr submits the same draft through submit_gratuity;
3. the submitted gratuity is cancelled again, never deleted: the sandbox's books net
   to zero, and each run leaves one submitted-and-cancelled gratuity with its GL entries
   and their reversal.

It makes what a gratuity needs, once, all named "TF Sandbox …": a holiday list,
an employee who joined three years ago and is relieved today, a salary structure
paying Basic, its assignment, and last month's salary slip; and an HR Manager user
with no password, kept disabled and enabled only around its own submit. Every run makes a new draft.
It runs only where the argument says sandbox, the site's own config has
tf_sandbox: 1 (site-setup.sh sets it where TF_SANDBOX=1), and the site holds no
company but the sandbox's.

    bench --site <site> execute testifield_bridge.sandbox_check.gratuity_submit_check --kwargs '{"sandbox": 1}'

It prints one JSON line: the two results and ok, and nothing of the site's data
(no person, no amount).
"""
import json

import frappe

from testifield_bridge import hr

COMPANY = "INOV IT Solutions Pvt Ltd"       # setup.make_sandbox_fixtures's company
EMPLOYEE = "TF Sandbox Gratuity"
HOLIDAYS = "TF Sandbox Holidays"
STRUCTURE = "TF Sandbox Basic"
HR_MANAGER = "tf-sandbox-hr-manager@erp.internal"
BASIC = 30000
TF_REF_PREFIX = "tf-sandbox-check:gratuity:"
TF_USER = "tf-sandbox-check"


def _is_sandbox():
    """The site's own config says it is a sandbox: tf_sandbox is exactly the integer 1, which
    site-setup.sh writes with set-config -p. Nothing else counts: not the text "1" (a hand edit,
    or set-config without -p), not True, 1.0, " 1 " or "01" (#241, PR 268 reviews)."""
    value = frappe.conf.get("tf_sandbox")
    return type(value) is int and value == 1


def _guard(sandbox):
    """Only on a sandbox: the caller says so, the site's own config says so, and the site holds the
    sandbox's company and no other."""
    if int(sandbox or 0) != 1:
        frappe.throw("sandbox only (TF_SANDBOX=1): this makes a test employee and salary data")
    # the argument is the caller's word; the site's own config must say so too, so a bench
    # execute on a client site with sandbox=1 still makes nothing (testifield#221 review).
    # site-setup.sh sets tf_sandbox only where .env says TF_SANDBOX=1
    if not _is_sandbox():
        frappe.throw("this site's config has no tf_sandbox: 1, so it is not a sandbox: nothing is made")
    # and the site holds the sandbox's company and no other, whatever its config says
    companies = frappe.get_all("Company", pluck="name")
    if companies != [COMPANY]:
        others = sorted(c for c in companies if c != COMPANY)
        frappe.throw(f"this site holds {', '.join(others) or 'no company'}"
                     f"{'' if COMPANY in companies else ' and not ' + COMPANY}: not a sandbox, nothing is made")


def gratuity_submit_check(sandbox=0):
    _guard(sandbox)
    frappe.set_user("Administrator")
    # what a run killed half-way left behind is put right first: the HR Manager user disabled,
    # and any of the check's own gratuities still submitted cancelled (never deleted)
    _disable(HR_MANAGER)
    for left in frappe.get_all("Gratuity", filters={"tf_ref": ["like", TF_REF_PREFIX + "%"], "docstatus": 1}, pluck="name"):
        _cancel(left)
    frappe.db.commit()
    out = {}
    fx = _fixtures()
    hr_manager = HR_MANAGER
    try:
        # made (or kept) disabled; inside the try, so _disable runs whatever fails from here on
        hr_manager = _hr_manager()
        frappe.db.commit()
        name = _draft(fx)
        frappe.db.commit()

        # 1. an HR Manager's own submit: refused, and whatever it did is undone. A refusal
        # counts only from a user that really holds HR Manager
        if "HR Manager" not in frappe.get_roles(hr_manager):
            out["hr_manager_submit"] = "not checked: the user does not hold HR Manager"
        else:
            # enabled for this submit alone, and disabled again straight after it
            _enable(hr_manager)
            frappe.db.commit()
            frappe.set_user(hr_manager)
            try:
                _submit_as_session_user(name)
                out["hr_manager_submit"] = "NOT REFUSED"
            except frappe.PermissionError:
                out["hr_manager_submit"] = "refused"
            finally:
                frappe.db.rollback()
                frappe.set_user("Administrator")
                _disable(hr_manager)
                frappe.db.commit()

        # 2. testifield-hr, through the bridge, with what an approver saw
        doc = _load(name)
        frappe.set_user(hr.HR_USER)
        try:
            r = hr.submit_gratuity(doc.name, doc.tf_ref, TF_USER, doc.employee, doc.amount, str(doc.modified))
            frappe.db.commit()
            out["testifield_hr_submit"] = "submitted" if r.get("docstatus") == 1 else f"docstatus {r.get('docstatus')}"
        except Exception as e:      # reported, never raised: the check says what happened
            frappe.db.rollback()
            out["testifield_hr_submit"] = f"not submitted: {type(e).__name__}"
        finally:
            frappe.set_user("Administrator")

        # 3. the sandbox's books back to net zero: cancelled (never deleted), by Administrator, on
        # purpose: this is the check's own test document, not one an approver saw
        if out["testifield_hr_submit"] == "submitted":
            try:
                _cancel(name)
                frappe.db.commit()
                out["cancel"] = "cancelled"
            except Exception as e:
                frappe.db.rollback()
                out["cancel"] = f"failed: {type(e).__name__}"
    finally:
        # the HR Manager user exists enabled only while the check runs
        frappe.set_user("Administrator")
        _disable(hr_manager)
        frappe.db.commit()
    out["ok"] = (out.get("hr_manager_submit") == "refused" and out.get("testifield_hr_submit") == "submitted"
                 and out.get("cancel") == "cancelled")
    print(json.dumps(out))
    return out


# ---- the fixtures (run on the box; the decisions above are tested without a site) ----------

def _fixtures():
    from frappe.utils import add_years, getdate, nowdate
    abbr = frappe.db.get_value("Company", COMPANY, "abbr")
    if not abbr:
        frappe.throw(f"{COMPANY} is not on this site: run box-up first")
    today = getdate(nowdate())
    joined = add_years(today, -3)
    holidays = _holiday_list(joined, add_years(today, 1))
    employee = _employee(joined, today, holidays)
    _structure()
    _assignment(employee, joined)
    _slip(employee, today)
    return {"employee": employee, "company": COMPANY, "abbr": abbr}


def _holiday_list(from_date, to_date):
    if not frappe.db.exists("Holiday List", HOLIDAYS):
        h = frappe.new_doc("Holiday List")
        h.holiday_list_name = HOLIDAYS
        h.from_date = from_date
        h.to_date = to_date
        h.insert(ignore_permissions=True)
    return HOLIDAYS


def _employee(joined, relieved, holidays):
    name = frappe.db.get_value("Employee", {"first_name": EMPLOYEE, "company": COMPANY}, "name")
    if name:
        return name
    e = frappe.new_doc("Employee")
    e.first_name = EMPLOYEE
    e.company = COMPANY
    e.gender = frappe.db.get_value("Gender", {}, "name")
    e.date_of_birth = "1990-01-01"
    e.date_of_joining = joined
    e.relieving_date = relieved          # the gratuity is computed to this date
    e.status = "Active"                  # a salary slip needs an active employee
    e.holiday_list = holidays
    e.insert(ignore_permissions=True)
    return e.name


def _structure():
    if frappe.db.exists("Salary Structure", STRUCTURE):
        return
    s = frappe.new_doc("Salary Structure")
    s.set("__newname", STRUCTURE)
    s.company = COMPANY
    s.payroll_frequency = "Monthly"
    s.is_active = "Yes"
    s.currency = frappe.db.get_value("Company", COMPANY, "default_currency")
    s.append("earnings", {"salary_component": "Basic", "abbr": "B", "amount": BASIC})
    s.insert(ignore_permissions=True)
    s.submit()


def _assignment(employee, joined):
    if frappe.db.exists("Salary Structure Assignment", {"employee": employee, "docstatus": 1}):
        return
    a = frappe.new_doc("Salary Structure Assignment")
    a.employee = employee
    a.salary_structure = STRUCTURE
    a.company = COMPANY
    a.from_date = joined
    a.base = BASIC
    a.currency = frappe.db.get_value("Company", COMPANY, "default_currency")
    a.insert(ignore_permissions=True)
    a.submit()


def _slip(employee, today):
    from frappe.utils import add_months, get_first_day, get_last_day
    if frappe.db.exists("Salary Slip", {"employee": employee, "docstatus": 1}):
        return
    start = get_first_day(add_months(today, -1))
    s = frappe.new_doc("Salary Slip")
    s.employee = employee
    s.company = COMPANY
    s.payroll_frequency = "Monthly"
    s.start_date = start
    s.end_date = get_last_day(start)
    s.posting_date = get_last_day(start)
    s.insert(ignore_permissions=True)
    s.submit()


def _hr_manager():
    """A user holding HR Manager alone, with no password: nobody signs in as it."""
    if frappe.db.exists("User", HR_MANAGER):
        u = frappe.get_doc("User", HR_MANAGER)
    else:
        u = frappe.new_doc("User")
        u.name = HR_MANAGER
        u.email = HR_MANAGER
        u.first_name = "TF Sandbox HR Manager"
        u.user_type = "System User"
        u.send_welcome_email = 0
    u.enabled = 0                        # enabled only around its own submit (_enable, _disable)
    u.role_profile_name = None
    u.set("roles", [])
    u.append("roles", {"role": "HR Manager"})
    u.flags.ignore_permissions = True
    u.save()
    return HR_MANAGER


def _enable(user):
    u = frappe.get_doc("User", user)
    u.enabled = 1
    u.flags.ignore_permissions = True
    u.save()


def disable_test_user():
    """box-up (site-setup.sh) runs this on every sandbox run, so a check killed while its HR
    Manager user was enabled leaves it enabled until the next box-up at most (#226). A disabled
    user cannot have its password reset in Frappe, so it cannot sign in. Only on a site whose
    own config says it is a sandbox, like the check itself (testifield#230 review)."""
    if not _is_sandbox():
        return
    _disable(HR_MANAGER)
    frappe.db.commit()


def _disable(user):
    """Disabled between checks. The user is made without a password, and Frappe does not reset
    the password of a disabled user, so nobody can sign in as it."""
    if not frappe.db.exists("User", user):
        return
    u = frappe.get_doc("User", user)
    u.enabled = 0
    u.flags.ignore_permissions = True
    u.save()


def _draft(fx):
    """A new draft each run, paid through the books (its accounts the company's own)."""
    company, abbr = fx["company"], fx["abbr"]
    expense = frappe.db.get_value("Account", {"company": company, "account_name": "Salary", "is_group": 0}, "name")
    payable = (frappe.db.get_value("Company", company, "default_payroll_payable_account")
               or frappe.db.get_value("Account", {"company": company, "account_name": "Payroll Payable", "is_group": 0}, "name"))
    cost_center = frappe.db.get_value("Company", company, "cost_center")
    missing = [n for n, v in (("a Salary expense account", expense), ("a Payroll Payable account", payable),
                              ("a default cost centre", cost_center)) if not v]
    if missing:
        frappe.throw(f"{company} has no {', '.join(missing)}: the sandbox gratuity cannot be made")
    from frappe.utils import nowdate
    g = frappe.new_doc("Gratuity")
    g.employee = fx["employee"]
    g.company = company
    g.posting_date = nowdate()
    g.gratuity_rule = hr.FIXED_TERM_GRATUITY_RULE
    g.pay_via_salary_slip = 0
    g.expense_account = expense
    g.payable_account = payable
    g.cost_center = cost_center
    g.tf_ref = TF_REF_PREFIX + frappe.generate_hash(length=10)
    g.tf_user = TF_USER
    g.insert(ignore_permissions=True)    # validate computes the amount from the slip and the rule
    return g.name


def _submit_as_session_user(name):
    """The submit Desk does for whoever is signed in: no ignore_permissions."""
    frappe.get_doc("Gratuity", name).submit()


def _load(name):
    return frappe.get_doc("Gratuity", name)


def _cancel(name):
    """Only the check's own gratuity: its tf_ref prefix, its tf_user and the sandbox company (#226)."""
    if not _is_sandbox():      # itself too, not only its callers (#231)
        frappe.throw("this site's config has no tf_sandbox: 1, so it is not a sandbox: nothing is cancelled")
    doc = frappe.get_doc("Gratuity", name)
    if not (str(doc.tf_ref or "").startswith(TF_REF_PREFIX) and doc.tf_user == TF_USER and doc.company == COMPANY):
        frappe.throw(f"Gratuity {name} is not the check's own: it is not cancelled")
    doc.flags.ignore_permissions = True
    doc.cancel()


# ---- the attendance and leave behaviours (testifield#444; finance-core-bridge.md, Attendance and leave) ----

LEAVE_EMPLOYEE = "TF Sandbox Leave"
INACTIVE_EMPLOYEE = "TF Sandbox Inactive"
LEAVE_TYPE = "TF Sandbox Leave Type"


def attendance_leave_check(sandbox=0):
    """Sandbox only: what Frappe HR does that the spec's table records, on this site's hrms. It records:
    payroll_based_on; whether a Leave Application draft over a day with submitted Present attendance is
    refused; whether an approved leave's submit makes On Leave attendance; and what Attendance refuses (a
    future date, an inactive Employee, a date before joining). Everything it makes is cancelled again,
    never deleted. Prints one JSON line: the outcomes, the date and ok, and nothing of the site's data.

        bench --site <site> execute testifield_bridge.sandbox_check.attendance_leave_check --kwargs '{"sandbox": 1}'
    """
    _guard(sandbox)
    frappe.set_user("Administrator")
    fx = _leave_fixtures()
    left = _undo(_leftovers(fx))                # a run killed half-way: its documents cancelled first
    frappe.db.commit()
    made = []
    out = {"payroll_based_on": frappe.db.get_single_value("Payroll Settings", "payroll_based_on")}
    try:
        out["leave_draft_over_present"] = _outcome(lambda: _draft_over_present(fx, made))
        out["on_leave_made_on_submit"] = _outcome(lambda: _on_leave_on_submit(fx, made))
        out["attendance_future_date"] = _outcome(lambda: _attendance(fx["employee"], fx["future"], fx, made))
        out["attendance_inactive_employee"] = _outcome(lambda: _attendance(fx["inactive"], fx["day"], fx, made))
        out["attendance_before_joining"] = _outcome(lambda: _attendance(fx["employee"], fx["before"], fx, made))
    finally:
        left += _undo(made)
        frappe.db.commit()
    out["run_on"] = str(fx["today"])
    # a document the check could not cancel stays submitted on the site: counted, and the run is not ok
    # (testifield PR 458 security review)
    out["left_behind"] = left
    out["ok"] = (left == 0 and out["leave_draft_over_present"] == "refused" and out["on_leave_made_on_submit"] == "made"
                 and out["attendance_inactive_employee"] == "refused" and out["attendance_before_joining"] == "refused")
    print(json.dumps(out))
    return out


class SetupFailed(Exception):
    """A step's own setup failed: never read as the refusal the step looks for (testifield#484, PR 458 review)."""


def _outcome(step):
    """A step's outcome in a word: what it returned, refused (a validation of the act under test), or the error's
    class. A setup that failed is an error, even a validation one, so it cannot pass as a refusal."""
    try:
        r = step()
        frappe.db.commit()
        return r or "accepted"
    except SetupFailed as e:
        frappe.db.rollback()
        return f"error: setup {e}"
    except frappe.ValidationError:
        frappe.db.rollback()
        return "refused"
    except Exception as e:        # reported, never raised: the check says what happened
        frappe.db.rollback()
        return f"error: {type(e).__name__}"


def _leave_fixtures():
    from frappe.utils import add_days, add_years, getdate, nowdate
    today = getdate(nowdate())
    joined = add_years(today, -1)
    holidays = _holiday_list(add_years(today, -3), add_years(today, 1))
    employee = _plain_employee(LEAVE_EMPLOYEE, joined, holidays)
    inactive = _plain_employee(INACTIVE_EMPLOYEE, joined, holidays)
    frappe.db.set_value("Employee", inactive, "status", "Inactive")
    if not frappe.db.exists("Leave Type", LEAVE_TYPE):
        frappe.get_doc({"doctype": "Leave Type", "leave_type_name": LEAVE_TYPE, "allow_negative": 1,
                        "include_holiday": 1}).insert(ignore_permissions=True)
    frappe.db.commit()
    return {"today": today, "employee": employee, "inactive": inactive, "company": COMPANY,
            "day": add_days(today, -14), "leave_day": add_days(today, -13),
            "future": add_days(today, 30), "before": add_days(joined, -1)}


def _plain_employee(first_name, joined, holidays):
    name = frappe.db.get_value("Employee", {"first_name": first_name, "company": COMPANY}, "name")
    if name:
        return name
    e = frappe.new_doc("Employee")
    e.first_name = first_name
    e.company = COMPANY
    e.gender = frappe.db.get_value("Gender", {}, "name")
    e.date_of_birth = "1990-01-01"
    e.date_of_joining = joined
    e.status = "Active"
    e.holiday_list = holidays
    e.insert(ignore_permissions=True)
    return e.name


def _attendance(employee, day, fx, made, status="Present"):
    a = frappe.get_doc({"doctype": "Attendance", "employee": employee, "attendance_date": day, "status": status,
                        "company": fx["company"]})
    a.insert(ignore_permissions=True)
    a.submit()
    made.append(("Attendance", a.name))
    return "accepted"


def _leave(fx, day, status):
    return frappe.get_doc({"doctype": "Leave Application", "employee": fx["employee"], "leave_type": LEAVE_TYPE,
                           "from_date": day, "to_date": day, "posting_date": fx["today"], "company": fx["company"],
                           "status": status})


def _draft_over_present(fx, made):
    try:
        _attendance(fx["employee"], fx["day"], fx, made)
    except Exception as e:                      # the present day is setup: its refusal is not the leave's
        raise SetupFailed(type(e).__name__) from e
    frappe.db.commit()                          # the pushed day stays; only the draft below is undone
    _leave(fx, fx["day"], "Open").insert(ignore_permissions=True)
    frappe.db.rollback()                        # a draft that went through is not kept
    return "ACCEPTED"


def _on_leave_on_submit(fx, made):
    la = _leave(fx, fx["leave_day"], "Approved")
    la.insert(ignore_permissions=True)
    la.submit()
    made.append(("Leave Application", la.name))
    status = frappe.db.get_value("Attendance", {"employee": fx["employee"], "attendance_date": fx["leave_day"],
                                                "docstatus": 1}, "status")
    return "made" if status == "On Leave" else f"not made ({status or 'none'})"


def _leftovers(fx):
    out = []
    for dt in ("Leave Application", "Attendance"):
        for name in frappe.get_all(dt, filters={"employee": ["in", [fx["employee"], fx["inactive"]]], "docstatus": 1}, pluck="name"):
            out.append((dt, name))
    return out


def _undo(made):
    """Cancel what the check made, the leave before its attendance; never delete. Returns how many it
    could not cancel."""
    failed = 0
    for dt, name in sorted(made, key=lambda m: m[0] != "Leave Application"):
        try:
            d = frappe.get_doc(dt, name)
            if d.docstatus == 1:
                d.cancel()
        except Exception:
            frappe.db.rollback()
            failed += 1
    return failed
