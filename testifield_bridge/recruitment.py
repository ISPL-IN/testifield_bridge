"""Recruitment's two bridge parts (testifield#257; hr-lifecycle.md, Recruitment, 0.16).

1. Every Job Applicant is named by series, HR-APP-.YYYY.-.#####, whether the outbox or
   Desk makes it. Frappe HR v15's JobApplicant.autoname names one by its email_id, and
   an email as a record's key cannot be de-named; the class is overridden in hooks.py.
2. dename_applicant clears exactly the named personal fields of an applicant's
   recruitment documents once its retention date has passed. It cancels nothing and
   deletes no document. The CV files are kept until Ashish decides on removing them
   (an exception to "nothing hard-deleted", put to him by hr, 30 Nov).
"""
import frappe
from frappe import _

from testifield_bridge import hr

APPLICANT_SERIES = "HR-APP-.YYYY.-.#####"
DENAMED = "(de-named)"

# exactly what is cleared, per doctype: the field and the value it becomes. Everything
# else stays: the fact of the application, the referrer, the scores, the statuses.
CLEAR = {
    "Job Applicant": {"applicant_name": DENAMED, "email_id": None, "phone_number": None, "cover_letter": None,
                      "resume_attachment": None, "resume_link": None, "notes": None},
    "Employee Referral": {"first_name": DENAMED, "full_name": DENAMED, "last_name": None, "contact_no": None,
                          "email": None, "current_employer": None, "current_job_title": None, "resume": None,
                          "resume_link": None, "work_references": None, "qualification_reason": None},
    "Interview": {"interview_summary": None, "resume_link": None},
    "Interview Feedback": {"feedback": None},
    "Job Offer": {"applicant_name": DENAMED, "applicant_email": None},
}

try:
    from hrms.hr.doctype.job_applicant.job_applicant import JobApplicant as _JobApplicant
except ImportError:          # a site without Frappe HR never loads the Job Applicant class
    _JobApplicant = object


class JobApplicant(_JobApplicant):
    """Frappe HR's Job Applicant, named by series instead of by its email."""

    def autoname(self):
        from frappe.model.naming import make_autoname
        self.name = make_autoname(APPLICANT_SERIES, doc=self)


@frappe.whitelist()
def dename_applicant(job_applicant, tf_ref, tf_user):
    """Clear an applicant's personal fields after its retention date: testifield-hr only,
    for the Job Applicant carrying tf_ref, whose tf_retain_until has passed and from whom
    no Employee was made. Returns counts per doctype, never a value; a second run changes
    nothing."""
    from frappe.utils import getdate, today

    hr._caller_is_hr_user()
    hr._ref(job_applicant, "job_applicant")
    hr._ref(tf_ref, "tf_ref")
    hr._ref(tf_user, "tf_user")
    hr._readable("Job Applicant", job_applicant, "job_applicant")
    row = frappe.db.get_value("Job Applicant", job_applicant, ["tf_ref", "tf_retain_until", "employee_referral"], as_dict=True)
    if row is None:
        frappe.throw(_("Job Applicant {0} not found").format(job_applicant))
    if row.tf_ref != tf_ref:
        frappe.throw(_("Job Applicant {0} does not carry tf_ref {1}").format(job_applicant, tf_ref))
    if not row.tf_retain_until:
        frappe.throw(_("Job Applicant {0} has no retention date (tf_retain_until): nothing is de-named").format(job_applicant))
    if getdate(row.tf_retain_until) >= getdate(today()):
        frappe.throw(_("Job Applicant {0} is kept under retention until {1}").format(job_applicant, row.tf_retain_until))
    if frappe.get_meta("Employee").has_field("job_applicant") and frappe.db.exists("Employee", {"job_applicant": job_applicant}):
        frappe.throw(_("Job Applicant {0} joined: the record is the employee's, under the employee retention schedule").format(job_applicant))

    targets = {"Job Applicant": [job_applicant],
               "Employee Referral": [row.employee_referral] if row.employee_referral else []}
    for dt in ("Interview", "Interview Feedback", "Job Offer"):
        targets[dt] = frappe.get_all(dt, filters={"job_applicant": job_applicant}, pluck="name")

    stamp = f"de-named (retention) on {today()} by {tf_user}"
    out = {}
    for dt, names in targets.items():
        changed = 0
        for name in names:
            now = frappe.db.get_value(dt, name, list(CLEAR[dt]), as_dict=True)
            if all((getattr(now, f) or None) == v for f, v in CLEAR[dt].items()):
                continue                    # already de-named: nothing changes, no second comment
            # the documents are submitted, and Job Applicant's own checks need a name and an
            # email: set_value writes only these fields, and the comment is the change-log row
            frappe.db.set_value(dt, name, CLEAR[dt], update_modified=True)
            frappe.get_doc(dt, name).add_comment("Info", stamp)
            changed += 1
        out[dt] = changed
    # the CV files are kept until Ashish decides; only how many is reported
    out["files_kept"] = len(frappe.get_all("File", filters={
        "attached_to_doctype": ["in", list(targets)],
        "attached_to_name": ["in", [n for names in targets.values() for n in names]]}, pluck="name"))
    frappe.db.commit()
    return out
