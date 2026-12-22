# AcademyHub

## Project Overview

AcademyHub is one website for academies and tuition centers in Peshawar. Students and parents can browse academies, courses, fees, timings, and free seats. A student enrolls and pays, and gate staff check a receipt that carries a QR code. Each academy manages its own courses, staff, batches, and students.

This is the Software Construction and Development semester project for Fasih Ur Rehman, Abdul Haseeb, and Muhammad Khizer at IM|Sciences Peshawar. The site is a Python program using FastAPI, Jinja2 pages, and SQLite. It is aimed at Windows 8.1 and later.

Create a virtual environment, install the pinned packages, and start the site:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run.py
```

On macOS or Linux, use `.venv/bin/pip` and `.venv/bin/python`. When `make` is available, the same steps are `make install`, `make run`, `make seed`, and `make test`.

Sample accounts come from `seed.py`. Set `ACADEMYHUB_DEMO_PASSWORD` first, or let the script ask for a password. That password is not stored in the repository. The session secret is read from `ACADEMYHUB_SECRET` or from a local `secret.key` file, which is also left out of Git.

Working pages ready to try:

- Accounts & platform (Fasih): `/register`, `/login`, `/logout`, `/change-password`, `/dashboard`, `/register-academy`, `/platform/registrations`, `/academy/staff`
- Online payment & mock gateway (Fasih): `/pay/{enrollment_id}`, `POST /mock-gateway/pay`, `POST /mock-gateway/refund`
- Enrollment, payments, QR receipts, verification & refunds (Khizer, completed by Fasih): `/enroll/{batch_id}`, `/my-courses`, `/enrollments/{id}/cancel`, `/frontdesk/walkin`, `/frontdesk/cash`, `/frontdesk/verify`, `GET /api/verify/{token}`, `/receipts`, `/receipts/{id}`, `/receipts/{id}/qr`, `/receipts/{id}/pdf`, `/academy/enrollments`, `/academy/enrollments/{id}`, `/academy/refunds`

Haseeb's public browsing, course, batch, teacher, timetable, class-list, and board-notice pages are still empty routers until his branch is merged.

To build a Windows program after Python is installed:

```
.venv\Scripts\pyinstaller --noconfirm --onefile --name AcademyHub --add-data "app/templates;app/templates" --add-data "app/static;app/static" --add-data "app/schema.sql;app/schema.sql" run.py
```

Copy `dist\AcademyHub.exe` to a folder on a PC without Python. The first run writes `academyhub.db` and `secret.key` next to the exe. Set `ACADEMYHUB_DEMO_PASSWORD`, then run `seed.py` on a machine that has Python if you need sample accounts before packaging, or create accounts on the Register page.

Manual checks on a PC without Python: open the exe, register a student, log in, log out, register an academy, approve it as the platform admin, add a teacher, enroll and pay (cash or online), check the QR receipt, verify it at the front desk, and review a refund.

## Group Members

- Fasih Ur Rehman (Fasihur-Rehman) — shared foundation, accounts, academy approval, staff accounts, mock gateway, notifications, integration, and remaining payment/verification/cancellation/refund fixes
- Abdul Haseeb (Abdul-Haseeb-sec) — public browsing, courses, batches, teacher views, timetables, class lists, and board notices
- Muhammad Khizer (MuhammadKhizer78) — enrollment, payments, QR receipts, and gate verification (Stage 1 and Stage 2 core)

## Current Project Status

Fasih's Stage 1, Stage 2, and Stage 3 work is on `feature/fasih-module`, merged together with Khizer's Stage 1 and Stage 2 work. All 90 automated tests pass after fixing the remaining gaps in Khizer's module (as Fasih):

- `record_payment` and `save_payment_attempt` now update matching `unconfirmed` rows in place instead of inserting duplicates.
- Receipt tokens use `secrets.token_hex(16)`.
- `verify_token` returns exact `result` values (`Valid`, `Payment Pending`, `Cancelled`, `Invalid`, `Other Academy`) without leaking student data for another academy, and `GET /api/verify/{token}` is implemented for front desk staff only.
- Walk-in registration (`/frontdesk/walkin`) checks existing students by normalized mobile number so staff can reuse an existing student or explicitly confirm registering a new sibling, and requires a class level for new students.
- `/academy/enrollments` (search, filter, detail, cancel), student cancellation (`/enrollments/{id}/cancel`), and `/academy/refunds` (cash hand-over, online mock gateway refund with retry on `approved_pending`/`failed`, and rejection with reason) are implemented.
- Navigation links in `base.html` and `/my-courses` now connect `/receipts`, `/pay/{id}`, `/enrollments/{id}/cancel`, and `/academy/refunds`.

Still waiting on Abdul Haseeb's module:

- Public catalog (`/`, `/academies`, `/academies/{id}`, `/courses/{id}`, `GET /api/academies`, `GET /api/courses/{course_id}`)
- Academy management (`/academy/profile`, `/academy/courses`, `/academy/batches`, `/academy/reports`)
- Teacher & schedule views (`/teacher/classes`, `/timetable`, `/frontdesk/class-lists`)
- Board notices scraping (`/notices`)
- Replacing the `# TEMP` stand-ins in `app/services/catalog.py` (`seats_left`, `get_batch`) and `app/services/teacher.py` (`get_teacher_batches`).

The computer used for this setup has Python 3.14. The project target remains Python 3.12, and the packages are pinned from the versions installed here.
