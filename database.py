
import sqlite3

DB_NAME = "attendance.db"


def get_connection():
    return sqlite3.connect(DB_NAME)


def create_tables():
    conn = get_connection()
    cursor = conn.cursor()

    # Students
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

    # Add section column to an existing database
    cursor.execute("PRAGMA table_info(students)")
    columns = [row[1] for row in cursor.fetchall()]

    if "section" not in columns:
        cursor.execute("ALTER TABLE students ADD COLUMN section TEXT")

    # Subjects
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS subjects (
            subject_id TEXT PRIMARY KEY,
            subject_name TEXT NOT NULL,
            department TEXT NOT NULL,
            semester INTEGER NOT NULL
        )
    """)

    # Attendance sessions
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            session_id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_id TEXT NOT NULL,
            session_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            FOREIGN KEY (subject_id) REFERENCES subjects(subject_id)
        )
    """)

    # Attendance records
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            attendance_id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            student_id TEXT NOT NULL,
            status TEXT NOT NULL,
            marked_at TEXT NOT NULL,
            UNIQUE(session_id, student_id),
            FOREIGN KEY (session_id) REFERENCES sessions(session_id),
            FOREIGN KEY (student_id) REFERENCES students(student_id)
        )
    """)

    # Assign existing eight CSE students to Semester 7, Section B
    existing_students = cursor.execute("""
        SELECT COUNT(*) FROM students
        WHERE department = 'CSE'
    """).fetchone()[0]

    if existing_students == 8:
        cursor.execute("""
            UPDATE students
            SET semester = 7, section = 'B'
            WHERE department = 'CSE'
        """)
        print("Existing CSE students assigned to Semester 7, Section B.")
    else:
        print(
            f"Found {existing_students} CSE students. "
            "Existing student semester and section were not changed."
        )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    create_tables()
    print("Database setup completed successfully.")
