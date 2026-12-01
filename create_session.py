import sqlite3
from datetime import datetime

DB_NAME = "attendance.db"


def create_session():
    conn = sqlite3.connect(DB_NAME)

    try:
        cursor = conn.cursor()

        # Show available subjects
        cursor.execute("""
            SELECT subject_id, subject_name
            FROM subjects
        """)

        subjects = cursor.fetchall()

        if not subjects:
            print("No subjects found in database.")
            print("Please add a subject before creating a session.")
            return

        print("\n===== AVAILABLE SUBJECTS =====")

        for subject_id, subject_name in subjects:
            print(f"{subject_id} - {subject_name}")

        subject_id = input("\nEnter Subject ID: ").strip()

        cursor.execute("""
            SELECT subject_id
            FROM subjects
            WHERE subject_id = ?
        """, (subject_id,))

        if cursor.fetchone() is None:
            print("Invalid Subject ID.")
            return

        session_date = datetime.now().strftime("%Y-%m-%d")
        start_time = datetime.now().strftime("%H:%M:%S")

        cursor.execute("""
            INSERT INTO sessions
            (subject_id, session_date, start_time)
            VALUES (?, ?, ?)
        """, (subject_id, session_date, start_time))

        session_id = cursor.lastrowid

        conn.commit()

        print("\nSession created successfully!")
        print("Session ID:", session_id)
        print("Subject ID:", subject_id)
        print("Date:", session_date)
        print("Start Time:", start_time)
        print("\nUse this Session ID to start attendance.")

    except sqlite3.Error as error:
        print("Database error:", error)

    finally:
        conn.close()


if __name__ == "__main__":
    create_session()