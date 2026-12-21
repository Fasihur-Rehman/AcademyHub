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

Fasih's pages that are ready to try:

- `/register`, `/login`, `/logout`, `/change-password`, `/dashboard`
- `/register-academy` and `/platform/registrations`
- `/academy/staff`
- `/pay/1` (uses Khizer's temporary enrollment list until his work is merged)
- `POST /mock-gateway/pay` and `POST /mock-gateway/refund`

Haseeb's public pages and Khizer's enrollment pages are still empty routers until those branches are merged. Browse links in the menu will open a "not found" page until then.

To build a Windows program after Python is installed:

```
.venv\Scripts\pyinstaller --noconfirm --onefile --name AcademyHub --add-data "app/templates;app/templates" --add-data "app/static;app/static" --add-data "app/schema.sql;app/schema.sql" run.py
```

Copy `dist\AcademyHub.exe` to a folder on a PC without Python. The first run writes `academyhub.db` and `secret.key` next to the exe. Set `ACADEMYHUB_DEMO_PASSWORD`, then run `seed.py` on a machine that has Python if you need sample accounts before packaging, or create accounts on the Register page.

Manual checks on a PC without Python: open the exe, register a student, log in, log out, register an academy, approve it as the platform admin, add a teacher, and open the pay page.

## Group Members

- Fasih Ur Rehman (Fasihur-Rehman) — shared foundation, accounts, academy approval, staff accounts, and integration
- Abdul Haseeb (Abdul-Haseeb-sec) — public browsing, courses, batches, teacher views, and board notices
- Muhammad Khizer (MuhammadKhizer78) — enrollment, payments, QR receipts, and gate verification

## Current Project Status

Fasih's Stage 1, Stage 2, and Stage 3 work is on `feature/fasih-module`. Students can register and log in. An academy can apply and a platform admin can approve or reject it. An approved academy can add staff. A mock payment gateway answers paid, declined, or slow. Notices are stored and shown on the dashboard. A background job every five minutes cancels old holds, retries unconfirmed payments, and sends pending notices.

Haseeb's course pages and Khizer's enrollment and receipt pages are not in this branch yet. Shared calls to `get_teacher_batches`, `record_payment`, `save_payment_attempt`, and `expire_old_holds` still use the `# TEMP` stand-ins from Step 0.

The computer used for this setup has Python 3.14. The project target remains Python 3.12, and the packages are pinned from the versions installed here.
