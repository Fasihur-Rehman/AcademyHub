# Work log: Abdul Haseeb

This log records the Haseeb-owned AcademyHub work completed in
`feature/haseeb-module`.

## Completed

- `seats_left` counts pending and active enrollments against batch capacity.
- `get_batch` returns database-backed batch, teacher, course, and academy details.
- `get_teacher_batches` includes batches whose end date is today or later, even
  when the batch is closed.
- Public academy and course pages and read-only APIs expose approved academies
  only. Direct URLs for unapproved academies or their courses return not found.
- Public course details show date-active batches and remaining seats.
- Approved academy admins can add, update, and remove courses. A course with
  enrollment history cannot be removed; empty batches are removed with an
  otherwise-empty course.
- Approved academy admins can add, update, and close batches. Teacher clashes
  check overlapping days, times, and date ranges across academies. Updating a
  batch excludes that batch from its own clash check. Capacity validation and
  batch saving occur in one `BEGIN IMMEDIATE` transaction.
- Focused tests cover these services, public access rules, management routes,
  clash checks, and validation.

## Not completed

- Teacher class pages, timetable, front-desk class lists, and AcademyHub notice
  scraping/integration remain unfinished.
- Enrollment and payment reports and CSV exports remain unfinished. CSV formula
  neutralization for cells beginning with `=`, `+`, `-`, or `@` must be applied
  when exports are implemented.
- `pytest-cov` coverage measurement was not run. The selected package is not
  currently in `requirements.txt`, which is owned by Fasih; it was not added or
  installed as part of this work.
- Academy logos are not yet uploaded or served by this work. `app/main.py`
  mounts only `app/static`; files in the writable data folder are not
  automatically public. The `logo_path` schema field exists, but the current
  registration upload flow stores documents, not logos.

## Shared-file request

Before adding logo display, ask Fasih to provide a narrowly scoped, safe way to
serve validated logo files from the uploads/data location (for example, a
dedicated logo endpoint or a restricted static mount). Do not expose the whole
data folder, which also contains private application files.

## Validation

From the repository root, `.venv\Scripts\python.exe -m pytest -q` completed
with **76 passed** and one existing Starlette/httpx deprecation warning.
