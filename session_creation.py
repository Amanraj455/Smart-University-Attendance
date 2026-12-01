import streamlit as st
from database import create_tables, DB_NAME
import sqlite3
import pandas as pd
import plotly.express as px
import cv2
import json
import hashlib
import secrets
import os
import numpy as np
from datetime import datetime

from deepface import DeepFace

try:
    import mediapipe as mp
    print("MEDIAPIPE LOADED:", mp.__version__)
    print("TASKS API:", hasattr(mp, "tasks"))
except Exception as e:
    mp = None
    print("MEDIAPIPE IMPORT FAILED:", repr(e))

# MediaPipe Tasks Face Landmarker model (place face_landmarker.task beside this file).
FACE_LANDMARKER_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_landmarker.task")


# ==========================================
# CONFIGURATION
# ==========================================



# Default admin credentials. Change these before using this app in production.
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD_HASH = "e86f78a8a3caf0b60d8e74e5942aa6d86dc150cd3c03338aef25b7d2d7e3acc7"

st.set_page_config(
    page_title="SmartAttendance",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded"
)


# ==========================================
# DATABASE FUNCTIONS
# ==========================================

def get_connection():
    """Open the same database file used by database.py."""
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def fetch_data(query, params=()):
    conn = get_connection()

    try:
        return pd.read_sql_query(
            query,
            conn,
            params=params
        )
    finally:
        conn.close()


# ==========================================
# TEACHER ACCOUNT HELPERS
# ==========================================

def hash_password(password, salt=None):
    """Hash teacher passwords using PBKDF2 and a random salt."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200_000
    ).hex()
    return f"{salt}${digest}"


def verify_password(password, stored_value):
    try:
        salt, expected_digest = stored_value.split("$", 1)
        actual_digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            200_000
        ).hex()
        return secrets.compare_digest(actual_digest, expected_digest)
    except (ValueError, AttributeError):
        return False


def add_missing_columns(conn, table_name, columns):
    """Add absent columns without dropping or rewriting existing records."""
    existing = {
        row[1]
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    for column_name, column_definition in columns.items():
        if column_name not in existing:
            conn.execute(
                f"ALTER TABLE {table_name} "
                f"ADD COLUMN {column_name} {column_definition}"
            )


def initialize_role_tables():
    """Create/migrate role tables safely after the core database tables exist."""
    conn = get_connection()
    try:
        # Teacher accounts. Existing teachers and password hashes are preserved.
        conn.execute("""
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
        add_missing_columns(conn, "teachers", {
            "department": "TEXT NOT NULL DEFAULT 'Unassigned'",
            "is_active": "INTEGER NOT NULL DEFAULT 1",
            "created_at": "TEXT"
        })

        # Teacher-to-subject mapping.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS teacher_subjects (
                teacher_id INTEGER NOT NULL,
                subject_id TEXT NOT NULL,
                assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (teacher_id, subject_id),
                FOREIGN KEY (teacher_id) REFERENCES teachers(teacher_id),
                FOREIGN KEY (subject_id) REFERENCES subjects(subject_id)
            )
        """)

        # Student login credentials remain separate from face/attendance data.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS student_accounts (
                student_id TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                is_active INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (student_id) REFERENCES students(student_id)
            )
        """)
        add_missing_columns(conn, "student_accounts", {
            "created_at": "TEXT",
            "is_active": "INTEGER NOT NULL DEFAULT 1"
        })

        # HOD accounts used by the HOD login and Admin HOD Management pages.
        conn.execute("""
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
        add_missing_columns(conn, "hods", {
            "department": "TEXT",
            "is_active": "INTEGER NOT NULL DEFAULT 1",
            "created_at": "TEXT"
        })

        # Audit trail used when HOD accounts are created/activated/deactivated.
        conn.execute("""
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
        add_missing_columns(conn, "audit_logs", {
            "actor_role": "TEXT",
            "actor_id": "TEXT",
            "action": "TEXT",
            "target_type": "TEXT",
            "target_id": "TEXT",
            "details": "TEXT",
            "created_at": "TEXT"
        })

        # The HOD page expects a departments.department_name column.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS departments (
                department_id INTEGER PRIMARY KEY AUTOINCREMENT,
                department_name TEXT NOT NULL UNIQUE
            )
        """)
        department_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(departments)").fetchall()
        }
        if "department_name" not in department_columns:
            raise RuntimeError(
                "The existing departments table has no department_name column. "
                "Please check its schema before continuing."
            )

        # Populate only missing department names from existing records.
        conn.execute("""
            INSERT OR IGNORE INTO departments (department_name)
            SELECT DISTINCT TRIM(department)
            FROM students
            WHERE department IS NOT NULL AND TRIM(department) != ''
        """)
        conn.execute("""
            INSERT OR IGNORE INTO departments (department_name)
            SELECT DISTINCT TRIM(department)
            FROM subjects
            WHERE department IS NOT NULL AND TRIM(department) != ''
        """)

        # Ensure section exists only after create_tables() has created sessions.
        session_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
        }
        if "section" not in session_columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN section TEXT")

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# IMPORTANT: create core tables before role tables/migrations.
create_tables()
initialize_role_tables()


# ==========================================
# CUSTOM DARK UI
# ==========================================

st.markdown("""
<style>
    .stApp {
        background-color: #0e1117;
        color: #f1f5f9;
    }

    .block-container {
        padding-top: 2rem;
        padding-bottom: 2rem;
    }

    h1, h2, h3 {
        color: #f8fafc !important;
    }

    p, label {
        color: #cbd5e1;
    }

    div[data-testid="stMetric"] {
        background-color: #1e293b;
        padding: 22px;
        border-radius: 14px;
        border: 1px solid #334155;
    }

    div[data-testid="stMetricLabel"] p {
        color: #cbd5e1 !important;
        font-size: 15px !important;
        font-weight: 600 !important;
    }

    div[data-testid="stMetricValue"] {
        color: #ffffff !important;
        font-size: 32px !important;
        font-weight: 700 !important;
    }

    section[data-testid="stSidebar"] {
        background-color: #111827;
    }

    div[data-testid="stDataFrame"] {
        border: 1px solid #334155;
        border-radius: 10px;
    }

    div.stButton > button {
        border-radius: 8px;
        font-weight: 600;
        min-height: 42px;
    }

    hr {
        border-color: #334155;
    }
