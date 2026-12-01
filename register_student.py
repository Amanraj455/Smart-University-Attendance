import cv2
import os
import json
import sqlite3
from deepface import DeepFace

DB_NAME = "attendance.db"

POSES = [
    "LOOK STRAIGHT",
    "TURN SLIGHTLY LEFT",
    "TURN SLIGHTLY RIGHT",
    "LOOK SLIGHTLY UP",
    "LOOK SLIGHTLY DOWN"
]


def save_student(student_id, name, department, semester, embeddings):

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("""
        INSERT OR REPLACE INTO students
        (student_id, name, department, semester, face_embedding)
        VALUES (?, ?, ?, ?, ?)
    """, (
        student_id,
        name,
        department,
        semester,
        json.dumps(embeddings)
    ))

    conn.commit()
    conn.close()


def detect_face(frame):

    try:
        faces = DeepFace.extract_faces(
            img_path=frame,
            detector_backend="retinaface",
            enforce_detection=True,
            align=False
        )

        return len(faces) == 1

    except Exception:
        return False


def get_embedding(frame):

    result = DeepFace.represent(
        img_path=frame,
        model_name="Facenet512",
        detector_backend="retinaface",
        enforce_detection=True,
        align=False
    )

    return result[0]["embedding"]


def register_student():

    print("\n======================================")
    print("       STUDENT REGISTRATION")
    print("======================================")

    student_id = input("Registration No: ").strip()
    name = input("Name: ").strip()
    department = input("Department: ").strip()
    semester = input("Semester: ").strip()

    if not all([student_id, name, department, semester]):
        print("❌ All fields are required.")
        return False

    if not semester.isdigit():
        print("❌ Semester must be a number.")
        return False

    folder = os.path.join(
        "Data",
        "students",
        student_id
    )

    os.makedirs(folder, exist_ok=True)

    embeddings = []

    cap = cv2.VideoCapture(
        0,
        cv2.CAP_DSHOW
    )

    if not cap.isOpened():

        print("❌ Camera could not be opened.")
        return False

    print("\nCamera ready.")
    print("SPACE = Capture")
    print("Q = Cancel")

    for i, pose in enumerate(POSES):

        print("\n👉", pose)

        while True:

            ret, frame = cap.read()

            if not ret:
                print("❌ Camera frame error.")
                continue

            display = frame.copy()

            cv2.putText(
                display,
                f"Sample {i + 1}/5",
                (20, 35),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 255, 0),
                2
            )

            cv2.putText(
                display,
                pose,
                (20, 70),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (255, 255, 255),
                2
            )

            cv2.putText(
                display,
                "SPACE = Capture    Q = Cancel",
                (20, 105),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 255, 255),
                2
            )

            cv2.imshow(
                "Student Registration",
                display
            )

            key = cv2.waitKey(1) & 0xFF

            # Q = Cancel
            if key == ord("q"):

                cap.release()
                cv2.destroyAllWindows()

                print("\n❌ Registration cancelled.")
                return False

            # SPACE = Capture
            if key == 32:

                print("Checking face...")

                # Check face
                if not detect_face(frame):

                    print("❌ Face not detected.")
                    print(
                        "➡ Keep your face visible "
                        "and try again."
                    )

                    continue

                print("✅ Face detected.")

                # Generate embedding
                try:

                    embedding = get_embedding(frame)

                except Exception as e:

                    print("❌ Embedding failed.")
                    print(e)

                    continue

                # Save actual image
                image_path = os.path.join(
                    folder,
                    f"{i + 1}.jpg"
                )

                success = cv2.imwrite(
                    image_path,
                    frame
                )

                if not success:

                    print(
                        "❌ Could not save image."
                    )

                    continue

                embeddings.append(embedding)

                print(
                    f"✅ Sample {i + 1}/5 saved."
                )

                print(
                    f"   Photo: {image_path}"
                )

                break

    cap.release()
    cv2.destroyAllWindows()

    # Save database
    if len(embeddings) == 5:

        save_student(
            student_id,
            name,
            department,
            int(semester),
            embeddings
        )

        print("\n======================================")
        print("     ✅ REGISTRATION SUCCESSFUL")
        print("======================================")

        print(
            "Registration No:",
            student_id
        )

        print(
            "Name           :",
            name
        )

        print(
            "Department     :",
            department
        )

        print(
            "Semester       :",
            semester
        )

        print("Photos         : 5")
        print("Embeddings     : 5")

        print("======================================")

        return True

    print("❌ Registration failed.")

    return False


# ======================================
# MAIN
# ======================================

print("\n======================================")
print(" SMART UNIVERSITY ATTENDANCE SYSTEM")
print("       STUDENT DATA COLLECTION")
print("======================================")

while True:

    register_student()

    choice = input(
        "\nRegister another student? (Y/N): "
    ).strip().lower()

    if choice != "y":
        break

print("\n======================================")
print("       DATA COLLECTION COMPLETED")
print("======================================")