# testifield_bridge

A small Frappe app installed on the ERPNext site that is a Testifield
instance's finance core (ADR-003). It is deliberately thin — ERPNext stays
unmodified; everything here is fixtures and a few whitelisted helpers:

- **Custom fields** `tf_ref` (the idempotency key Testifield stores on every
  document it creates, indexed, shown in the standard filter) and `tf_user`
  (who in Testifield caused the posting) on Project, Stock Entry, Purchase
  Receipt, Purchase Invoice, Sales Invoice, Journal Entry, Payment Entry,
  Warehouse, Cost Center and Purchase Order (0.1.29, testifield#399); `tf_ref` is
  unique on each since 0.1.33, where no two documents already share one (the
  error log names a doctype that waits, never a document; documents stored with
  an empty `tf_ref` make it wait too, and nothing is rewritten). Purchase
  Order Item carries `tf_line`, read-only and kept on amend: the Testifield
  order line a row is, so a receipt line finds its order row by id.
- **Webhooks** on those doctypes (after insert, on submit, on cancel, on
  update after submit), posting a JSON body to Testifield and signing it with
  the shared secret (`X-Frappe-Webhook-Signature`, base64 HMAC-SHA256). The
  URL and the secret are set at install by `setup.point_webhooks`, never
  kept in the fixtures. Purchase Order and Purchase Invoice (0.1.33,
  testifield#484), and Sales Invoice, Payment Entry, Stock Entry and Purchase
  Receipt (0.1.34, testifield#564), send only for a document Testifield made
  (`doc.tf_ref`), and only their own field list, never a party's contacts or
  addresses or an item row. Journal Entry sends its whole document for every
  journal, Desk's included, as Testifield raises a journal made outside it;
  Project, Warehouse and Cost Center carry no party.
- **An integration user** with the least roles Testifield's posting map
  needs (`setup.make_integration_user`), whose API key and secret Testifield
  keeps in its server environment. It has no password and no person signs in
  to Desk as it (`submit_unchanged` trusts that its drafts are Testifield's own);
  `make_integration_user` refuses one that has a password, and so does
  `submit_unchanged` for a caller that has one.
- `api.ping` and `api.find_by_tf_ref`, whitelisted, for the test exchange.
- `api.submit_unchanged(doctype, name, tf_ref, modified)` (0.1.33, testifield#484), POST: submits a draft
  of a doctype the posting map writes only while it carries that `tf_ref` and that modified time (the one the
  adapter read before comparing), with the row locked from the read to the submit and under the caller's own
  submit permission. A submitted one is returned as it is; a cancelled or edited one is refused
  (`ChangedSinceComparedError`, a validation, for a person).
- `api.cancel_unchanged(doctype, name, tf_ref, modified)` (0.1.34, testifield#564), POST: the same guards for a
  cancel. It cancels a submitted document only while it carries that `tf_ref` and the modified time the adapter
  read just before; anything that moved it since is refused for a person. A cancelled one is returned; a draft is
  refused.
- `api.amend_order(name, tf_ref, new_tf_ref, modified, items, tf_user)` (0.1.37, testifield#402), POST,
  `testifield@erp.internal` only: amends a submitted Purchase Order with a receipt or a bill against it, under the
  same guards as a cancel and the caller's write permission. ERPNext's Update Items changes quantities, rates and
  by-dates and adds lines; the order carries `new_tf_ref` before Update Items saves it (so its webhook names the
  new one), each new line its `tf_line`, and a comment names who asked. Refused for a person
  (`AmendRefusedError`), and nothing kept: a line left out; a line's item, unit, warehouse or description changed;
  a quantity below what was received or billed on the line (billed: submitted invoice lines against it, by
  stock quantity, returns aside); a line without an item, a quantity not above nothing, a negative rate; another order already under
  `new_tf_ref`; an added line Update Items put in another warehouse; a rate changed on a line received or billed.
  The refs the order carried before are kept in `tf_supersedes`, one a line. An order already carrying
  `new_tf_ref` is returned.
- `api.order_superseding(tf_ref)` (0.1.37), POST, `testifield@erp.internal` only: the Purchase Order that once
  carried `tf_ref` (its `tf_supersedes`), or null, so a retry of an older version never makes a second order.
- **An amendment guard** (0.1.37): a Purchase Order whose `amended_from` is still submitted is never submitted,
  so a draft an amendment left for a person cannot stand beside the order it replaces.
- `setup.make_sandbox_fixtures` for a sandbox: a company, a supplier, an
  item, a warehouse, a cost centre.

## Install (on a bench)

```
bench get-app /path/to/testifield_bridge          # or the public repository, once published
bench --site <site> install-app testifield_bridge
bench --site <site> execute testifield_bridge.setup.make_integration_user --kwargs '{"email": "testifield@erp.internal"}'
bench --site <site> execute testifield_bridge.setup.point_webhooks --kwargs '{"url": "https://<instance>/api/finance/webhook", "secret": "<shared secret>"}'
```

`ops/erpnext/site-setup.sh` runs these for the Docker sandbox.

Licence: GPL-3.0 (see license.txt). Trademark: this app is not ERPNext and
does not use the Frappe or ERPNext marks in its own name or branding.

## Release

A release is a pull request from `release/X.Y.Z` into `main` that sets
`__version__` to X.Y.Z. When Ashish merges it with his approving review of its
head commit, `tag-release.yml` tags `vX.Y.Z` on that head commit and makes the
GitHub release; testifield pins the tag in `ops/erpnext/apps.json` and the
commit in `ops/erpnext/bridge.commit`. It refuses, and says why, when the
approval is missing or is of an older commit, the version differs, or the tag
already exists. The decision's test: `python3 -B -I -m unittest discover -s .github/scripts` (`-B`: no compiled caches, which box-up's bridge-check refuses).

## Sandbox check

`sandbox_check.bridge_guards_check` (0.1.35, testifield#584), sandbox only: on the site's own ERPNext and
Frappe HR, whether `attendance.paid_slip` names a draft Salary Slip, whether testifield-hr's Attendance and
approved leave on that day are refused (`PaidPeriodError`), whether two Journal Entries without `tf_ref` save
under the unique index, and which finance doctypes lack the index or which trimmed webhooks lack the
`doc.tf_ref` condition. Everything it makes is rolled back but its fixtures (the test Employee, and the sandbox
Holiday List and Leave Type where missing); one JSON line, no person.

`sandbox_check.gratuity_submit_check` (sandbox only, testifield#217) shows the
Gratuity submit path on a sandbox:
- a plain HR Manager's own submit is refused;
- testifield-hr submits the same draft through `hr.submit_gratuity`;
- the submitted one is cancelled again (never deleted): the books net to zero, and each
  run leaves one submitted-and-cancelled gratuity.

It runs only where the site's own config has `tf_sandbox: 1`, which testifield's
`site-setup.sh` sets where `TF_SANDBOX=1`. It makes a test employee and the salary data a gratuity needs, all named
"TF Sandbox …". testifield's `ops/erpnext/gratuity-check.sh` runs it on the box.
`sandbox_check.disable_test_user` disables its HR Manager test user, which testifield's
`site-setup.sh` runs on every sandbox box-up. The check cancels only its own gratuities:
its `tf_ref` prefix, its `tf_user` and the sandbox company.

## The Employee sync

On a site with Frappe HR (testifield#278; Testifield's spec `finance-core-bridge.md`, *The Employee sync*):
- **`employee.upsert_employee(tf_ref, tf_user, fields, expected=None)`**, called by `testifield-hr` only. It makes or finds one Employee per Testifield worker, keyed on `tf_ref`.
  - **Create.** Without `expected`, `fields` holds `first_name`, `company`, `date_of_joining` and, optionally, `tf_trade` and `tf_category`.
    - A repeat with the same `tf_ref` returns the existing Employee and writes nothing. A named lock and the unique `tf_ref` make overlapping calls produce one.
    - `gender` and `date_of_birth` are left for HR to enter in Desk, and are never sent.
    - Every other mandatory field on the site must be set, conditional ones included (Frappe's own check is asked first), or the call is refused.
    - Each value is checked before anything is written: the name trimmed and never blank, the name, trade and category at most 140 characters with no control or format character, line or paragraph separator (the Indic joiners allowed) and no `<` `>`; `tf_user` stays who made the Employee, and a change names its actor in an Info comment, and the date of joining an ISO date.
  - **Change.** With `expected` (the values Testifield last saw), it changes only `first_name`, `tf_trade` and `tf_category`.
    - If Desk changed one of them since, it writes nothing and raises `EmployeeConflict`, naming the fields only.
    - A retried change is a no-op.
    - It needs write permission on the Employee, reads the row for update, and writes the fields with `set_value`: no full save, so no Employee hooks (a linked Desk user's roles are left alone) and no Version row keeping an earlier name. An Info comment naming the fields and the actor is the change log.
- `tf_trade` and `tf_category` are custom fields on Employee, read-only in Desk.
- **Webhooks back** (testifield#279):
  - The Employee's body carries exactly twelve fields: designation, department, grade, reports_to, date_of_joining, relieving_date, status, first_name, tf_trade, tf_category, date_of_birth and gender. It never carries bank, PAN, UAN, ESI, salary or address. As for every HR doctype, it is sent only for an Employee carrying a `tf_ref`.
  - A Salary Structure Assignment sends `employee`, `salary_structure` and `tf_employee_ref`, never `base` or an amount, so Testifield can run its wage test on a structure assigned in Desk. It is sent on submit and cancel only, and only for an Employee Testifield made: `tf_employee_ref` is a read-only field that Frappe fetches from the Employee's `tf_ref` on each save. The webhook's condition is `doc.get("tf_employee_ref")`, which reads a missing field as empty rather than failing the submit. A webhook condition can't look up the Employee.
- **The numbers** (0.1.38, testifield#281; the spec's *The Employee sync*, 3):
  - **`employee.set_employee_numbers(employee, tf_ref, tf_user, numbers)`**, POST, `testifield-hr` only, writes any of `bank_name`, `bank_ac_no`, `ifsc_code`, `pan_number`, `uan` and `esi_no` on the Employee carrying `tf_ref`, under the Employee's lock. Each value's form is checked first (PAN `AAAAA9999A`, IFSC `AAAA0XXXXXX`, UAN 12 digits, the ESI Insurance Number exactly 10 digits, an account number 9 to 18 digits), and a refusal names the kind only, never the value. It needs read and write on the Employee and write at the numbers' permission level. It writes with `set_value`, so no Version row or webhook holds a number, adds one Info comment naming each kind with its last four and who, and returns the keys set only. A database error goes back as its class only.
  - Any failure inside (a lock timeout, the database) is rolled back and refused by its class alone, raised outside the handler; a missing argument is its own refusal, never a 500, so no Error Log row or traceback keeps a number.
  - `uan` and `esi_no` are custom fields on Employee. All six fields are at permission level 1 on the Employee (a Property Setter each), read and written by HR Manager only (Ashish, 25 Dec); the HR set-up refuses a site where another role holds that level, and after a migrate it logs the class and goes on. The Employee's `provident_fund_account` and `iban` go to level 1 too, and so do a Salary Slip's copies of the bank name and account number (`bank_name`, `bank_account_no`), HR Manager reading them (Ashish, 25 Dec). A Desk edit's Version row keeps none of these fields (`version_without_numbers`, before_insert on Version), and the HR set-up strips them from an Employee's or a Salary Slip's earlier Version rows (`strip_number_history`, every other change kept; it reports a count). Frappe blanks a level-1 field on a save by anyone without write at that level, a Payroll Entry's run included, so the slip's bank name and account number are copied again from the Employee after each save and submit (`slip_bank_from_employee`): the bank remittance always has the account. **Check on the sandbox before a live payroll:** a Payroll Entry run as HR User and as HR Manager, its slips' `bank_account_no` and the Bank Remittance report.
- **Letters** (testifield#283; the spec's *The Employee sync*, 5):
  - `letters.setup_letters(templates)` makes one print format per letter per template version, named `TF <label> <version>`, for the offer (Job Offer), appointment (Appointment Letter), increment (Employee Promotion) and full and final (Full and Final Statement) letters. It never edits one that exists: a new wording is a new version; an existing one that is not the frame fails the load, naming it. A template must name every field the letter's frame prints, and each must come from the document (and exist on the site's doctype) or be on the letter's sent list, or the load fails naming the letter and field; no sent field may name pay; a label is plain words and a version a whole number.
  - **`letters.letter_pdf(doctype, name, tf_ref, tf_user, print_format, fields)`**, called by `testifield-hr` only, renders the document carrying `tf_ref` in a TF print format for its doctype, with exactly the letter's sent fields (text, at most 140 characters, no control characters or `<` `>`), and returns the PDF (base64) and the SHA-256 of the rendered HTML. It refuses a TF format whose html is not the frame it was made with (edited in Desk, or made by hand), a draft or cancelled document of a submittable doctype, a rejected Job Offer, and a render missing a sent value in its own marked place. It renders the frame it has just checked, never a second read of the format, and a sent value may not be blank. Every pay figure is printed from the document only; the PDF carries it to Testifield, which hands it on and keeps only the hash and the version. Every value is escaped where it is printed. It writes nothing.
- No error names a person or a value.

## The HR masters from the pack

On a site with Frappe HR (testifield#400): **`fixtures.load_fixtures(records, company, role_map, earned_leave)`**, run by `bench execute` only (not whitelisted, System Manager), loads the fixtures `ops/erpnext/hr-fixtures/build.mjs` makes. These are Department, Employee Grade, Leave Type, Expense Claim Type, Salary Component, Skill, Interview Type, the onboarding and separation templates, and Interview Round.
- **Fields.** It adds `tf_ref` (unique) on those ten doctypes, `tf_statutory` on Leave Type and `tf_wage` on Salary Component.
- **Matching.** Every record is matched on `tf_ref`, never on its name. A record that already holds the name a row wants, without that `tf_ref`, stops the load, and a person links or renames it.
- **Changes to records the site holds** are live pay and leave rules, so they are written only with `apply_changes`. Without it they are reported (`pending`: each `tf_ref`, its fields, and a rename's old and new name), and nothing on an existing record is written. Even without it, a record the site lacks is made and the custom fields are added: `pending` lists only changes to records the site holds. An owner role may not be mapped to System Manager or Administrator.
- **Label changes.** With `apply_changes`, a changed label renames the record (`frappe.rename_doc`), so its links follow. A template, named by series, changes in place.
- **Links.** An Interview Round's type and skills are resolved through the `tf_ref` of the record in the same file that they name.
- **Plain text.** Labels and descriptions are loaded as plain text, with tags stripped.
- **Company and roles.**
  - Department takes the company: the site's only one, or the one named. A Department carrying the `tf_ref` for another company is refused, so each site holds one company's masters.
  - Each activity's owner (`Owner: hr.`) becomes the role the role map gives. An unmapped owner stops the load.
- **Earned leave.** Its frequency and rounding are the company's to give, never guessed. Without them the load stops.
- **Nothing deleted.** A row marked disabled is disabled where the doctype has the field. A record the file omits is left as it is.
- **One check, one transaction.** The whole file is checked before anything is written, so a refusal writes nothing, not even the custom fields, which are added just before the first record. The records then load in one transaction. A second load of the same file reports zero changes.

## Attendance and leave

On a site with Frappe HR (testifield#444; Testifield's spec `finance-core-bridge.md`, *Attendance and leave*):
- **Holiday List** carries `tf_ref`, like the other HR doctypes, unique where the data allows.
- **Webhooks back, for every one** (Desk's included):
  - a Leave Application on submit and cancel, carrying exactly name, employee, leave_type, from_date, to_date, half_day, half_day_date, total_leave_days, status, docstatus and tf_ref, and never the reason, the balance or the approver's name;
  - a Holiday List on save, carrying its name, dates, weekly_off and tf_ref, with each holiday as its date and weekly_off only.
  - An event an earlier release sent on is switched off, never deleted.
- **`leave.leave_balance(employee, leave_type, from_date, to_date)`**, POST, `testifield-hr` only: the balance Frappe HR's `get_leave_balance_on` gives, as one number. It refuses an Employee `testifield-hr` may not read, an unknown Leave Type, or a date not in ISO form.
- **`attendance.paid_slip(employee, from_date, to_date)`** (0.1.33, testifield#484), POST, `testifield-hr` only: the name of a Salary Slip of the Employee, draft or submitted, whose period meets the dates, or null. Read from the database, so `testifield-hr` needs no read of Salary Slip; refused for an Employee it may not read or Testifield did not make.
- **An Attendance guard** (0.1.33): `testifield-hr` never submits or cancels an Attendance on a day such a slip covers (`PaidPeriodError`, a validation, for a person); the check is in the same transaction as the act. A person in Desk is not held.
- **And a leave guard** (0.1.36, testifield#589): `testifield-hr` never submits or cancels a Leave Application whose dates such a slip covers. Frappe HR makes a leave's On Leave Attendance with validation skipped, which skips the before-hooks, so the Attendance guard alone missed it (the sandbox check, 21 Dec); the Attendance guard now runs on submit and cancel too.
- **`hr.payroll_based_on_attendance()`** sets Payroll Settings to pay on Attendance, where attendance is pushed (`hr-setup.sh`).
- **`sandbox_check.attendance_leave_check`**, sandbox only, records on this site's hrms:
  - payroll_based_on;
  - whether a leave draft over a pushed Present day is refused;
  - whether an approved leave makes On Leave attendance;
  - what Attendance refuses (a future date, an inactive Employee, a date before joining).
  It cancels everything it made and prints one JSON line.

## Recruitment

On a site with Frappe HR (testifield#257):
- **Applicant names.** Every Job Applicant is named `HR-APP-.YYYY.-.#####`, whether Testifield or Desk makes it. Frappe HR otherwise names one by its email, and an email as a record's key could never be de-named (`override_doctype_class`).
- **Retention date.** A Job Applicant carries `tf_retain_until`, set by Testifield.
- **`recruitment.dename_applicant(job_applicant, tf_ref, tf_user, retain_until)`**, called by `testifield-hr` only, once that date has passed and if no Employee was made from the applicant:
  - `retain_until` is the date Testifield holds; any HR role can write `tf_retain_until` through the API, so the call is refused unless the two are equal.
  - It refuses a Job Applicant not named by series (one made before 0.1.18 keeps its email in its key and in every link to it).
  - The Job Applicant is read for update. The joined check is the last before the first write, and runs again before the commit: an Employee made meanwhile rolls the whole call back.
  - `tf_user` is at most 140 characters, without control characters or `<` `>`.
  - It clears exactly the listed personal fields of the applicant's Job Applicant, Employee Referral, Interviews, Interview Feedback and Job Offers.
  - It cancels nothing and deletes no document.
  - Each document it touches gets an Info comment holding no personal value.
  - It refuses the whole call if `testifield-hr` may not read any document it would write, or if it cannot tell whether the applicant joined.
  - The CV files, the change history Frappe keeps (Version rows, which hold the earlier name and email) and the emails to or from the applicant (Communication rows) are kept and counted: Ashish decided on 30 Nov to delete nothing.
