
import sqlite3
import shutil
import hashlib
import secrets
import getpass
from pathlib import Path
from datetime import datetime


DB_PATH = Path("attendance.db")

if not DB_PATH.exists():
    raise FileNotFoundError("Database file attendance.db was not found.")

# Enter the new HOD password securely.
hod_password = getpass.getpass("Enter new HOD password: ")
confirm_password = getpass.getpass("Confirm HOD password: ")

if not hod_password or hod_password != confirm_password:
    raise ValueError("Passwords are empty or do not match.")


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt.encode(),
        200000
    ).hex()

    return f"{salt}${digest}"


# Fixed CSE subjects from Semesters 1 to 8.
# Program electives and open electives are excluded.
SUBJECTS = [
    ("MAT151", "Engineering Mathematics-I", 1),
    ("PHS151", "Engineering Physics", 1),
    ("EED101", "Basic Electrical Engineering", 1),
    ("EED102", "Electrical Engineering Laboratory", 1),
    ("MED101", "Engineering Graphics and Design", 1),
    ("MED103", "Design Thinking and Idea Lab", 1),
    ("HVE101", "Human Values and Ethics", 1),
    ("ENH111", "Cambridge English-I", 1),

    ("MAT152", "Engineering Mathematics-II", 2),
    ("CHM151", "Chemistry", 2),
    ("MED102", "Manufacturing Practice", 2),
    ("CST100", "Programming for Problem Solving", 2),
    ("CST102", "Programming for Problem Solving Laboratory", 2),
    ("EVS104", "Environmental Studies", 2),
    ("ENH112", "Cambridge English-II", 2),

    ("CST201", "Object Oriented Programming", 3),
    ("CST203", "Computer Organization", 3),
    ("CST205", "Data Structures", 3),
    ("CST207", "Digital Electronics", 3),
    ("CST209", "Discrete Mathematics", 3),
    ("CEC101", "Community Engagement Course", 3),

    ("CST202", "System Programming", 4),
    ("CST204", "Data Communication and Networking", 4),
    ("CST206", "Operating System Concepts", 4),
    ("CST208", "Database Management System", 4),
    ("MAT252", "Engineering Mathematics-III", 4),

    ("CST301", "Cryptography and Network Security", 5),
    ("CST303", "Data Mining and Warehousing", 5),
    ("CST305", "Software Engineering", 5),
    ("CST307", "Algorithm Design and Analysis", 5),
    ("CST309", "Computer Graphics", 5),
    ("CST300", "Industrial Training", 5),

    ("CST302", "Theory of Computation", 6),
    ("CST304", "Big Data Analytics", 6),
    ("CST306", "Python Programming", 6),
    ("CST308", "Digital Image Processing", 6),
    ("CST310", "Artificial Intelligence and Expert System", 6),

    ("CST401", "Compiler Design", 7),
    ("CST403", "Distributed Systems", 7),
    ("CST405", "Natural Language Processing with Deep Learning", 7),
    ("CST400", "Industrial Training Report and Viva-Voce", 7),
    ("CST450", "Major Project", 7),

    ("CST402", "Information Security", 8),
    ("CST404", "Mobile Computing and Communication", 8),
    ("CST406", "Principles of Soft Computing", 8),
    ("CST480", "Seminar", 8),
    ("PROCOMM", "Professional Communication", 8),
]


# CSE teacher accounts.
TEACHERS = [
    ("Mehak Kohli", "mehak.kohli"),
    ("Ridhi Kapoor", "ridhi.kapoor"),
    ("Sanjeev Dhiman", "sanjeev.dhiman"),
    ("Naveen Bilandi", "naveen.bilandi"),
    ("Ananya", "ananya"),
    ("Praveen Kaur", "praveen.kaur"),
    ("Om Dang", "om.dang"),
    ("Bindu Bansal", "bindu.bansal"),
    ("Shikha", "shikha"),
    ("Priya", "priya"),
    ("Isha", "isha"),
    ("Rohini", "rohini"),
]


# Create a backup before modifying the database.
backup_path = Path(
    f"attendance_backup_{datetime.now():%Y%m%d_%H%M%S}.db"
)

shutil.copy2(DB_PATH, backup_path)
print(f"Database backup created: {backup_path}")


connection = sqlite3.connect(DB_PATH)
connection.execute("PRAGMA foreign_keys = ON")

try:
    connection.execute("BEGIN")

    # Remove test attendance and dependent records.
    connection.execute("DELETE FROM attendance")
    connection.execute("DELETE FROM sessions")
    connection.execute("DELETE FROM teacher_subjects")

    # Remove existing HOD, teacher, and subject records.
    connection.execute("DELETE FROM hods")
    connection.execute("DELETE FROM teachers")
    connection.execute("DELETE FROM subjects")

    # Ensure that the CSE department exists.
    connection.execute("""
        INSERT INTO departments (department_name)
        SELECT 'CSE'
        WHERE NOT EXISTS (
            SELECT 1
            FROM departments
            WHERE department_name = 'CSE'
        )
    """)

    # Create a fresh HOD account.
    connection.execute("""
        INSERT INTO hods (
            username,
            full_name,
            department,
            password_hash,
            is_active
        )
        VALUES (?, ?, ?, ?, 1)
    """, (
        "rahul.hans",
        "Dr. Rahul Hans",
        "CSE",
        hash_password(hod_password)
    ))

    # Generate a password hash for all teacher accounts.
    teacher_password_hash = hash_password("CSE@2026Start")

    # Create fresh teacher accounts.
    connection.executemany("""
        INSERT INTO teachers (
            username,
            full_name,
            password_hash,
            department,
            is_active
        )
        VALUES (?, ?, ?, 'CSE', 1)
    """, [
        (username, full_name, teacher_password_hash)
        for full_name, username in TEACHERS
    ])

    # Insert all fixed CSE subjects.
    connection.executemany("""
        INSERT INTO subjects (
            subject_id,
            subject_name,
            department,
            semester
        )
        VALUES (?, ?, 'CSE', ?)
    """, SUBJECTS)

    # Verify foreign-key integrity before committing.
    foreign_key_errors = connection.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()

    if foreign_key_errors:
        raise RuntimeError(
            f"Foreign key integrity check failed: {foreign_key_errors}"
        )

    connection.commit()

    print("\nSUCCESS: Fresh CSE data has been added.")
    print(f"HOD accounts created: 1")
    print(f"Teacher accounts created: {len(TEACHERS)}")
    print(f"Subjects added: {len(SUBJECTS)}")
    print("Testing sessions and attendance cleared.")
    print("Students preserved.")
    print("Student accounts preserved.")
    print("Face embeddings preserved.")
    print("Teacher temporary password: CSE@2026Start")
    print(f"Backup file: {backup_path}")

except Exception as error:
    connection.rollback()

    print("\nERROR: Database update failed.")
    print(f"Details: {error}")
    print("All database changes have been rolled back.")
    print(f"Backup remains available at: {backup_path}")

finally:
    connection.close()
