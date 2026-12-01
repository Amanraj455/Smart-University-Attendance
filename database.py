
import os
import sqlite3

# Always use the database file located beside this Python file.
DB_NAME = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "attendance.db"
)


def get_connection():
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def add_missing_columns(cursor, table_name, columns):
    """Safely add missing columns without deleting existing records."""
    existing = {
        row[1]
        for row in cursor.execute(
            f"PRAGMA table_info({table_name})"
        ).fetchall()
    }

    for column_name, column_definition in columns.items():
        if column_name not in existing:
            cursor.execute(
                f"ALTER TABLE {table_name} "
                f"ADD COLUMN {column_name} {column_definition}"
            )


def create_tables():
    conn = get_connection()

    try:
        cursor = conn.cursor()

        # ----------------------------------
        # STUDENTS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS students (
                student_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                department TEXT NOT NULL,
                semester INTEGER NOT NULL,
                section TEXT,
                face_embedding TEXT
            )
        """)

        add_missing_columns(cursor, "students", {
            "section": "TEXT",
            "face_embedding": "TEXT"
        })

        # ----------------------------------
        # SUBJECTS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS subjects (
                subject_id TEXT PRIMARY KEY,
                subject_name TEXT NOT NULL,
                department TEXT NOT NULL,
                semester INTEGER NOT NULL
            )
        """)

        # ----------------------------------
        # SESSIONS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id TEXT NOT NULL,
                session_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                section TEXT,
                FOREIGN KEY (subject_id)
                    REFERENCES subjects(subject_id)
            )
        """)

        add_missing_columns(cursor, "sessions", {
            "section": "TEXT"
        })

        # ----------------------------------
        # ATTENDANCE
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS attendance (
                attendance_id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                student_id TEXT NOT NULL,
                status TEXT NOT NULL,
                marked_at TEXT NOT NULL,
                UNIQUE(session_id, student_id),
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id),
                FOREIGN KEY (student_id)
                    REFERENCES students(student_id)
            )
        """)

        # ----------------------------------
        # TEACHERS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teachers (
                teacher_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                department TEXT NOT NULL DEFAULT 'Unassigned',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        add_missing_columns(cursor, "teachers", {
            "department": "TEXT NOT NULL DEFAULT 'Unassigned'",
            "is_active": "INTEGER NOT NULL DEFAULT 1",
            "created_at": "TEXT"
        })

        # ----------------------------------
        # TEACHER SUBJECT ASSIGNMENTS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teacher_subjects (
                teacher_id INTEGER NOT NULL,
                subject_id TEXT NOT NULL,
                assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (teacher_id, subject_id),
                FOREIGN KEY (teacher_id)
                    REFERENCES teachers(teacher_id),
                FOREIGN KEY (subject_id)
                    REFERENCES subjects(subject_id)
            )
        """)

        # ----------------------------------
        # STUDENT LOGIN ACCOUNTS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS student_accounts (
                student_id TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                is_active INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (student_id)
                    REFERENCES students(student_id)
                    ON DELETE CASCADE
            )
        """)

        add_missing_columns(cursor, "student_accounts", {
            "is_active": "INTEGER NOT NULL DEFAULT 1",
            "created_at": "TEXT"
        })

        # ----------------------------------
        # HOD ACCOUNTS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS hods (
                hod_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                department TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        add_missing_columns(cursor, "hods", {
            "department": "TEXT",
            "is_active": "INTEGER NOT NULL DEFAULT 1",
            "created_at": "TEXT"
        })

        # ----------------------------------
        # AUDIT LOGS
        # ----------------------------------
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_role TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target_type TEXT,
                target_id TEXT,
                details TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.commit()
        print("Database initialization completed successfully.")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    create_tables()
