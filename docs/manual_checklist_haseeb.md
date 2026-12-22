# Manual checklist (Haseeb's pages, test at 360 px width too)

Public
- [ ] `/academies`: search by name (any case), area, program, level; no results shows a message.
- [ ] `/academies/{id}` of a pending academy shows "Not found".
- [ ] `/courses/{id}`: fee in PKR, batches, seats, "Full" at 0, "Not provided" for empty teacher details, Enroll link.
- [ ] `/courses/999` returns to the list with a message.
- [ ] `/api/academies` and `/api/courses/1` show no password or document path.
- [ ] `/notices`: shows notices; unplug the internet and reload: last saved list and date appear.

Academy admin (approved academy)
- [ ] `/academy/courses`: add with bad fee shows messages; edit; remove asks for confirmation.
- [ ] Remove a course that has enrollments: it is hidden, not deleted.
- [ ] `/academy/batches`: add, edit, close; a teacher clash names the other batch.
- [ ] Change a batch time: an enrolled student gets a notification.
- [ ] An unapproved academy admin cannot open these pages.

Teacher / student / front desk
- [ ] `/teacher/classes`: only my classes; another teacher's batch id is refused.
- [ ] `/timetable`: active classes by day; empty message when none.
- [ ] `/frontdesk/class-lists`: only my academy's batches; name search works.