</style>
""", unsafe_allow_html=True)



# ==========================================
# FACE ATTENDANCE HELPERS
# ==========================================

FACE_MATCH_THRESHOLD = 0.30


def cosine_distance(a, b):
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)

    if a.shape != b.shape:
        return float("inf")

    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if denominator == 0:
        return float("inf")

    similarity = float(np.dot(a, b) / denominator)
    return 1.0 - similarity


def identify_student_from_frame(frame, department, semester, section):
    """Compare a live face only with students in the selected class section."""
    result = DeepFace.represent(
        img_path=frame,
        model_name="Facenet512",
        detector_backend="retinaface",
        enforce_detection=True,
        align=False
    )

    if not result or len(result) != 1:
        raise ValueError("Please ensure exactly one face is visible.")

    live_embedding = np.asarray(result[0]["embedding"], dtype=np.float32)

    students = fetch_data("""
        SELECT student_id, name, face_embedding
        FROM students
        WHERE department = ?
          AND semester = ?
          AND section = ?
          AND face_embedding IS NOT NULL
          AND face_embedding != ''
    """, (department, semester, section))

    best_student = None
    best_distance = float("inf")

    for row in students.itertuples(index=False):
        try:
            stored_embeddings = json.loads(row.face_embedding)
            # Registration stores five 512-dimensional embeddings per student.
            if stored_embeddings and isinstance(stored_embeddings[0], (int, float)):
                stored_embeddings = [stored_embeddings]

            for stored in stored_embeddings:
                distance = cosine_distance(
                    live_embedding,
                    np.asarray(stored, dtype=np.float32)
                )
                if distance < best_distance:
                    best_distance = distance
                    best_student = {
                        "student_id": str(row.student_id),
                        "name": row.name
                    }
        except (TypeError, ValueError, json.JSONDecodeError):
            continue

    if best_student is not None and best_distance <= FACE_MATCH_THRESHOLD:
        return best_student, best_distance

    return None, best_distance



def eye_aspect_ratio(landmarks, eye_indices, image_width, image_height):
    """Calculate eye aspect ratio from MediaPipe Face Mesh landmarks."""
    points = []
    for index in eye_indices:
        point = landmarks[index]
        points.append(np.array([point.x * image_width, point.y * image_height], dtype=np.float32))

    vertical_1 = np.linalg.norm(points[1] - points[5])
    vertical_2 = np.linalg.norm(points[2] - points[4])
    horizontal = np.linalg.norm(points[0] - points[3])
    if horizontal == 0:
        return 0.0
    return float((vertical_1 + vertical_2) / (2.0 * horizontal))


def get_eye_ratio(frame):
    """Return average eye aspect ratio using MediaPipe Tasks Face Landmarker."""
    if mp is None:
        raise RuntimeError("MediaPipe could not be imported. Check the terminal import error.")
    if not os.path.isfile(FACE_LANDMARKER_MODEL):
        raise FileNotFoundError(
            "face_landmarker.task is missing. Download the model and place it beside session_creation.py."
        )

    height, width = frame.shape[:2]
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)

    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=FACE_LANDMARKER_MODEL),
        running_mode=mp.tasks.vision.RunningMode.IMAGE,
        num_faces=2
    )
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as landmarker:
        result = landmarker.detect(mp_image)

    if not result.face_landmarks or len(result.face_landmarks) != 1:
        raise ValueError("Exactly one clearly visible face is required in both captures.")

    landmarks = result.face_landmarks[0]
    left_eye = [33, 160, 158, 133, 153, 144]
    right_eye = [362, 385, 387, 263, 373, 380]
    left_ratio = eye_aspect_ratio(landmarks, left_eye, width, height)
    right_ratio = eye_aspect_ratio(landmarks, right_eye, width, height)
    return (left_ratio + right_ratio) / 2.0

def verify_blink_challenge(open_eye_frame, closed_eye_frame):
    """Basic two-image blink challenge. This is not certified anti-spoofing."""
    open_ratio = get_eye_ratio(open_eye_frame)
    closed_ratio = get_eye_ratio(closed_eye_frame)

    # Typical open-eye EAR is higher than closed-eye EAR. A minimum gap
    # helps reject two identical images or captures with no visible blink.
    if open_ratio < 0.20:
        return False, open_ratio, closed_ratio, "First capture must show both eyes open."
    if closed_ratio > 0.19:
        return False, open_ratio, closed_ratio, "Second capture must show both eyes closed after blinking."
    if (open_ratio - closed_ratio) < 0.045:
        return False, open_ratio, closed_ratio, "Blink movement was not clear. Please capture again."
    return True, open_ratio, closed_ratio, "Blink challenge passed."


def save_session_attendance(session_id, student_id, department, semester, section):
    """Insert attendance only if the student belongs to the selected class section."""
    conn = get_connection()
    try:
        session_row = conn.execute("""
            SELECT se.section, su.department, su.semester
            FROM sessions se
            JOIN subjects su ON su.subject_id = se.subject_id
            WHERE se.session_id = ?
        """, (session_id,)).fetchone()

        if not session_row:
            return None
        if (session_row[0] != section or session_row[1] != department
                or int(session_row[2]) != int(semester)):
            return None

        eligible_student = conn.execute("""
            SELECT 1
            FROM students
            WHERE student_id = ?
              AND department = ?
              AND semester = ?
              AND section = ?
            LIMIT 1
        """, (student_id, department, semester, section)).fetchone()

        if not eligible_student:
            return None

        existing = conn.execute("""
            SELECT 1 FROM attendance
            WHERE session_id = ? AND student_id = ?
            LIMIT 1
        """, (session_id, student_id)).fetchone()

        if existing:
            return False

        marked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = conn.execute("""
            INSERT OR IGNORE INTO attendance
            (session_id, student_id, status, marked_at)
            VALUES (?, ?, 'Present', ?)
        """, (session_id, student_id, marked_at))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()



# ==========================================
# ROLE-BASED LOGIN
# ==========================================

if "user_role" not in st.session_state:
    st.session_state["user_role"] = None
if "teacher_id" not in st.session_state:
    st.session_state["teacher_id"] = None
if "hod_id" not in st.session_state:
    st.session_state["hod_id"] = None
if "hod_department" not in st.session_state:
    st.session_state["hod_department"] = None
if "student_id" not in st.session_state:
    st.session_state["student_id"] = None
if "display_name" not in st.session_state:
    st.session_state["display_name"] = None

if st.session_state["user_role"] is None:
    st.title("🔐 SmartAttendance Login")
    st.write("Sign in with your Admin, HOD, Teacher or Student account.")

    with st.form("role_login_form"):
        login_role = st.selectbox("Login as", ["Admin", "HOD", "Teacher", "Student"])
        login_username = st.text_input("Username")
        login_password = st.text_input("Password", type="password")
        login_submitted = st.form_submit_button("Login", type="primary")

    if login_submitted:
        if login_role == "Admin":
            entered_hash = hashlib.sha256(login_password.encode("utf-8")).hexdigest()
            if login_username.strip() == ADMIN_USERNAME and entered_hash == ADMIN_PASSWORD_HASH:
                st.session_state["user_role"] = "admin"
                st.session_state["display_name"] = "Administrator"
                st.rerun()
            else:
                st.error("Incorrect admin username or password.")
        elif login_role == "HOD":
            conn = get_connection()
            try:
                row = conn.execute("""
                    SELECT hod_id, full_name, department, password_hash
                    FROM hods
                    WHERE username = ? AND is_active = 1
                """, (login_username.strip(),)).fetchone()
            finally:
                conn.close()

            if row and verify_password(login_password, row[3]):
                st.session_state["user_role"] = "hod"
                st.session_state["hod_id"] = row[0]
                st.session_state["hod_department"] = row[2]
                st.session_state["display_name"] = row[1]
                st.rerun()
            else:
                st.error("Invalid HOD credentials or inactive account.")
        elif login_role == "Teacher":
            conn = get_connection()
            try:
                row = conn.execute("""
                    SELECT teacher_id, full_name, password_hash
                    FROM teachers WHERE username = ? AND is_active = 1
                """, (login_username.strip(),)).fetchone()
            finally:
                conn.close()

            if row and verify_password(login_password, row[2]):
                st.session_state["user_role"] = "teacher"
                st.session_state["teacher_id"] = row[0]
                st.session_state["display_name"] = row[1]
                st.rerun()
            else:
                st.error("Incorrect teacher username or password.")
        elif login_role == "Student":
            conn = get_connection()
            try:
                row = conn.execute("""
                    SELECT s.student_id, s.name, sa.password_hash
                    FROM student_accounts sa
                    JOIN students s ON s.student_id = sa.student_id
                    WHERE sa.student_id = ? AND sa.is_active = 1
                """, (login_username.strip(),)).fetchone()
            finally:
                conn.close()

            if row and verify_password(login_password, row[2]):
                st.session_state["user_role"] = "student"
                st.session_state["student_id"] = row[0]
                st.session_state["display_name"] = row[1]
                st.rerun()
            else:
                st.error("Invalid Student ID or password, or account is inactive.")

    st.info("Default admin login: username `admin`, password `Admin@123`.")
    st.caption("Student login credentials are created by the Admin.")
    st.stop()


# ==========================================
# SIDEBAR NAVIGATION
# ==========================================

st.sidebar.title("🎓 SmartAttendance")
st.sidebar.caption("University Attendance Management")
st.sidebar.write(f"Signed in: **{st.session_state.get('display_name', '')}**")
st.sidebar.caption(f"Role: {st.session_state['user_role'].title()}")

if st.sidebar.button("🔒 Logout", use_container_width=True):
    for key in ["user_role", "teacher_id", "hod_id", "hod_department", "student_id", "display_name"]:
        st.session_state[key] = None
    st.rerun()

st.sidebar.divider()

if st.session_state["user_role"] == "admin":
    page = st.sidebar.radio("NAVIGATION", [
        "Dashboard", "HOD Management", "Teacher Management", "Subject Assignment",
        "Register Student", "Student Account Management", "Students", "Subjects",
        "Create Attendance Session", "Attendance Records", "Face Recognition Test"
    ])
elif st.session_state["user_role"] == "hod":
    page = st.sidebar.radio("NAVIGATION", [
        "HOD Dashboard", "Department Teachers", "Department Students",
        "Department Subjects", "Department Attendance"
    ])
elif st.session_state["user_role"] == "student":
    page = st.sidebar.radio("NAVIGATION", [
        "Student Dashboard", "My Attendance History"
    ])
else:
    page = st.sidebar.radio("NAVIGATION", [
        "Teacher Dashboard", "Take Attendance", "My Subjects", "My Attendance Reports"
    ])

st.sidebar.divider()
st.sidebar.info(
    "Manage university data." if st.session_state["user_role"] == "admin"
    else (f"Department access: {st.session_state.get('hod_department')}"
          if st.session_state["user_role"] == "hod"
          else ("View only your own attendance records."
                if st.session_state["user_role"] == "student"
                else "You can access only your assigned subjects and their reports."))
)


# ==========================================
# STUDENT PAGES (OWN RECORDS ONLY)
# ==========================================

if page == "Student Dashboard" and st.session_state["user_role"] == "student":
    sid = st.session_state["student_id"]
    student = fetch_data("""
        SELECT student_id, name, department, semester, section
        FROM students WHERE student_id = ?
    """, (sid,))

    if student.empty:
        st.error("Student profile not found. Contact the Admin.")
    else:
        profile = student.iloc[0]
        st.title(f"🎓 Welcome, {profile['name']}")
        st.caption(
            f"Student ID: {sid} | Department: {profile['department']} | "
            f"Semester: {profile['semester']} | Section: {profile['section'] or 'Not assigned'}"
        )

        subject_summary = fetch_data("""
            SELECT su.subject_id, su.subject_name,
                   COUNT(DISTINCT se.session_id) AS total_classes,
                   SUM(CASE WHEN LOWER(COALESCE(a.status, '')) = 'present' THEN 1 ELSE 0 END) AS attended
            FROM subjects su
            LEFT JOIN sessions se
                   ON se.subject_id = su.subject_id AND se.section = ?
            LEFT JOIN attendance a
                   ON a.session_id = se.session_id AND a.student_id = ?
            WHERE su.department = ? AND su.semester = ?
            GROUP BY su.subject_id, su.subject_name
            ORDER BY su.subject_name
        """, (profile["section"], sid, profile["department"], int(profile["semester"])))

        if not subject_summary.empty:
            subject_summary["attended"] = subject_summary["attended"].fillna(0).astype(int)
            subject_summary["total_classes"] = subject_summary["total_classes"].fillna(0).astype(int)
            subject_summary["attendance_percentage"] = np.where(
                subject_summary["total_classes"] > 0,
                subject_summary["attended"] / subject_summary["total_classes"] * 100,
                0
            ).round(1)
            total_classes = int(subject_summary["total_classes"].sum())
            total_attended = int(subject_summary["attended"].sum())
            overall = (total_attended / total_classes * 100) if total_classes else 0

            c1, c2, c3 = st.columns(3)
            c1.metric("Overall Attendance", f"{overall:.1f}%")
            c2.metric("Classes Attended", total_attended)
            c3.metric("Total Classes", total_classes)

            st.subheader("Subject-wise Attendance")
            display_summary = subject_summary[[
                "subject_name", "attended", "total_classes", "attendance_percentage"
            ]].rename(columns={
                "subject_name": "Subject",
                "attended": "Classes Attended",
                "total_classes": "Total Classes",
                "attendance_percentage": "Attendance %"
            })
            st.dataframe(display_summary, use_container_width=True, hide_index=True)

            low_attendance = subject_summary[
                (subject_summary["total_classes"] > 0) &
                (subject_summary["attendance_percentage"] < 75)
            ]
            if not low_attendance.empty:
                st.warning("Attendance below 75% in: " + ", ".join(low_attendance["subject_name"].tolist()))
            else:
                st.success("Your attendance is 75% or above in every subject with recorded classes.")

            chart_data = subject_summary[subject_summary["total_classes"] > 0]
            if not chart_data.empty:
                fig = px.bar(
                    chart_data, x="subject_name", y="attendance_percentage",
                    range_y=[0, 100], text="attendance_percentage",
                    title="Attendance Percentage by Subject",
                    labels={"subject_name": "Subject", "attendance_percentage": "Attendance (%)"},
                    template="plotly_dark"
                )
                fig.update_traces(texttemplate="%{text:.1f}%", textposition="outside")
                fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
                st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No subjects are currently listed for your department and semester.")

elif page == "My Attendance History" and st.session_state["user_role"] == "student":
    sid = st.session_state["student_id"]
    st.title("📋 My Attendance History")
    history = fetch_data("""
        SELECT se.session_date AS Date, se.start_time AS Time,
               su.subject_name AS Subject, a.status AS Status, a.marked_at AS "Marked At"
        FROM attendance a
        JOIN sessions se ON se.session_id = a.session_id
        JOIN subjects su ON su.subject_id = se.subject_id
        WHERE a.student_id = ?
        ORDER BY se.session_date DESC, se.start_time DESC
    """, (sid,))
    if history.empty:
        st.info("No attendance history found yet.")
    else:
        st.metric("Attendance Records", len(history))
        st.dataframe(history, use_container_width=True, hide_index=True)
        st.download_button(
            "Download My Attendance History CSV",
            data=history.to_csv(index=False).encode("utf-8"),
            file_name=f"attendance_history_{sid}.csv",
            mime="text/csv"
        )


# ==========================================
# HOD PAGES (DEPARTMENT-SCOPED, READ-ONLY)
# ==========================================

if page == "HOD Dashboard" and st.session_state["user_role"] == "hod":
    dept = st.session_state["hod_department"]
    st.title("🏢 HOD Dashboard")
    st.caption(f"Department: {dept}")
    try:
        student_count = fetch_data(
            "SELECT COUNT(*) AS n FROM students WHERE department = ?", (dept,)
        ).iloc[0]["n"]
        teacher_count = fetch_data(
            "SELECT COUNT(*) AS n FROM teachers WHERE department = ? AND is_active = 1", (dept,)
        ).iloc[0]["n"]
        subject_count = fetch_data(
            "SELECT COUNT(*) AS n FROM subjects WHERE department = ?", (dept,)
        ).iloc[0]["n"]
        attendance_count = fetch_data("""
            SELECT COUNT(*) AS n
            FROM attendance a
            JOIN sessions se ON se.session_id = a.session_id
            JOIN subjects su ON su.subject_id = se.subject_id
            WHERE su.department = ?
        """, (dept,)).iloc[0]["n"]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Department Students", int(student_count))
        c2.metric("Active Teachers", int(teacher_count))
        c3.metric("Department Subjects", int(subject_count))
        c4.metric("Attendance Records", int(attendance_count))
        st.info("This HOD view is limited to the assigned department.")
    except Exception as error:
        st.error(f"Could not load department dashboard: {error}")

elif page == "Department Teachers" and st.session_state["user_role"] == "hod":
    dept = st.session_state["hod_department"]
    st.title("👩‍🏫 Department Teachers")
    teachers = fetch_data("""
        SELECT teacher_id, full_name, username, is_active, created_at
        FROM teachers WHERE department = ? ORDER BY full_name
    """, (dept,))
    if teachers.empty:
        st.info("No teachers are currently assigned to this department.")
    else:
        st.dataframe(teachers, use_container_width=True, hide_index=True)

elif page == "Department Students" and st.session_state["user_role"] == "hod":
    dept = st.session_state["hod_department"]
    st.title("🎓 Department Students")
    students = fetch_data("""
        SELECT student_id, name, department, semester, section
        FROM students WHERE department = ? ORDER BY semester, section, name
    """, (dept,))
    st.metric("Total Students", len(students))
    if students.empty:
        st.info("No students found in this department.")
    else:
        st.dataframe(students, use_container_width=True, hide_index=True)
        st.download_button(
            "Download Department Students CSV",
            data=students.to_csv(index=False).encode("utf-8"),
            file_name="department_students.csv",
            mime="text/csv"
        )

elif page == "Department Subjects" and st.session_state["user_role"] == "hod":
    dept = st.session_state["hod_department"]
    st.title("📚 Department Subjects")
    subjects = fetch_data("""
        SELECT subject_id, subject_name, department, semester
        FROM subjects WHERE department = ? ORDER BY semester, subject_name
    """, (dept,))
    if subjects.empty:
        st.info("No subjects found in this department.")
    else:
        st.dataframe(subjects, use_container_width=True, hide_index=True)

elif page == "Department Attendance" and st.session_state["user_role"] == "hod":
    dept = st.session_state["hod_department"]
    st.title("📋 Department Attendance")
    records = fetch_data("""
        SELECT a.session_id, a.student_id, st.name AS student_name,
               su.subject_name AS subject, st.semester, st.section,
               se.session_date AS date, a.status, a.marked_at
        FROM attendance a
        JOIN students st ON st.student_id = a.student_id
        JOIN sessions se ON se.session_id = a.session_id
        JOIN subjects su ON su.subject_id = se.subject_id
        WHERE su.department = ?
        ORDER BY se.session_date DESC, a.attendance_id DESC
    """, (dept,))
    if records.empty:
        st.info("No attendance records found for this department.")
    else:
        col1, col2 = st.columns(2)
        with col1:
            hod_sections = ["All"] + sorted(records["section"].dropna().astype(str).unique().tolist())
            hod_section_filter = st.selectbox("Filter by Section", hod_sections, key="hod_attendance_section")
        with col2:
            hod_semesters = ["All"] + sorted(records["semester"].dropna().astype(int).unique().tolist())
            hod_semester_filter = st.selectbox("Filter by Semester", hod_semesters, key="hod_attendance_semester")
        filtered_records = records.copy()
        if hod_section_filter != "All":
            filtered_records = filtered_records[filtered_records["section"].astype(str) == hod_section_filter]
        if hod_semester_filter != "All":
            filtered_records = filtered_records[filtered_records["semester"].astype(int) == int(hod_semester_filter)]
        st.metric("Filtered Attendance Records", len(filtered_records))
        st.dataframe(filtered_records, use_container_width=True, hide_index=True)
        st.download_button(
            "Download Department Attendance CSV",
            data=filtered_records.to_csv(index=False).encode("utf-8"),
            file_name="department_attendance.csv",
            mime="text/csv"
        )


# ==========================================
# TEACHER PAGES
# ==========================================

if page == "Teacher Dashboard" and st.session_state["user_role"] == "teacher":
    st.title("👩‍🏫 Teacher Dashboard")
    st.write(f"Welcome, {st.session_state.get('display_name', 'Teacher')}!")
    tid = st.session_state["teacher_id"]
    try:
        assigned = fetch_data("""
            SELECT s.subject_id, s.subject_name, s.department, s.semester
            FROM teacher_subjects ts JOIN subjects s ON s.subject_id = ts.subject_id
            WHERE ts.teacher_id = ? ORDER BY s.semester, s.subject_name
        """, (tid,))
        st.metric("My Assigned Subjects", len(assigned))
        if assigned.empty:
            st.warning("No subjects assigned yet. Contact the admin.")
        else:
            st.dataframe(assigned, use_container_width=True, hide_index=True)
        recent = fetch_data("""
            SELECT a.session_id, a.student_id, st.name AS student_name,
                   sub.subject_name, st.semester, st.section,
                   se.session_date, a.status, a.marked_at
            FROM attendance a
            JOIN students st ON st.student_id = a.student_id
            JOIN sessions se ON se.session_id = a.session_id
            JOIN subjects sub ON sub.subject_id = se.subject_id
            JOIN teacher_subjects ts ON ts.subject_id = sub.subject_id
            WHERE ts.teacher_id = ? ORDER BY a.attendance_id DESC LIMIT 20
        """, (tid,))
        st.subheader("Recent Attendance in My Subjects")
        if recent.empty:
            st.info("No attendance records found for your assigned subjects.")
        else:
            st.dataframe(recent, use_container_width=True, hide_index=True)
    except Exception as error:
        st.error(f"Could not load teacher dashboard: {error}")

elif page == "Take Attendance" and st.session_state["user_role"] == "teacher":
    st.title("📸 Face Recognition Attendance")
    st.caption("Select one of your assigned sessions, capture a student's face, and mark attendance.")

    tid = st.session_state["teacher_id"]

    assigned_sessions = fetch_data("""
        SELECT se.session_id, se.subject_id, su.subject_name,
               su.department, su.semester, se.session_date, se.start_time,
               se.section
        FROM teacher_subjects ts
        JOIN subjects su ON su.subject_id = ts.subject_id
        JOIN sessions se ON se.subject_id = su.subject_id
        WHERE ts.teacher_id = ?
        ORDER BY se.session_date DESC, se.start_time DESC, se.session_id DESC
    """, (tid,))

    if assigned_sessions.empty:
        st.warning("No sessions found for your assigned subjects.")
        st.info("Ask the Admin to assign a subject and ensure an attendance session exists for it.")
    else:
        session_labels = {
            f"Session {int(row.session_id)} — {row.subject_name} | {row.session_date} {row.start_time}": int(row.session_id)
            for row in assigned_sessions.itertuples(index=False)
        }

        selected_session_label = st.selectbox(
            "Select Attendance Session",
            list(session_labels.keys()),
            key="teacher_attendance_session"
        )
        selected_session_id = session_labels[selected_session_label]
        selected_session = assigned_sessions.loc[
            assigned_sessions["session_id"] == selected_session_id
        ].iloc[0]
        selected_department = selected_session["department"]
        selected_semester = int(selected_session["semester"])

        saved_section = selected_session["section"]
        if pd.isna(saved_section) or not saved_section:
            section_choice = st.selectbox(
                "Assign a section to this session",
                options=["A", "B"],
                index=None,
                placeholder="Choose Section A or B",
                key=f"teacher_section_setup_{selected_session_id}"
            )
            if st.button("Save Section for This Session", type="primary",
                         key=f"save_session_section_{selected_session_id}"):
                if section_choice not in ["A", "B"]:
                    st.warning("Choose a section before continuing.")
                else:
                    conn = get_connection()
                    try:
                        conn.execute(
                            "UPDATE sessions SET section = ? WHERE session_id = ? AND section IS NULL",
                            (section_choice, selected_session_id)
                        )
                        conn.commit()
                        st.success(f"Session assigned to Section {section_choice}.")
                        st.rerun()
                    finally:
                        conn.close()
            st.info("Assign a section to this session before marking attendance. The section is saved permanently for this session.")
            st.stop()
        else:
            selected_section = str(saved_section)
            st.text_input("Session Section", value=selected_section, disabled=True,
                          key=f"teacher_section_locked_{selected_session_id}")

        st.caption(
            f"Attendance will be matched only against {selected_department}, "
            f"Semester {selected_semester}, Section {selected_section}."
        )

        st.info(
            "Basic blink check: capture one image with eyes open, then ask the student "
            "to blink and capture a second image with eyes closed. This is a basic "
            "challenge only, not certified anti-spoofing protection."
        )

        if mp is None:
            st.error("MediaPipe Tasks could not be imported. Check the terminal for the import error.")
        else:
            open_eye_photo = st.camera_input(
                "1. Capture face with both eyes OPEN",
                key=f"teacher_camera_open_{selected_session_id}"
            )
            closed_eye_photo = st.camera_input(
                "2. Ask the student to blink, then capture with both eyes CLOSED",
                key=f"teacher_camera_closed_{selected_session_id}"
            )

            if st.button("Verify Blink, Recognize & Mark Attendance", type="primary",
                         key="recognize_mark_attendance"):
                if open_eye_photo is None or closed_eye_photo is None:
                    st.warning("Capture both the open-eye and closed-eye images first.")
                else:
                    open_bytes = np.frombuffer(open_eye_photo.getvalue(), dtype=np.uint8)
                    closed_bytes = np.frombuffer(closed_eye_photo.getvalue(), dtype=np.uint8)
                    open_frame = cv2.imdecode(open_bytes, cv2.IMREAD_COLOR)
                    closed_frame = cv2.imdecode(closed_bytes, cv2.IMREAD_COLOR)

                    if open_frame is None or closed_frame is None:
                        st.error("Could not read one of the captured images. Please capture again.")
                    else:
                        try:
                            with st.spinner("Checking blink and recognizing face..."):
                                blink_ok, open_ratio, closed_ratio, blink_message = verify_blink_challenge(
                                    open_frame, closed_frame
                                )
                            st.caption(
                                f"Eye ratio — open: {open_ratio:.3f} | closed: {closed_ratio:.3f}"
                            )
                            if not blink_ok:
                                st.error(blink_message)
                            else:
                                st.success(blink_message)
                                matched_student, match_distance = identify_student_from_frame(
                                    open_frame,
                                    selected_department,
                                    selected_semester,
                                    selected_section
                                )

                                if matched_student is None:
                                    st.error(
                                        f"No registered student matched this face. "
                                        f"Best distance: {match_distance:.3f}"
                                    )
                                else:
                                    was_saved = save_session_attendance(
                                        selected_session_id,
                                        matched_student["student_id"],
                                        selected_department,
                                        selected_semester,
                                        selected_section
                                    )
                                    if was_saved is None:
                                        st.error("The recognized student does not belong to the selected class section.")
                                    elif was_saved:
                                        st.success(
                                            f"Attendance marked: {matched_student['name']} "
                                            f"({matched_student['student_id']})"
                                        )
                                    else:
                                        st.warning(
                                            f"Attendance already marked for {matched_student['name']} "
                                            "in this session. Duplicate prevented."
                                        )
                                    st.caption(f"Face match distance: {match_distance:.3f}")
                        except ValueError as error:
                            st.warning(str(error))
                        except Exception as error:
                            st.error(f"Face recognition failed: {error}")

        session_records = fetch_data("""
            SELECT a.student_id, s.name AS student_name, s.section,
                   a.status, a.marked_at
            FROM attendance a
            JOIN students s ON s.student_id = a.student_id
            WHERE a.session_id = ?
              AND s.department = ?
              AND s.semester = ?
              AND s.section = ?
            ORDER BY a.marked_at DESC
        """, (selected_session_id, selected_department, selected_semester, selected_section))

        st.subheader("Attendance Already Marked in This Session")
        if session_records.empty:
            st.info("No attendance marked in this session yet.")
        else:
            st.dataframe(session_records, use_container_width=True, hide_index=True)
            st.metric("Students Marked Present", len(session_records))


elif page == "My Subjects" and st.session_state["user_role"] == "teacher":
    st.title("📚 My Assigned Subjects")
    try:
        assigned = fetch_data("""
            SELECT s.subject_id, s.subject_name, s.department, s.semester
            FROM teacher_subjects ts JOIN subjects s ON s.subject_id = ts.subject_id
            WHERE ts.teacher_id = ? ORDER BY s.semester, s.subject_name
        """, (st.session_state["teacher_id"],))
        if assigned.empty:
            st.info("No subjects assigned yet. Contact the admin.")
        else:
            st.dataframe(assigned, use_container_width=True, hide_index=True)
    except Exception as error:
        st.error(f"Could not load assigned subjects: {error}")

elif page == "My Attendance Reports" and st.session_state["user_role"] == "teacher":
    st.title("📋 My Attendance Reports")
    try:
        records = fetch_data("""
            SELECT a.session_id, a.student_id, st.name AS student_name,
                   sub.subject_name AS subject, st.semester, st.section,
                   se.session_date AS date, a.status, a.marked_at
            FROM attendance a
            JOIN students st ON st.student_id = a.student_id
            JOIN sessions se ON se.session_id = a.session_id
            JOIN subjects sub ON sub.subject_id = se.subject_id
            JOIN teacher_subjects ts ON ts.subject_id = sub.subject_id
            WHERE ts.teacher_id = ? ORDER BY a.attendance_id DESC
        """, (st.session_state["teacher_id"],))
        if records.empty:
            st.info("No attendance records found for your assigned subjects.")
        else:
            col1, col2 = st.columns(2)
            with col1:
                teacher_sections = ["All"] + sorted(records["section"].dropna().astype(str).unique().tolist())
                teacher_section_filter = st.selectbox("Filter by Section", teacher_sections, key="teacher_report_section")
            with col2:
                teacher_semesters = ["All"] + sorted(records["semester"].dropna().astype(int).unique().tolist())
                teacher_semester_filter = st.selectbox("Filter by Semester", teacher_semesters, key="teacher_report_semester")
            filtered_records = records.copy()
            if teacher_section_filter != "All":
                filtered_records = filtered_records[filtered_records["section"].astype(str) == teacher_section_filter]
            if teacher_semester_filter != "All":
                filtered_records = filtered_records[filtered_records["semester"].astype(int) == int(teacher_semester_filter)]
            st.metric("Filtered Attendance Records", len(filtered_records))
            st.dataframe(filtered_records, use_container_width=True, hide_index=True)
            st.download_button(
                "📥 Download My Attendance CSV",
                data=filtered_records.to_csv(index=False).encode("utf-8"),
                file_name="my_attendance_report.csv",
                mime="text/csv"
            )
    except Exception as error:
        st.error(f"Could not load reports: {error}")

elif page == "HOD Management" and st.session_state["user_role"] == "admin":
    st.title("🏢 HOD Management")
    st.write("Create HOD accounts and assign each account to one department.")

    departments = fetch_data(
        "SELECT department_name FROM departments ORDER BY department_name"
    )["department_name"].dropna().tolist()

    if not departments:
        st.warning("No departments found. Add a department through the existing database setup first.")
    else:
        with st.form("create_hod_form"):
            hod_name = st.text_input("HOD Full Name")
            hod_username = st.text_input("HOD Username")
            hod_department = st.selectbox("Assign Department", departments)
            hod_password = st.text_input("Temporary Password", type="password")
            create_hod = st.form_submit_button("Create HOD Account", type="primary")

        if create_hod:
            if not hod_name.strip() or not hod_username.strip() or not hod_password:
                st.error("Please complete all fields.")
            elif len(hod_password) < 8:
                st.error("Use a password with at least 8 characters.")
            else:
                conn = get_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("""
                        INSERT INTO hods (username, full_name, department, password_hash)
                        VALUES (?, ?, ?, ?)
                    """, (
                        hod_username.strip(), hod_name.strip(),
                        hod_department, hash_password(hod_password)
                    ))
                    hod_id_new = cur.lastrowid
                    cur.execute("""
                        INSERT INTO audit_logs
                        (actor_role, actor_id, action, target_type, target_id, details)
                        VALUES ('admin', 'admin', 'CREATE_HOD', 'hod', ?, ?)
                    """, (str(hod_id_new), f"Created HOD for department {hod_department}"))
                    conn.commit()
                    st.success("HOD account created successfully.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("This HOD username already exists.")
                except Exception as error:
                    st.error(f"Could not create HOD account: {error}")
                finally:
                    conn.close()

    st.divider()
    st.subheader("Registered HOD Accounts")
    hods = fetch_data("""
        SELECT hod_id, full_name, username, department,
               CASE WHEN is_active = 1 THEN 'Active' ELSE 'Inactive' END AS account_status,
               created_at
        FROM hods ORDER BY department, full_name
    """)
    if hods.empty:
        st.info("No HOD accounts created yet.")
    else:
        st.dataframe(hods, use_container_width=True, hide_index=True)
        account_options = {
            f"{row.full_name} (@{row.username}) — {row.department} [{row.account_status}]": int(row.hod_id)
            for row in hods.itertuples()
        }
        selected_hod_label = st.selectbox("Select HOD account to update", list(account_options))
        selected_hod_id = account_options[selected_hod_label]
        selected_status = int(fetch_data(
            "SELECT is_active FROM hods WHERE hod_id = ?", (selected_hod_id,)
        ).iloc[0]["is_active"])
        if selected_status:
            if st.button("Deactivate Selected HOD", type="secondary"):
                conn = get_connection()
                try:
                    conn.execute("UPDATE hods SET is_active = 0 WHERE hod_id = ?", (selected_hod_id,))
                    conn.execute("""
                        INSERT INTO audit_logs
                        (actor_role, actor_id, action, target_type, target_id, details)
                        VALUES ('admin', 'admin', 'DEACTIVATE_HOD', 'hod', ?, 'HOD account deactivated')
                    """, (str(selected_hod_id),))
                    conn.commit()
                    st.success("HOD account deactivated.")
                    st.rerun()
                finally:
                    conn.close()
        else:
            if st.button("Activate Selected HOD", type="primary"):
                conn = get_connection()
                try:
                    conn.execute("UPDATE hods SET is_active = 1 WHERE hod_id = ?", (selected_hod_id,))
                    conn.execute("""
                        INSERT INTO audit_logs
                        (actor_role, actor_id, action, target_type, target_id, details)
                        VALUES ('admin', 'admin', 'ACTIVATE_HOD', 'hod', ?, 'HOD account activated')
                    """, (str(selected_hod_id),))
                    conn.commit()
                    st.success("HOD account activated.")
                    st.rerun()
                finally:
                    conn.close()


elif page == "Student Account Management" and st.session_state["user_role"] == "admin":
    st.title("🎓 Student Account Management")
    st.write("Create or update login credentials for already registered students.")

    students_for_accounts = fetch_data("""
        SELECT s.student_id, s.name, s.department, s.semester, s.section,
               CASE WHEN sa.student_id IS NULL THEN 'Not Created'
                    WHEN sa.is_active = 1 THEN 'Active'
                    ELSE 'Inactive' END AS account_status
        FROM students s
        LEFT JOIN student_accounts sa ON sa.student_id = s.student_id
        ORDER BY s.name
    """)

    if students_for_accounts.empty:
        st.info("No registered students found. Register students first.")
    else:
        st.dataframe(students_for_accounts, use_container_width=True, hide_index=True)
        student_options = {
            f"{r.student_id} — {r.name} ({r.department}, Sem {r.semester}, Section {r.section or 'N/A'})": r.student_id
            for r in students_for_accounts.itertuples()
        }
        with st.form("student_account_form"):
            chosen_student_label = st.selectbox("Select Student", list(student_options))
            new_student_password = st.text_input("Set / Reset Password", type="password")
            save_student_account = st.form_submit_button("Save Student Account", type="primary")

        if save_student_account:
            chosen_student_id = student_options[chosen_student_label]
            if len(new_student_password) < 8:
                st.error("Password must contain at least 8 characters.")
            else:
                conn = get_connection()
                try:
                    conn.execute("""
                        INSERT INTO student_accounts (student_id, password_hash, is_active)
                        VALUES (?, ?, 1)
                        ON CONFLICT(student_id) DO UPDATE SET
                            password_hash = excluded.password_hash,
                            is_active = 1
                    """, (chosen_student_id, hash_password(new_student_password)))
                    conn.commit()
                    st.success(f"Student login saved for ID {chosen_student_id}.")
                    st.rerun()
                except Exception as error:
                    st.error(f"Could not save student account: {error}")
                finally:
                    conn.close()

        st.caption("Login ID is the Student ID. Saving again resets the password and reactivates the account.")


elif page == "Teacher Management" and st.session_state["user_role"] == "admin":
    st.title("👩‍🏫 Teacher Management")
    st.write("Create teacher accounts. Teacher passwords are stored as salted PBKDF2 hashes.")
    with st.form("create_teacher_form"):
        teacher_name = st.text_input("Teacher Full Name")
        teacher_username = st.text_input("Teacher Username")
        teacher_password = st.text_input("Temporary Password", type="password")
        create_teacher = st.form_submit_button("Create Teacher Account", type="primary")
    if create_teacher:
        if not teacher_name.strip() or not teacher_username.strip() or not teacher_password:
            st.error("Please complete all fields.")
        elif len(teacher_password) < 8:
            st.error("Use a password with at least 8 characters.")
        else:
            conn = get_connection()
            try:
                conn.execute("""
                    INSERT INTO teachers (username, full_name, password_hash)
                    VALUES (?, ?, ?)
                """, (teacher_username.strip(), teacher_name.strip(), hash_password(teacher_password)))
                conn.commit()
                st.success("Teacher account created successfully.")
                st.rerun()
            except sqlite3.IntegrityError:
                st.error("That teacher username already exists.")
            except Exception as error:
                st.error(f"Could not create teacher: {error}")
            finally:
                conn.close()
    st.divider()
    st.subheader("Registered Teachers")
    try:
        teachers = fetch_data("SELECT teacher_id, username, full_name, created_at FROM teachers ORDER BY full_name")
        if teachers.empty:
            st.info("No teacher accounts created yet.")
        else:
            st.dataframe(teachers, use_container_width=True, hide_index=True)
    except Exception as error:
        st.error(f"Could not load teachers: {error}")

elif page == "Subject Assignment" and st.session_state["user_role"] == "admin":
    st.title("🔗 Assign Subjects to Teachers")
    try:
        conn = get_connection()
        teachers = conn.execute("SELECT teacher_id, full_name, username FROM teachers ORDER BY full_name").fetchall()
        subjects = conn.execute("SELECT subject_id, subject_name, department, semester FROM subjects ORDER BY semester, subject_name").fetchall()
        conn.close()
        if not teachers:
            st.warning("Create a teacher account first in Teacher Management.")
        elif not subjects:
            st.warning("Add subjects first using your existing add_subject.py script.")
        else:
            teacher_labels = {f"{t[1]} (@{t[2]})": t[0] for t in teachers}
            subject_labels = {f"{s[1]} — {s[2]}, Semester {s[3]} [{s[0]}]": s[0] for s in subjects}
            with st.form("assign_subject_form"):
                selected_teacher = st.selectbox("Select Teacher", list(teacher_labels))
                selected_subject = st.selectbox("Select Subject", list(subject_labels))
                assign = st.form_submit_button("Assign Subject", type="primary")
            if assign:
                conn = get_connection()
                try:
                    conn.execute("""
                        INSERT OR IGNORE INTO teacher_subjects (teacher_id, subject_id)
                        VALUES (?, ?)
                    """, (teacher_labels[selected_teacher], subject_labels[selected_subject]))
                    conn.commit()
                    st.success("Subject assignment saved.")
                except Exception as error:
                    st.error(f"Could not assign subject: {error}")
                finally:
                    conn.close()
            st.divider()
            st.subheader("Current Assignments")
            assignments = fetch_data("""
                SELECT t.full_name AS teacher, t.username, s.subject_name AS subject,
                       s.department, s.semester, s.subject_id
                FROM teacher_subjects ts
                JOIN teachers t ON t.teacher_id = ts.teacher_id
                JOIN subjects s ON s.subject_id = ts.subject_id
                ORDER BY t.full_name, s.subject_name
            """)
            if assignments.empty:
                st.info("No subject assignments yet.")
            else:
                st.dataframe(assignments, use_container_width=True, hide_index=True)
    except Exception as error:
        st.error(f"Could not load subject assignments: {error}")


# ==========================================
# ADMIN: CREATE ATTENDANCE SESSION
# ==========================================

if page == "Create Attendance Session" and st.session_state["user_role"] == "admin":
    st.title("🗓️ Create Attendance Session")
    st.caption("Create a class session for a subject. The assigned teacher can then select it to mark attendance.")

    try:
        subjects = fetch_data("""
            SELECT subject_id, subject_name, department, semester
            FROM subjects
            ORDER BY department, semester, subject_name
        """)

        if subjects.empty:
            st.warning("No subjects are available. Add a subject before creating a session.")
        else:
            subject_labels = {
                f"{row.subject_name} — {row.department}, Semester {row.semester} [{row.subject_id}]": row.subject_id
                for row in subjects.itertuples(index=False)
            }

            with st.form("create_attendance_session_form"):
                selected_subject_label = st.selectbox(
                    "Select Subject",
                    list(subject_labels.keys())
                )
                session_date = st.date_input("Session Date")
                start_time = st.time_input("Start Time")
                create_session = st.form_submit_button(
                    "Create Attendance Session",
                    type="primary"
                )

            if create_session:
                conn = get_connection()
                try:
                    conn.execute("""
                        INSERT INTO sessions (subject_id, session_date, start_time)
                        VALUES (?, ?, ?)
                    """, (
                        subject_labels[selected_subject_label],
                        session_date.strftime("%Y-%m-%d"),
                        start_time.strftime("%H:%M")
                    ))
                    conn.commit()
                    st.success("Attendance session created successfully. The assigned teacher can now see it under Take Attendance.")
                except Exception as error:
                    st.error(f"Could not create attendance session: {error}")
                finally:
                    conn.close()

            st.divider()
            st.subheader("Existing Attendance Sessions")
            sessions = fetch_data("""
                SELECT se.session_id, su.subject_name, su.department,
                       su.semester, se.session_date, se.start_time, se.section
                FROM sessions se
                JOIN subjects su ON su.subject_id = se.subject_id
                ORDER BY se.session_date DESC, se.start_time DESC, se.session_id DESC
            """)
            if sessions.empty:
                st.info("No attendance sessions have been created yet.")
            else:
                st.dataframe(sessions, use_container_width=True, hide_index=True)

    except Exception as error:
        st.error(f"Could not load session creation page: {error}")


# ==========================================
# ADMIN DASHBOARD AND EXISTING PAGES
# ==========================================

# ==========================================
# DASHBOARD
# ==========================================

if page == "Dashboard" and st.session_state["user_role"] == "admin":

    st.title("📊 Admin Dashboard")

    st.write(
        "Monitor students, subjects and attendance sessions."
    )

    try:

        students = fetch_data("""
            SELECT
                student_id,
                name,
                department,
                semester,
                section
            FROM students
        """)

        subjects = fetch_data("""
            SELECT
                subject_id,
                subject_name,
                department,
                semester
            FROM subjects
        """)

        sessions = fetch_data("""
            SELECT
                session_id,
                subject_id,
                session_date,
                start_time
            FROM sessions
        """)

        attendance = fetch_data("""
            SELECT
                attendance_id,
                session_id,
                student_id,
                status,
                marked_at
            FROM attendance
        """)

    except Exception as error:

        st.error(f"Database error: {error}")
        st.stop()

    # KPI CARDS

    c1, c2, c3, c4 = st.columns(4)

    c1.metric(
        "👨‍🎓 Total Students",
        len(students)
    )

    c2.metric(
        "📚 Total Subjects",
        len(subjects)
    )

    c3.metric(
        "🗓️ Total Sessions",
        len(sessions)
    )

    c4.metric(
        "✅ Attendance Records",
        len(attendance)
    )

    st.divider()

    # CHARTS

    left, right = st.columns(2)

    with left:

        st.subheader("📈 Attendance by Subject")

        try:

            subject_attendance = fetch_data("""
                SELECT
                    subjects.subject_name,
                    COUNT(attendance.attendance_id)
                        AS total_records
                FROM subjects
                LEFT JOIN sessions
                    ON subjects.subject_id = sessions.subject_id
                LEFT JOIN attendance
                    ON sessions.session_id = attendance.session_id
                GROUP BY
                    subjects.subject_id,
                    subjects.subject_name
            """)

            if not subject_attendance.empty:

                fig = px.bar(
                    subject_attendance,
                    x="subject_name",
                    y="total_records",
                    color="subject_name",
                    title="Recorded Attendance",
                    labels={
                        "subject_name": "Subject",
                        "total_records": "Attendance Records"
                    },
                    template="plotly_dark"
                )

                fig.update_layout(
                    showlegend=False,
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)"
                )

                st.plotly_chart(
                    fig,
                    use_container_width=True
                )

            else:

                st.info("No subject data available.")

        except Exception as error:

            st.warning(f"Chart unavailable: {error}")

    with right:

        st.subheader("🏢 Students by Department")

        if not students.empty:

            department_counts = (
                students.groupby("department")
                .size()
                .reset_index(name="total_students")
            )

            fig = px.pie(
                department_counts,
                names="department",
                values="total_students",
                hole=0.45,
                title="Department Distribution",
                template="plotly_dark"
            )

            fig.update_layout(
                paper_bgcolor="rgba(0,0,0,0)"
            )

            st.plotly_chart(
                fig,
                use_container_width=True
            )

        else:

            st.info("No registered students available.")

    st.divider()

    # RECENT ATTENDANCE

    st.subheader("🕒 Recent Attendance")

    try:

        recent = fetch_data("""
            SELECT
                attendance.student_id,
                students.name,
                subjects.subject_name,
                sessions.session_date,
                attendance.status,
                attendance.marked_at
            FROM attendance
            JOIN students
                ON attendance.student_id = students.student_id
            JOIN sessions
                ON attendance.session_id = sessions.session_id
            LEFT JOIN subjects
                ON sessions.subject_id = subjects.subject_id
            ORDER BY attendance.attendance_id DESC
            LIMIT 10
        """)

        if not recent.empty:

            st.dataframe(
                recent,
                use_container_width=True,
                hide_index=True
            )

        else:

            st.info("No attendance has been recorded yet.")

    except Exception as error:

        st.warning(f"Could not load recent attendance: {error}")


# ==========================================
# REGISTER STUDENT
# ==========================================

elif page == "Register Student" and st.session_state["user_role"] == "admin":

    st.title("📸 Student Registration")

    st.write(
        "Enter student details and capture face images."
    )

    st.warning(
        "Capture five clear images using different head poses. "
        "Registration alone does not verify liveness."
    )

    section_progress = fetch_data("""
        SELECT
            COALESCE(section, 'Unassigned') AS section,
            COUNT(*) AS registered
        FROM students
        WHERE department = 'CSE' AND semester = 7
        GROUP BY section
    """)
    progress_counts = {"A": 0, "B": 0}
    for row in section_progress.itertuples(index=False):
        if row.section in progress_counts:
            progress_counts[row.section] = int(row.registered)

    progress_col1, progress_col2, progress_col3 = st.columns(3)
    progress_col1.metric("Section A", f"{progress_counts['A']} / 10")
    progress_col2.metric("Section B", f"{progress_counts['B']} / 10")
    progress_col3.metric("Total CSE Semester 7", f"{progress_counts['A'] + progress_counts['B']} / 20")

    with st.form("student_details_form"):

        student_id = st.text_input(
            "Student ID",
            placeholder="e.g. 12300536"
        )

        name = st.text_input(
            "Student Name",
            placeholder="Enter full name"
        )

        department = st.text_input(
            "Department",
            placeholder="e.g. CSE"
        )

        semester = st.selectbox(
            "Semester",
            options=[1, 2, 3, 4, 5, 6, 7, 8],
            index=6
        )

        section = st.selectbox(
            "Section",
            options=["A", "B"]
        )

        details_submitted = st.form_submit_button(
            "Continue to Face Capture",
            type="primary"
        )

    if details_submitted:

        if not all([
            student_id.strip(),
            name.strip(),
            department.strip()
        ]):

            st.error("Please fill in all student details.")

        else:

            st.session_state["registration_details"] = {
                "student_id": student_id.strip(),
                "name": name.strip(),
                "department": department.strip(),
                "semester": int(semester),
                "section": section
            }

            st.success(
                "Details saved for this registration. "
                "Now capture the face images below."
            )

    details = st.session_state.get(
        "registration_details"
    )

    if details:

        st.divider()

        st.subheader(
            f"Face Capture — {details['name']}"
        )

        st.caption(
            "Capture each pose separately. "
            "Make sure only one face is visible."
        )

        image_1 = st.camera_input(
            "1. Look straight",
            key="capture_straight"
        )

        image_2 = st.camera_input(
            "2. Turn slightly left",
            key="capture_left"
        )

        image_3 = st.camera_input(
            "3. Turn slightly right",
            key="capture_right"
        )

        image_4 = st.camera_input(
            "4. Look slightly up",
            key="capture_up"
        )

        image_5 = st.camera_input(
            "5. Look slightly down",
            key="capture_down"
        )

        if st.button(
            "Register Student",
            type="primary",
            key="register_student_button"
        ):

            images = [
                image_1,
                image_2,
                image_3,
                image_4,
                image_5
            ]

            if not all(images):

                st.error(
                    "Please capture all five face images."
                )

            else:

                conn = get_connection()

                try:

                    cursor = conn.cursor()

                    # Never overwrite an existing student.
                    cursor.execute("""
                        SELECT student_id
                        FROM students
                        WHERE student_id = ?
                    """, (details["student_id"],))

                    if cursor.fetchone():

                        st.error(
                            "This Student ID already exists. "
                            "Use a different ID."
                        )

                    else:

                        embeddings = []

                        progress = st.progress(0)
                        status = st.empty()

                        for index, captured_image in enumerate(
                            images
                        ):

                            status.write(
                                f"Processing image "
                                f"{index + 1} of 5..."
                            )

                            image_bytes = np.frombuffer(
                                captured_image.getvalue(),
                                dtype=np.uint8
                            )

                            frame = cv2.imdecode(
                                image_bytes,
                                cv2.IMREAD_COLOR
                            )

                            if frame is None:

                                raise ValueError(
                                    f"Image {index + 1} "
                                    "could not be read."
                                )

                            detected_faces = DeepFace.extract_faces(
                                img_path=frame,
                                detector_backend="retinaface",
                                enforce_detection=True,
                                align=False
                            )

                            if len(detected_faces) != 1:

                                raise ValueError(
                                    f"Image {index + 1}: "
                                    "exactly one face must be visible."
                                )

                            result = DeepFace.represent(
                                img_path=frame,
                                model_name="Facenet512",
                                detector_backend="retinaface",
                                enforce_detection=True,
                                align=False
                            )

                            if len(result) != 1:

                                raise ValueError(
                                    f"Could not generate an embedding "
                                    f"for image {index + 1}."
                                )

                            embedding = result[0]["embedding"]

                            if len(embedding) != 512:

                                raise ValueError(
                                    "Unexpected embedding size."
                                )

                            embeddings.append(embedding)

                            progress.progress(
                                (index + 1) / 5
                            )

                        # Save only after all five images succeed.
                        cursor.execute("""
                            INSERT INTO students
                            (
                                student_id,
                                name,
                                department,
                                semester,
                                section,
                                face_embedding
                            )
                            VALUES (?, ?, ?, ?, ?, ?)
                        """, (
                            details["student_id"],
                            details["name"],
                            details["department"],
                            details["semester"],
                            details["section"],
                            json.dumps(embeddings)
                        ))

                        conn.commit()

                        status.success(
                            "Face registration completed!"
                        )

                        st.success(
                            f"Student {details['name']} "
                            "registered successfully."
                        )

                        st.balloons()

                        del st.session_state[
                            "registration_details"
                        ]

                except Exception as error:

                    conn.rollback()

                    st.error(
                        f"Registration failed: {error}"
                    )

                finally:

                    conn.close()


# ==========================================
# STUDENTS
# ==========================================

elif page == "Students" and st.session_state["user_role"] == "admin":

    st.title("👨‍🎓 Student Management")

    try:

        students = fetch_data("""
            SELECT
                student_id,
                name,
                department,
                semester,
                section
            FROM students
            ORDER BY semester, section, name
        """)

        st.metric(
            "Total Registered Students",
            len(students)
        )

        if not students.empty:

            search = st.text_input(
                "🔍 Search student",
                placeholder="Search by ID, name or department"
            )

            filtered = students.copy()

            if search:

                mask = filtered.astype(str).apply(
                    lambda column: column.str.contains(
                        search,
                        case=False,
                        na=False
                    )
                ).any(axis=1)

                filtered = filtered[mask]

            st.dataframe(
                filtered,
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "📥 Download Student List",
                data=filtered.to_csv(
                    index=False
                ).encode("utf-8"),
                file_name="students.csv",
                mime="text/csv"
            )

        else:

            st.info(
                "No students found. "
                "Use Register Student to add one."
            )

    except Exception as error:

        st.error(f"Could not load students: {error}")


# ==========================================
# SUBJECTS
# ==========================================

elif page == "Subjects" and st.session_state["user_role"] == "admin":

    st.title("📚 Subject Management")

    try:

        subjects = fetch_data("""
            SELECT
                subject_id,
                subject_name,
                department,
                semester
            FROM subjects
            ORDER BY semester, subject_name
        """)

        st.metric(
            "Total Subjects",
            len(subjects)
        )

        if not subjects.empty:

            st.dataframe(
                subjects,
                use_container_width=True,
                hide_index=True
            )

        else:

            st.info(
                "No subjects available. "
                "Add a subject using add_subject.py."
            )

    except Exception as error:

        st.error(f"Could not load subjects: {error}")


elif page == "Face Recognition Test" and st.session_state["user_role"] == "admin":
    st.title("🧪 Face Recognition Test")
    st.write("Use this page after students have been registered. It tests matching without saving attendance.")

    student_summary = fetch_data("""
        SELECT department, semester, section, COUNT(*) AS total_students,
               SUM(CASE WHEN face_embedding IS NOT NULL AND face_embedding != '' THEN 1 ELSE 0 END) AS with_embeddings
        FROM students
        GROUP BY department, semester, section
        ORDER BY department, semester, section
    """)
    if student_summary.empty:
        st.warning("No students are registered yet. Register students before testing face recognition.")
    else:
        st.subheader("Registered Face Data")
        st.dataframe(student_summary, use_container_width=True, hide_index=True)
        groups = fetch_data("""
            SELECT DISTINCT department, semester, section
            FROM students
            WHERE section IN ('A', 'B')
            ORDER BY department, semester, section
        """)
        if not groups.empty:
            group_labels = {
                f"{r.department} | Semester {int(r.semester)} | Section {r.section}":
                (r.department, int(r.semester), r.section)
                for r in groups.itertuples(index=False)
            }
            chosen_group = st.selectbox("Choose class for test", list(group_labels.keys()))
            test_department, test_semester, test_section = group_labels[chosen_group]
            test_photo = st.camera_input("Capture a registered student's face", key="admin_face_test_camera")
            if st.button("Run Face Recognition Test", type="primary"):
                if test_photo is None:
                    st.warning("Capture a face image first.")
                else:
                    raw = np.frombuffer(test_photo.getvalue(), dtype=np.uint8)
                    test_frame = cv2.imdecode(raw, cv2.IMREAD_COLOR)
                    if test_frame is None:
                        st.error("Could not read the captured image.")
                    else:
                        try:
                            with st.spinner("Comparing face with selected class records..."):
                                match, distance = identify_student_from_frame(
                                    test_frame, test_department, test_semester, test_section
                                )
                            if match:
                                st.success(f"Match found: {match['name']} ({match['student_id']})")
                            else:
                                st.error(f"No match found. Best distance: {distance:.3f}")
                            st.caption(f"Match distance: {distance:.3f} | Threshold: {FACE_MATCH_THRESHOLD:.2f}")
                        except Exception as error:
                            st.error(f"Face recognition test failed: {error}")
        else:
            st.info("No students assigned to Section A or B yet.")


# ==========================================
# ATTENDANCE RECORDS
# ==========================================

elif page == "Attendance Records" and st.session_state["user_role"] == "admin":

    st.title("📋 Attendance Records")

    try:

        records = fetch_data("""
            SELECT
                attendance.session_id AS session_id,
                attendance.student_id AS student_id,
                students.name AS student_name,
                students.semester AS semester,
                students.section AS section,
                subjects.subject_name AS subject,
                sessions.session_date AS date,
                attendance.status AS status,
                attendance.marked_at AS marked_at
            FROM attendance
            JOIN students
                ON attendance.student_id = students.student_id
            JOIN sessions
                ON attendance.session_id = sessions.session_id
            LEFT JOIN subjects
                ON sessions.subject_id = subjects.subject_id
            ORDER BY attendance.attendance_id DESC
        """)

        if records.empty:

            st.info("No attendance records found.")

        else:

            col1, col2, col3 = st.columns(3)

            with col1:

                subject_options = ["All"] + sorted(
                    records["subject"]
                    .dropna()
                    .unique()
                    .tolist()
                )

                selected_subject = st.selectbox(
                    "Filter by Subject",
                    subject_options
                )

            with col2:

                date_options = ["All"] + sorted(
                    records["date"]
                    .dropna()
                    .unique()
                    .tolist(),
                    reverse=True
                )

                selected_date = st.selectbox(
                    "Filter by Date",
                    date_options
                )

            with col3:
                section_options = ["All"] + sorted(
                    records["section"].dropna().astype(str).unique().tolist()
                )
                selected_section_filter = st.selectbox(
                    "Filter by Section",
                    section_options
                )

            filtered = records.copy()

            if selected_subject != "All":

                filtered = filtered[
                    filtered["subject"] == selected_subject
                ]

            if selected_date != "All":

                filtered = filtered[
                    filtered["date"] == selected_date
                ]

            if selected_section_filter != "All":
                filtered = filtered[
                    filtered["section"].astype(str) == selected_section_filter
                ]

            present_count = (
                filtered["status"]
                .astype(str)
                .str.lower()
                .eq("present")
                .sum()
            )

            c1, c2 = st.columns(2)

            c1.metric(
                "Attendance Records",
                len(filtered)
            )

            c2.metric(
                "Present Records",
                int(present_count)
            )

            st.dataframe(
                filtered,
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "📥 Export Attendance CSV",
                data=filtered.to_csv(
                    index=False
                ).encode("utf-8"),
                file_name="attendance_report.csv",
                mime="text/csv"
            )

    except Exception as error:

        st.error(
            f"Could not load attendance records: {error}"
        )