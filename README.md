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

## Group Members

- Fasih Ur Rehman (Fasihur-Rehman) — shared foundation, accounts, academy approval, staff accounts, and integration
- Abdul Haseeb (Abdul-Haseeb-sec) — public browsing, courses, batches, teacher views, and board notices
- Muhammad Khizer (MuhammadKhizer78) — enrollment, payments, QR receipts, and gate verification

## Current Project Status

The shared skeleton is in place on the `feature/fasih-module` branch. It includes the database schema, connection and audit helpers, role checks, validators, the page layout, empty routers for every team member, and temporary stand-ins for Haseeb's and Khizer's shared functions. Register, login, academy approval, and staff pages are the next work. The mock payment gateway and notification sender come after that.

The computer used for this setup has Python 3.14. The project target remains Python 3.12, and the packages are pinned from the versions installed here.

The requirements file already in the repository still describes an earlier robot-configurator idea. AcademyHub follows the team work-division documents, not that draft.
