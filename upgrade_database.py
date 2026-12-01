"""Safe additive migration for SmartAttendance.
Run from the project folder containing attendance.db:
    python upgrade_database.py
Creates a timestamped backup before changing the database.
Existing students, embeddings, subjects, sessions and attendance are not deleted.
"""
from pathlib import Path
import sqlite3
import shutil
from datetime import datetime

DB = Path(__file__).resolve().with_name('attendance.db')
if not DB.exists():
    raise SystemExit(f'ERROR: {DB} not found. Copy this script beside your attendance.db.')

stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
backup = DB.with_name(f'attendance_backup_before_roles_{stamp}.db')
shutil.copy2(DB, backup)

conn = sqlite3.connect(DB)
try:
    conn.execute('PRAGMA foreign_keys = ON')
    cur = conn.cursor()
    existing = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required = {'students', 'subjects', 'sessions', 'attendance'}
    missing = required - existing
    if missing:
        raise RuntimeError('Expected existing tables are missing: ' + ', '.join(sorted(missing)))

    # Department catalogue, seeded from the values already present in students/subjects.
    cur.execute('''CREATE TABLE IF NOT EXISTS departments (
        department_id INTEGER PRIMARY KEY AUTOINCREMENT,
        department_name TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )''')
    names = set()
    for table in ('students', 'subjects'):
        cols = {r[1] for r in cur.execute(f'PRAGMA table_info({table})')}
        if 'department' in cols:
            names.update(r[0].strip() for r in cur.execute(
                f"SELECT DISTINCT department FROM {table} WHERE department IS NOT NULL AND TRIM(department) <> ''"
            ) if r[0] and r[0].strip())
    for name in sorted(names):
        cur.execute('INSERT OR IGNORE INTO departments(department_name) VALUES (?)', (name,))

    cur.execute('''CREATE TABLE IF NOT EXISTS teachers (
        teacher_id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        department TEXT,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        is_active INTEGER NOT NULL DEFAULT 1
    )''')
    # Add department/is_active to an earlier teachers table if it exists without them.
    teacher_cols = {r[1] for r in cur.execute('PRAGMA table_info(teachers)')}
    if 'department' not in teacher_cols:
        cur.execute('ALTER TABLE teachers ADD COLUMN department TEXT')
    if 'is_active' not in teacher_cols:
        cur.execute('ALTER TABLE teachers ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1')

    cur.execute('''CREATE TABLE IF NOT EXISTS teacher_subjects (
        teacher_id INTEGER NOT NULL,
        subject_id TEXT NOT NULL,
        assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (teacher_id, subject_id),
        FOREIGN KEY (teacher_id) REFERENCES teachers(teacher_id) ON DELETE CASCADE,
        FOREIGN KEY (subject_id) REFERENCES subjects(subject_id) ON DELETE CASCADE
    )''')

    cur.execute('''CREATE TABLE IF NOT EXISTS hods (
        hod_id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        department TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        is_active INTEGER NOT NULL DEFAULT 1,
        FOREIGN KEY (department) REFERENCES departments(department_name)
    )''')

    cur.execute('''CREATE TABLE IF NOT EXISTS student_accounts (
        student_id TEXT PRIMARY KEY,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        is_active INTEGER NOT NULL DEFAULT 1,
        FOREIGN KEY (student_id) REFERENCES students(student_id) ON DELETE CASCADE
    )''')

    cur.execute('''CREATE TABLE IF NOT EXISTS audit_logs (
        log_id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_role TEXT NOT NULL,
        actor_id TEXT,
        action TEXT NOT NULL,
        target_type TEXT,
        target_id TEXT,
        details TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )''')

    conn.commit()
    print('SUCCESS: additive role-management tables are ready.')
    print(f'Backup created: {backup.name}')
    print(f'Departments found and seeded: {len(names)}')
    for table in ('students','subjects','sessions','attendance','departments','teachers','teacher_subjects','hods','student_accounts','audit_logs'):
        count = cur.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        print(f'{table}: {count} rows')
except Exception:
    conn.rollback()
    raise
finally:
    conn.close()
