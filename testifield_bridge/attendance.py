"""Attendance in a paid period (testifield#484; finance-core-bridge.md, Attendance and leave).

paid_slip: whether a Salary Slip of an Employee, draft or submitted, covers any day from from_date to to_date. Read
from the database, so testifield-hr needs no read of Salary Slip (pay is not its business); behind the HR-user caller
check and the Employee's own permissions. The slip's name only, never a figure.

guard: the same rule where it acts. An Attendance that testifield-hr submits or cancels on a day a slip covers is
refused in the same transaction, so nothing changes between the adapter's check and the act. A person in Desk is not
held by it: correcting a paid day is theirs to do.

leave_guard: the same for a Leave Application (testifield#589). Frappe HR makes a leave's On Leave Attendance with
validation skipped, and Frappe then skips the before_submit and before_cancel hooks, so the Attendance guard alone
never saw it (the sandbox check, 21 Dec). The leave itself is refused, before submit and before cancel, and the
Attendance guard also runs on on_submit and on_cancel, which Frappe runs whatever the flags.
"""
import frappe
from frappe import _

from testifield_bridge import hr
from testifield_bridge.leave import _iso


class PaidPeriodError(frappe.ValidationError):
    """A day a Salary Slip covers: a person corrects it, never Testifield."""


def _slip(employee, start, end):
    return frappe.db.exists("Salary Slip", {"employee": employee, "docstatus": ["!=", 2],
                                            "start_date": ["<=", end], "end_date": [">=", start]})


@frappe.whitelist(methods=["POST"])
def paid_slip(employee, from_date, to_date):
    """{"slip": name or None}: a Salary Slip of employee, not cancelled, whose period meets from_date to to_date.
    testifield-hr only, on an Employee it may read and Testifield made."""
    hr._caller_is_hr_user()
    hr._ref(employee, "employee")
    start, end = _iso(from_date, "from_date"), _iso(to_date, "to_date")
    if end < start:
        frappe.throw(_("to_date is a date on or after from_date"))
    hr._employee_readable(employee)
    if not frappe.db.get_value("Employee", employee, "tf_ref"):
        frappe.throw(_("{0} is not an Employee Testifield made").format(employee))
    return {"slip": _slip(employee, from_date, to_date) or None}


def leave_guard(doc, method=None):
    """doc_events on Leave Application, before_submit and before_cancel: testifield-hr never grants or withdraws
    leave over a day a Salary Slip covers."""
    if frappe.session.user != hr.HR_USER:
        return
    start, end, employee = str(doc.get("from_date") or ""), str(doc.get("to_date") or ""), doc.get("employee")
    if not start or not end or not employee:
        frappe.throw(_("Leave Application {0}: no employee or dates to check against pay").format(doc.name), PaidPeriodError)
    slip = _slip(employee, start, end)
    if slip:
        frappe.throw(_("Leave Application {0}: Salary Slip {1} covers days from {2} to {3}; a person corrects a paid period").format(
            doc.name, slip, start, end), PaidPeriodError)


def guard(doc, method=None):
    """doc_events on Attendance, before_submit and before_cancel: testifield-hr never changes a paid day."""
    if frappe.session.user != hr.HR_USER:
        return
    day, employee = str(doc.get("attendance_date") or ""), doc.get("employee")
    # no day or no employee is never read as "no slip" (PR 558 security review)
    if not day or not employee:
        frappe.throw(_("Attendance {0}: no employee or date to check against pay").format(doc.name), PaidPeriodError)
    slip = _slip(employee, day, day)
    if slip:
        frappe.throw(_("Attendance {0}: Salary Slip {1} covers {2}; a person corrects a paid day").format(doc.name, slip, day),
                     PaidPeriodError)
