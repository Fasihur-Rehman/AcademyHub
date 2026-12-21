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

Not done yet:

- Register, login, logout, and the role dashboards (UC-01, UC-11).
- Academy registration and approval (UC-15, UC-24).
- Staff accounts (UC-17).
- The mock gateway and notification sender (UC-05, UC-29).
- Packaging the Windows program.
