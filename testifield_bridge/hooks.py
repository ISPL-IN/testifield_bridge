app_name = "testifield_bridge"
app_title = "Testifield Bridge"
app_publisher = "INOV IT Solutions Private Limited"
app_description = "tf_ref and tf_user fields, signed webhooks and an integration user for a Testifield instance's finance core"
app_email = "dev@inovit.in"
app_license = "GPL-3.0"
required_apps = ["erpnext"]

# Everything this app adds to the site is a fixture, exported here, so a
# fresh site gets the same fields and webhooks and a migrate re-applies them.
fixtures = [
    {"dt": "Custom Field", "filters": [["name", "like", "%-tf_%"]]},
    {"dt": "Property Setter", "filters": [["name", "like", "%tf_%"]]},
    {"dt": "Webhook", "filters": [["name", "like", "TF %"]]},
]

after_install = "testifield_bridge.setup.after_install"
after_migrate = "testifield_bridge.setup.after_migrate"

# Job Applicants named by series, never by their email (testifield#257): an email as a
# record's key cannot be de-named. Loaded only where Frappe HR is installed.
override_doctype_class = {"Job Applicant": "testifield_bridge.recruitment.JobApplicant"}

# testifield-hr never submits or cancels an Attendance on a day a Salary Slip covers (testifield#484): the check is
# in the same transaction as the act. Harmless where Frappe HR is not installed (no Attendance doctype).
# 0.1.36 (testifield#589): on_submit and on_cancel too, which Frappe runs even for an Attendance inserted with
# validation skipped (Frappe HR's On Leave days); and the leave itself.
doc_events = {
    "Attendance": {
        "before_submit": "testifield_bridge.attendance.guard",
        "before_cancel": "testifield_bridge.attendance.guard",
        "on_submit": "testifield_bridge.attendance.guard",
        "on_cancel": "testifield_bridge.attendance.guard",
    },
    # testifield#402: an amendment's draft is never submitted while the order it amends stands
    "Purchase Order": {
        "before_submit": "testifield_bridge.api.order_guard",
    },
    # testifield#281: a Desk edit's Version row never keeps an Employee's bank, PAN, UAN or ESI number
    "Version": {
        "before_insert": "testifield_bridge.employee.version_without_numbers",
    },
    # testifield#281: the slip's bank copies, hidden at level 1, are filled again from the Employee after a save
    "Salary Slip": {
        "on_update": "testifield_bridge.employee.slip_bank_from_employee",
        "on_submit": "testifield_bridge.employee.slip_bank_from_employee",
    },
    "Leave Application": {
        "before_submit": "testifield_bridge.attendance.leave_guard",
        "before_cancel": "testifield_bridge.attendance.leave_guard",
    },
}
