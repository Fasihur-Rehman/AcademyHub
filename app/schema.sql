-- AcademyHub tables. Amounts are whole rupees.
-- Times are HH:MM, dates are YYYY-MM-DD, and timestamps are YYYY-MM-DD HH:MM:SS.

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE,
    mobile TEXT,
    password_hash TEXT,
    role TEXT NOT NULL CHECK (
        role IN ('student', 'academy_admin', 'front_desk', 'teacher', 'platform_admin')
    ),
    level TEXT CHECK (
        level IS NULL OR level IN ('9th', '10th', '1st Year', '2nd Year')
    ),
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'blocked', 'deactivated')
    ),
    failed_logins INTEGER NOT NULL DEFAULT 0 CHECK (failed_logins >= 0),
    locked_until TEXT,
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
    session_version INTEGER NOT NULL DEFAULT 0 CHECK (session_version >= 0)
);

CREATE TABLE IF NOT EXISTS academies (
    id INTEGER PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES users (id),
    name TEXT NOT NULL,
    area TEXT NOT NULL,
    city TEXT NOT NULL,
    address TEXT NOT NULL,
    contact TEXT NOT NULL,
    email TEXT NOT NULL,
    programs TEXT NOT NULL,
    description TEXT NOT NULL,
    working_hours TEXT NOT NULL,
    logo_path TEXT,
    document_path TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'approved', 'rejected', 'suspended')
    ),
    reject_reason TEXT
);

CREATE TABLE IF NOT EXISTS academy_staff (
    academy_id INTEGER NOT NULL REFERENCES academies (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    qualification TEXT,
    subjects TEXT,
    experience TEXT,
    PRIMARY KEY (academy_id, user_id)
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY,
    academy_id INTEGER NOT NULL REFERENCES academies (id),
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    program TEXT NOT NULL CHECK (
        program IN ('Pre-Medical', 'Engineering', 'Computer Science', 'Arts')
    ),
    level TEXT NOT NULL CHECK (
        level IN ('9th', '10th', '1st Year', '2nd Year')
    ),
    fee INTEGER NOT NULL CHECK (fee >= 0),
    duration_weeks INTEGER NOT NULL CHECK (duration_weeks > 0),
    available INTEGER NOT NULL DEFAULT 1 CHECK (available IN (0, 1))
);

CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES courses (id),
    teacher_id INTEGER NOT NULL REFERENCES users (id),
    name TEXT NOT NULL,
    days TEXT NOT NULL,
    start_time TEXT NOT NULL CHECK (
        length(start_time) = 5
        AND substr(start_time, 3, 1) = ':'
        AND CAST(substr(start_time, 1, 2) AS INTEGER) BETWEEN 0 AND 23
        AND CAST(substr(start_time, 4, 2) AS INTEGER) BETWEEN 0 AND 59
    ),
    end_time TEXT NOT NULL CHECK (
        length(end_time) = 5
        AND substr(end_time, 3, 1) = ':'
        AND CAST(substr(end_time, 1, 2) AS INTEGER) BETWEEN 0 AND 23
        AND CAST(substr(end_time, 4, 2) AS INTEGER) BETWEEN 0 AND 59
    ),
    start_date TEXT NOT NULL CHECK (
        length(start_date) = 10
        AND substr(start_date, 5, 1) = '-'
        AND substr(start_date, 8, 1) = '-'
        AND CAST(substr(start_date, 6, 2) AS INTEGER) BETWEEN 1 AND 12
        AND CAST(substr(start_date, 9, 2) AS INTEGER) BETWEEN 1 AND 31
    ),
    end_date TEXT NOT NULL CHECK (
        length(end_date) = 10
        AND substr(end_date, 5, 1) = '-'
        AND substr(end_date, 8, 1) = '-'
        AND CAST(substr(end_date, 6, 2) AS INTEGER) BETWEEN 1 AND 12
        AND CAST(substr(end_date, 9, 2) AS INTEGER) BETWEEN 1 AND 31
    ),
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1))
);

CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES users (id),
    batch_id INTEGER NOT NULL REFERENCES batches (id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'active', 'cancelled')
    ),
    created_at TEXT NOT NULL,
    cancel_reason TEXT
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY,
    enrollment_id INTEGER NOT NULL REFERENCES enrollments (id),
    amount INTEGER NOT NULL CHECK (amount >= 0),
    method TEXT NOT NULL CHECK (
        method IN ('cash', 'jazzcash', 'easypaisa', 'bank')
    ),
    status TEXT NOT NULL CHECK (
        status IN ('paid', 'declined', 'unconfirmed')
    ),
    reference TEXT,
    staff_id INTEGER REFERENCES users (id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY,
    payment_id INTEGER NOT NULL UNIQUE REFERENCES payments (id),
    number TEXT NOT NULL UNIQUE,
    token TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refunds (
    id INTEGER PRIMARY KEY,
    enrollment_id INTEGER NOT NULL UNIQUE REFERENCES enrollments (id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'refunded', 'rejected', 'failed', 'approved_pending')
    ),
    decision_reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id),
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'sent', 'failed')
    ),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    link TEXT NOT NULL UNIQUE,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users (id),
    action TEXT NOT NULL,
    item TEXT NOT NULL,
    created_at TEXT NOT NULL
);
