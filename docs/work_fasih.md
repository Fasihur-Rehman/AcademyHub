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

- `expire_old_holds` runs every five minutes while the site is open.
- Navigation already includes the shared links for every role.

## Stage 3 — mock gateway and notifications

Completed:

- UC-05 `/pay/{enrollment_id}` and `POST /mock-gateway/pay`. `send_to_gateway` uses `requests` on a worker thread and waits at most 60 seconds.
- `POST /mock-gateway/refund` and `send_refund_to_gateway`.
- Unconfirmed payments are checked again for up to 24 hours.
- UC-29 pending notices are marked sent, or failed after three tries. The dashboard lists the signed-in person's notices.

## Integration & remaining Khizer gaps (taken over as Fasih)

Completed on `feature/fasih-module` after merging Khizer's Stage 1 and Stage 2 branch (`85c9fb8`):

- Updated `app/services/payments.py` so `record_payment` and `save_payment_attempt` transition matching `unconfirmed` rows in place instead of inserting duplicate payment rows, and switched receipt tokens to `secrets.token_hex(16)`.
- Updated `tests/test_gateway.py` to seed real academy, course, batch, and enrollment rows instead of relying on Khizer's old `# TEMP` enrollment list.
- Added exact `result` statuses (`Valid`, `Payment Pending`, `Cancelled`, `Invalid`, `Other Academy`) to `verify_token` and added front-desk-only `GET /api/verify/{token}` in `app/routes/receipts.py` with safe database error handling and `Cache-Control: no-store`.
- Added `find_students_by_mobile` and `create_walkin_enrollment` so `/frontdesk/walkin` looks up existing students sharing a mobile number, requires class level for new students, checks free seats before creating a user, and lets staff reuse a student or confirm a new sibling.
- Built `/academy/enrollments` search, filters, detail view, and cancellation (UC-19), student cancellation confirmation flow (`/enrollments/{id}/cancel`, UC-13), and `/academy/refunds` with cash hand-over, online mock gateway calls, unreachable/retry handling, and rejection reasons (UC-20).
- Wired `/receipts` (student) and `/academy/refunds` (academy admin) into `base.html`, and linked `/pay/{id}` and `/enrollments/{id}/cancel` from `/my-courses`.
- Merged `main` (including Abdul Haseeb's PR #4, Khizer's PR #2, PR #5, and PR #6), resolved conflicts in `app/routes/receipts.py` and `tests/test_receipts.py`, mounted Haseeb's `reports` router in `app/main.py`, confirmed zero `# TEMP` markers remain, and passed all **154 tests**.

## Final step

Built and smoke-tested `dist\AcademyHub.exe` (28.7 MB) with PyInstaller locally (not committed to Git; `dist/`, `build/`, and `*.spec` are in `.gitignore`). Fixed the PyInstaller `--add-data` destination in `README.md` from `app/schema.sql;app/schema.sql` to `app/schema.sql;app` after the smoke test caught a `PermissionError` on startup. Verified in an isolated temp folder that the exe creates `academyhub.db` and `secret.key` next to itself, serves `/`, `/academies`, `/login`, `/register`, `/register-academy`, `/notices`, `/static/style.css`, and `/static/html5-qrcode.min.js`, and handles `POST /register` (303). Remaining: test the exe on a Windows PC without Python.
