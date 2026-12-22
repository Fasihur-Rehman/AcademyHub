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

All pages are integrated and ready to try:

- **Accounts & platform (Fasih):** `/register`, `/login`, `/logout`, `/change-password`, `/dashboard`, `/register-academy`, `/platform/registrations`, `/academy/staff`
- **Online payment & mock gateway (Fasih):** `/pay/{enrollment_id}`, `POST /mock-gateway/pay`, `POST /mock-gateway/refund`
- **Browsing, academy management, teacher views, reports & notices (Haseeb):** `/`, `/academies`, `/academies/{id}`, `/courses/{id}`, `/notices`, `/academy/profile`, `/academy/courses`, `/academy/batches`, `/academy/reports`, `/teacher/classes`, `/timetable`, `/frontdesk/class-lists`, `GET /api/academies`, `GET /api/courses/{course_id}`
- **Enrollment, payments, QR receipts, verification & refunds (Khizer, gaps and Stage 3 finished by Fasih):** `/enroll/{batch_id}`, `/my-courses`, `/enrollments/{id}/cancel`, `/frontdesk/walkin`, `/frontdesk/cash`, `/frontdesk/verify`, `GET /api/verify/{token}`, `/receipts`, `/receipts/{id}`, `/receipts/{id}/qr`, `/receipts/{id}/pdf`, `/academy/enrollments`, `/academy/enrollments/{id}`, `/academy/refunds`

To build a Windows program after Python is installed:

```
.venv\Scripts\pyinstaller --noconfirm --onefile --name AcademyHub --add-data "app/templates;app/templates" --add-data "app/static;app/static" --add-data "app/schema.sql;app" run.py
```

Copy `dist\AcademyHub.exe` to a folder on a PC without Python. The first run writes `academyhub.db` and `secret.key` next to the exe. Set `ACADEMYHUB_DEMO_PASSWORD`, then run `seed.py` on a machine that has Python if you need sample accounts before packaging, or create accounts on the Register page.

Manual checks on a PC without Python: open the exe, browse academies and courses, register a student, log in, register an academy, approve it as platform admin, add a teacher/course/batch, enroll and pay (cash or online), view and verify the QR receipt, test walk-in lookup, cancel and review a refund, and export a report.

## Group Members

- Fasih Ur Rehman (Fasihur-Rehman) — shared foundation, accounts, academy approval, staff accounts, mock gateway, notifications, integration, and remaining payment/verification/cancellation/refund work
- Abdul Haseeb (Abdul-Haseeb-sec) — public browsing, courses, batches, teacher views, timetables, class lists, reports, and board notices
- Muhammad Khizer (MuhammadKhizer78) — enrollment, payments, QR receipts, and gate verification (Stage 1 and Stage 2 core)

## Current Project Status

All three members' modules (Fasih, Abdul Haseeb, and Muhammad Khizer) are now merged together with zero `# TEMP` stand-ins remaining:

- All **154 automated tests pass** (`pytest -v`).
- Fasih's Stage 1–3 work, mock payment gateway, notifications, and background jobs are complete.
- Abdul Haseeb's browsing, course/batch management, real `seats_left`/`get_batch`/`get_teacher_batches`, teacher/timetable/class-list views, BISE Peshawar board notices scraper, profile, and CSV/PDF reports are merged and mounted (`reports` router mounted in `app/main.py`).
- Khizer's enrollment, cash payment, QR/PDF receipts, and verification UI are merged, along with the remaining fixes completed by Fasih (`unconfirmed` row updates in place, `secrets.token_hex(16)` tokens, exact `verify_token` `result` values, front-desk-only `GET /api/verify/{token}` with `Cache-Control: no-store`, walk-in mobile lookup & sibling confirmation, `/academy/enrollments`, student cancellation, and `/academy/refunds` with cash/online gateway retry).

Remaining before final submission:

- Test `dist\AcademyHub.exe` on a separate Windows PC without Python (already built and smoke-tested locally on this machine).

The computer used for this setup has Python 3.14. The project target remains Python 3.12, and the packages are pinned from the versions installed here.
