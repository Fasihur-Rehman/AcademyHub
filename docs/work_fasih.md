# Work log: Fasih Ur Rehman

This file records the AcademyHub work actually completed by Fasih Ur Rehman. It is the source for the team work-distribution summary.

## Step 0 — shared skeleton

Completed:

- Project layout, `.gitignore`, `Makefile`, and `requirements.txt` with pinned packages.
- `schema.sql` for every shared table, with fixed-value checks and foreign keys.
- `database.get_connection`, `database.init_db`, and `database.log_action`.
- Shared errors, validators, `times_overlap`, template setup, `resource_path`, and `data_path`.
- `require_role` and `get_academy_id`.
- `create_user`, `list_teachers`, and `notify`.
- Empty routers for Fasih, Haseeb, and Khizer.
- Temporary shared functions for Haseeb and Khizer, marked `# TEMP`.
- `seed.py` for one platform admin, one approved academy, a teacher, a front desk user, one course, one batch, and one student. The demo password is not committed.
- Tests in `test_validators.py`, `test_accounts.py`, and `test_gateway.py`.
- README rewritten for AcademyHub. The three sections are Project Overview, Group Members, and Current Project Status.

## Stage 1 — accounts, approval, staff

Completed:

- UC-01 student registration at `/register`.
- UC-11 login, logout, change password, 15 minute lock after five failures, idle timeout, and a dashboard per role.
- UC-15 academy registration at `/register-academy`, including area and a document of at most 5 MB.
- UC-24 approve or reject an academy, with an audit row and a notice.
- UC-17 staff accounts at `/academy/staff`. A new person gets a temporary password shown once. An existing teacher is linked after confirmation. A teacher with a class at that academy cannot be deactivated.

## Stage 2 — background jobs

Completed:

- `expire_old_holds` runs every five minutes while the site is open. Khizer's real function will replace the `# TEMP` stand-in when it is merged.
- Navigation already includes the shared links for every role.

## Stage 3 — mock gateway and notifications

Completed:

- UC-05 `/pay/{enrollment_id}` and `POST /mock-gateway/pay`. `send_to_gateway` uses `requests` on a worker thread and waits at most 60 seconds.
- `POST /mock-gateway/refund` and `send_refund_to_gateway`.
- Unconfirmed payments are checked again for up to 24 hours.
- UC-29 pending notices are marked sent, or failed after three tries. The dashboard lists the signed-in person's notices.

## Final step

Not packaged as an `.exe` in Git. The PyInstaller command is in the README. After Haseeb and Khizer merge, remove leftover `# TEMP` stand-ins and walk the full journey again.
