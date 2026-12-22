# Work log: Abdul Haseeb

Branch: `feature/haseeb-module`. Owner of academies, courses, batches, browsing, notices.

## Stage 1 (done)
- `seats_left`, `get_batch` (returns `None` for a missing batch, as the shared contract says).
- `search_academies`, `get_academy`, `get_course_details`: approved academies only, case-insensitive name, all filters together, "Not provided" and "Full" shown.
- `add_course`, `update_course`, `remove_course`: one message per problem; a course with enrollment history is hidden (`available = 0`), otherwise deleted with its empty batches.
- `add_batch`, `update_batch`, `close_batch`: teacher clash check across all academies (days, times and date ranges overlap), clash message names the other batch, capacity 1 to 500 and never below pending plus active seats, seat check and save in one `BEGIN IMMEDIATE` transaction.
- `get_teacher_batches`: batches whose end date is today or later.
- Pages: `/`, `/academies`, `/academies/{id}`, `/courses/{id}`, `/academy/courses`, `/academy/batches`; API: `GET /api/academies`, `GET /api/courses/{course_id}` (public fields only).

## Stage 2 (done)
- Done: `/teacher/classes` (own classes only, active students only), `/timetable`, `/frontdesk/class-lists` (own academy, name search), batch timing change notifies enrolled students after the save, board notices (`/notices`, `scrape_board_notices`, `save_notices`, `list_notices`, run with `asyncio.to_thread` and `wait_for`, last saved list shown if the site fails).
- Academy profile editing (`/academy/profile`): name, description, address, contact, working hours, programs, and a JPG/PNG logo up to 2 MB checked by file content and saved under a random name; logos are served from `/logos/{name}` so no shared file changed.

## Stage 3 (done)
- `enrollment_report` and `payment_report` (`/academy/reports`): date range with optional course and batch, counts by status, student rows, online and cash totals, refunds, net, transactions, a "no records" message, CSV (formula cells neutralised) and PDF (fpdf2) downloads. Course and batch filters must belong to the academy.

## Tests
`tests/test_batches.py`, `tests/test_courses.py`, `tests/test_notices.py`, `tests/test_profile_reports.py` (64 tests, no internet needed). Service coverage measured with pytest-cov (line coverage): catalog 99%, batch_rules 99%, teacher 100%, notices 97%.

## Notes for the team
- Khizer's `list_batch_students` and `list_student_enrollments` are still `# TEMP` on main until his branch is merged; my pages use them through the shared contract.
- `pytest-cov` was used only to measure coverage and is not in requirements.txt.
- BISE robots.txt has no crawl rules; the page was checked before writing the parser.
