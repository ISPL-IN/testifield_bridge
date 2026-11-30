"""Recruitment's two bridge parts (testifield#257; hr-lifecycle.md, Recruitment, 0.16).

1. Every Job Applicant is named by series, HR-APP-.YYYY.-.#####, whether the outbox or
   Desk makes it. Frappe HR v15's JobApplicant.autoname names one by its email_id, and
   an email as a record's key cannot be de-named; the class is overridden in hooks.py.
2. dename_applicant clears exactly the named personal fields of an applicant's
   recruitment documents once its retention date has passed. It cancels nothing and
   deletes no document. The CV files and the change history are kept: Ashish decided on
   30 Nov to delete nothing, "nothing hard-deleted" holding here too.
"""
import re

import frappe
from frappe import _

from testifield_bridge import hr

APPLICANT_SERIES = "HR-APP-.YYYY.-.#####"
DENAMED = "(de-named)"
SERIES_NAME = re.compile(r"HR-APP-[0-9]{4}-[0-9]{5}\Z")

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

def _base(importer=None, installed=None):
    """Frappe HR's JobApplicant to subclass. Only where Frappe HR is not installed at all does
    this fall back to a bare class (such a site never loads Job Applicant); where it is, a
    failed import is raised, never hidden behind a class that would break every save (PR 269
    review)."""
    import importlib
    import importlib.util
    importer = importer or importlib.import_module
    installed = installed or (lambda: importlib.util.find_spec("hrms") is not None)
    try:
        return importer("hrms.hr.doctype.job_applicant.job_applicant").JobApplicant
    except ImportError:
        if installed():
            raise
        return object


class JobApplicant(_base()):
    """Frappe HR's Job Applicant, named by series instead of by its email."""

    def autoname(self):
        from frappe.model.naming import make_autoname
        self.name = make_autoname(APPLICANT_SERIES, doc=self)


def _tf_user(value):
    """The Testifield user named in the comment on five documents: the length of the field
    that holds it (140), no control character and no markup (PR 269 review)."""
    hr._ref(value, "tf_user")
    if len(value) > 140 or any(ord(c) < 32 or ord(c) == 127 or c in "<>" for c in value):
        frappe.throw(_("tf_user must be at most 140 characters, without control characters or < >"))
    return value


@frappe.whitelist()
def dename_applicant(job_applicant, tf_ref, tf_user, retain_until):
    """Clear an applicant's personal fields after its retention date: testifield-hr only,
    for the Job Applicant carrying tf_ref, whose tf_retain_until is the retain_until
    Testifield holds and has passed, and from whom no Employee was made. Returns counts per
    doctype, never a value; a second run changes nothing."""
    from frappe.utils import getdate, today

    hr._caller_is_hr_user()
    hr._ref(job_applicant, "job_applicant")
    # one named by its email (made before 0.1.18) keeps the email in its key and in every link
    # to it: clearing email_id would report a de-naming that left it there (PR 269 review)
    if not SERIES_NAME.match(job_applicant):
        frappe.throw(_("Job Applicant {0} is not named by series ({1}): nothing is de-named until it is renamed").format(job_applicant, APPLICANT_SERIES))
    hr._ref(tf_ref, "tf_ref")
    _tf_user(tf_user)
    hr._ref(retain_until, "retain_until")
    expected = getdate(retain_until)
    hr._readable("Job Applicant", job_applicant, "job_applicant")
    # read for update: the row stays locked until the commit (PR 269 review)
    row = frappe.db.get_value("Job Applicant", job_applicant, ["tf_ref", "tf_retain_until", "employee_referral"],
                              as_dict=True, for_update=True)
    if row is None:
        frappe.throw(_("Job Applicant {0} not found").format(job_applicant))
    if row.tf_ref != tf_ref:
        frappe.throw(_("Job Applicant {0} does not carry tf_ref {1}").format(job_applicant, tf_ref))
    if not row.tf_retain_until:
        frappe.throw(_("Job Applicant {0} has no retention date (tf_retain_until): nothing is de-named").format(job_applicant))
    # any HR role can write tf_retain_until through the API: only the date Testifield set and
    # still holds lets an erasure through (PR 269 review)
    if getdate(row.tf_retain_until) != expected:
        frappe.throw(_("Job Applicant {0}: tf_retain_until on the site is not the retention date Testifield holds: nothing is de-named").format(job_applicant))
    if getdate(row.tf_retain_until) >= getdate(today()):
        frappe.throw(_("Job Applicant {0} is kept under retention until {1}").format(job_applicant, row.tf_retain_until))
    # fail closed: without the field there is no telling whether the applicant joined (PR 269 review)
    if not frappe.get_meta("Employee").has_field("job_applicant"):
        frappe.throw(_("Employee has no job_applicant field on this site, so it cannot tell whether {0} joined: nothing is de-named").format(job_applicant))

    targets = {"Job Applicant": [job_applicant],
               "Employee Referral": [row.employee_referral] if row.employee_referral else []}
    for dt in ("Interview", "Interview Feedback", "Job Offer"):
        targets[dt] = frappe.get_all(dt, filters={"job_applicant": job_applicant}, pluck="name")

    # every document it will write must be one testifield-hr may read (company, User
    # Permissions), checked before the first write, so a refusal changes nothing (PR 269 review)
    for dt, names in targets.items():
        for name in names:
            hr._readable(dt, name, "job_applicant")

    # the last check before the first write, so an Employee made meanwhile is seen (PR 269 review)
    _not_joined(job_applicant)

    stamp = f"de-named (retention) on {today()} by {tf_user}"
    # any failure from the first write on (an Employee made meanwhile, or an error part-way
    # through) rolls every write back, in a web request or not (PR 269 reviews)
    try:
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
        # what still holds the person and is kept (Ashish, 30 Nov: delete nothing), counted so the
        # result never reads as complete: the CV files, the change history Frappe keeps (an earlier
        # name, email or feedback text is in a Version), and the emails to or from the applicant
        every = [n for names in targets.values() for n in names]
        out["files_kept"] = len(frappe.get_all("File", filters={
            "attached_to_doctype": ["in", list(targets)], "attached_to_name": ["in", every]}, pluck="name"))
        out["versions_kept"] = len(frappe.get_all("Version", filters={
            "ref_doctype": ["in", list(targets)], "docname": ["in", every]}, pluck="name"))
        out["communications_kept"] = len(frappe.get_all("Communication", filters={
            "reference_doctype": ["in", list(targets)], "reference_name": ["in", every]}, pluck="name"))
        # the lock is on the Job Applicant only: an Employee made during the writes undoes them all
        _not_joined(job_applicant)
    except Exception:
        frappe.db.rollback()
        raise
    frappe.db.commit()
    return out


def _not_joined(job_applicant):
    # a locking read: a plain one sees the transaction's snapshot (REPEATABLE READ), not an
    # Employee committed since (PR 269 review)
    if frappe.db.get_value("Employee", {"job_applicant": job_applicant}, "name", for_update=True):
        frappe.throw(_("Job Applicant {0} joined: the record is the employee's, under the employee retention schedule").format(job_applicant))
