"""Leave through the bridge (testifield#444; finance-core-bridge.md, Attendance and leave).

leave_balance: the balance Frappe HR holds for an Employee, a Leave Type and dates, read for the leave card and
the rule. Testifield shows it and never stores it. One number back, nothing else.
"""
import datetime

import frappe
from frappe import _

from testifield_bridge import hr


def _iso(value, what):
    if not isinstance(value, str):
        frappe.throw(_("{0} is a date in YYYY-MM-DD form").format(what))
    try:
        d = datetime.date.fromisoformat(value)
    except ValueError:
        frappe.throw(_("{0} is a date in YYYY-MM-DD form").format(what))
    if d.isoformat() != value:
        frappe.throw(_("{0} is a date in YYYY-MM-DD form").format(what))
    return d


@frappe.whitelist(methods=["POST"])
def leave_balance(employee, leave_type, from_date, to_date):
    """The balance of leave_type for employee over from_date to to_date, as get_leave_balance_on gives it.
    testifield-hr only, on an Employee it may read and Testifield made, and a Leave Type that exists."""
    hr._caller_is_hr_user()
    hr._ref(employee, "employee")
    hr._ref(leave_type, "leave_type")
    start, end = _iso(from_date, "from_date"), _iso(to_date, "to_date")
    if end < start:
        frappe.throw(_("to_date is a date on or after from_date"))
    hr._employee_readable(employee)
    # only an Employee Testifield made, as the leave webhook (testifield PR 458 security review)
    if not frappe.db.get_value("Employee", employee, "tf_ref"):
        frappe.throw(_("{0} is not an Employee Testifield made").format(employee))
    if not frappe.db.exists("Leave Type", leave_type):
        frappe.throw(_("{0} is not a Leave Type on this site").format(leave_type))
    from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
    return {"balance": float(get_leave_balance_on(employee, leave_type, from_date, to_date=to_date))}
