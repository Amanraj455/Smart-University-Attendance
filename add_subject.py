
import sqlite3
from pathlib import Path

DB_NAME = Path(__file__).resolve().parent / "attendance.db"


def add_subject():
    print("\n========== ADD SUBJECT ==========")

    subject_id = input("Enter Subject ID: ").strip()
    subject_name = input("Enter Subject Name: ").strip()
    department = input("Enter Department: ").strip()

    try:
        semester = int(input("Enter Semester: ").strip())
    except ValueError:
        print("Semester must be a number.")
        return

    if not subject_id or not subject_name or not department or semester < 1:
        print("Please enter valid details.")
        return

    conn = sqlite3.connect(DB_NAME)

    try:
        conn.execute("""
            INSERT INTO subjects
            (subject_id, subject_name, department, semester)
            VALUES (?, ?, ?, ?)
        """, (subject_id, subject_name, department, semester))

        conn.commit()
        print("\nSubject added successfully!")

    except sqlite3.IntegrityError:
        print("This Subject ID already exists.")

    except sqlite3.Error as error:
        print("Database error:", error)

    finally:
        conn.close()


def show_subjects():
    conn = sqlite3.connect(DB_NAME)

    try:
        subjects = conn.execute("""
            SELECT subject_id, subject_name, department, semester
            FROM subjects
            ORDER BY semester, subject_name
        """).fetchall()

        print("\n========== EXISTING SUBJECTS ==========")

        if not subjects:
            print("No subjects found.")
        else:
            for subject in subjects:
                print(subject)

    finally:
        conn.close()


if __name__ == "__main__":
    while True:
        print("\n1. Add Subject")
        print("2. View All Subjects")
        print("3. Exit")

        choice = input("Enter choice: ").strip()

        if choice == "1":
            add_subject()
        elif choice == "2":
            show_subjects()
        elif choice == "3":
            print("Exiting...")
            break
        else:
            print("Invalid choice.")
