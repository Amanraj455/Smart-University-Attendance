import cv2
import json
import sqlite3
import numpy as np
import time

from datetime import datetime
from deepface import DeepFace


DB_NAME = "attendance.db"
THRESHOLD = 0.30


# ---------------------------------
# LOAD REGISTERED STUDENTS
# ---------------------------------

def load_students():

    conn = sqlite3.connect(DB_NAME)

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT student_id, name, face_embedding
            FROM students
        """)

        rows = cursor.fetchall()

    finally:
        conn.close()

    students = []

    for student_id, name, embedding_json in rows:

        if not embedding_json:
            continue

        try:
            embeddings = json.loads(embedding_json)

            for embedding in embeddings:

                vector = np.asarray(
                    embedding,
                    dtype=np.float32
                )

                students.append({
                    "student_id": student_id,
                    "name": name,
                    "embedding": vector
                })

        except (json.JSONDecodeError, TypeError, ValueError):
            print(f"Invalid embedding for student: {student_id}")

    return students


# ---------------------------------
# COSINE DISTANCE
# ---------------------------------

def cosine_distance(a, b):

    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)

    if a.shape != b.shape:
        return float("inf")

    denominator = np.linalg.norm(a) * np.linalg.norm(b)

    if denominator == 0:
        return float("inf")

    similarity = np.dot(a, b) / denominator

    return float(1 - similarity)


# ---------------------------------
# RECOGNIZE STUDENT
# ---------------------------------

def recognize_face(live_embedding, students):

    best_student = None
    best_distance = float("inf")

    for student in students:

        distance = cosine_distance(
            live_embedding,
            student["embedding"]
        )

        if distance < best_distance:
            best_distance = distance
            best_student = student

    if best_student is not None and best_distance <= THRESHOLD:
        return best_student, best_distance

    return None, best_distance


# ---------------------------------
# VALIDATE SESSION
# ---------------------------------

def get_session(session_id):

    conn = sqlite3.connect(DB_NAME)

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT session_id, subject_id, session_date, start_time
            FROM sessions
            WHERE session_id = ?
        """, (session_id,))

        return cursor.fetchone()

    finally:
        conn.close()


# ---------------------------------
# MARK ATTENDANCE
# ---------------------------------

def mark_attendance(session_id, student_id):

    conn = sqlite3.connect(DB_NAME)

    try:
        cursor = conn.cursor()

        marked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cursor.execute("""
            INSERT OR IGNORE INTO attendance
            (session_id, student_id, status, marked_at)
            VALUES (?, ?, ?, ?)
        """, (
            session_id,
            student_id,
            "Present",
            marked_at
        ))

        conn.commit()

        if cursor.rowcount == 1:
            return True

        return False

    finally:
        conn.close()


# ---------------------------------
# GENERATE LIVE FACE EMBEDDING
# ---------------------------------

def get_live_embedding(frame):

    result = DeepFace.represent(
        img_path=frame,
        model_name="Facenet512",
        detector_backend="retinaface",
        enforce_detection=True,
        align=False
    )

    if not result:
        return None

    # Exactly one face must be visible.
    if len(result) != 1:
        return None

    return np.asarray(
        result[0]["embedding"],
        dtype=np.float32
    )


# ---------------------------------
# MAIN ATTENDANCE SYSTEM
# ---------------------------------

def main():

    print("\n===================================")
    print("       SMART ATTENDANCE SYSTEM")
    print("===================================")

    students = load_students()

    if not students:
        print("No registered face embeddings found.")
        return

    print(f"Registered face embeddings loaded: {len(students)}")

    try:
        session_id = int(input("Enter attendance Session ID: ").strip())
    except ValueError:
        print("Invalid Session ID.")
        return

    session = get_session(session_id)

    if session is None:
        print("Session not found. Create a session first.")
        return

    print("\nSession ID:", session[0])
    print("Subject ID:", session[1])
    print("Session Date:", session[2])
    print("\nPress Q to stop attendance.")

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)

    if not cap.isOpened():
        cap.release()
        print("Camera could not be opened.")
        return

    last_check = 0
    check_interval = 1.0

    last_message = "Looking for a student..."
    message_until = 0

    # Prevent repeatedly processing the same student in this run.
    processed_students = set()

    try:

        while True:

            ret, frame = cap.read()

            if not ret:
                print("Could not read camera frame.")
                break

            display = frame.copy()
            now = time.time()

            cv2.putText(
                display,
                "SMART ATTENDANCE",
                (20, 35),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 255, 0),
                2
            )

            cv2.putText(
                display,
                f"Session ID: {session_id}",
                (20, 70),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (255, 255, 255),
                2
            )

            cv2.putText(
                display,
                "Press Q to quit",
                (20, 105),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (255, 255, 255),
                2
            )

            if now >= message_until:
                last_message = "Looking for a student..."

            # Run face recognition at intervals to reduce processing load.
            if now - last_check >= check_interval:

                last_check = now

                try:

                    embedding = get_live_embedding(frame)

                    if embedding is not None:

                        student, distance = recognize_face(
                            embedding,
                            students
                        )

                        if student is not None:

                            student_id = student["student_id"]
                            name = student["name"]

                            if student_id in processed_students:
                                last_message = f"{name}: already processed"
                                message_until = time.time() + 2

                            else:

                                saved = mark_attendance(
                                    session_id,
                                    student_id
                                )

                                processed_students.add(student_id)

                                if saved:

                                    last_message = (
                                        f"Present: {name} ({student_id})"
                                    )

                                    print(
                                        f"Attendance marked: "
                                        f"{name} | {student_id} | "
                                        f"Distance: {distance:.3f}"
                                    )

                                else:

                                    last_message = (
                                        f"Already marked: {name}"
                                    )

                                    print(
                                        f"Duplicate prevented: "
                                        f"{name} | {student_id}"
                                    )

                                message_until = time.time() + 3

                except Exception:
                    # No face or an unsuccessful detection is not fatal.
                    pass

            cv2.putText(
                display,
                last_message[:55],
                (20, display.shape[0] - 25),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 255, 0),
                2
            )

            cv2.imshow("Smart Attendance", display)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    finally:
        cap.release()
        cv2.destroyAllWindows()

    print("\nAttendance session ended.")


if __name__ == "__main__":
    main()