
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


def initialize_role_tables():
    """Create role tables and safely add the session section column."""
    conn = get_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS teachers (
                teacher_id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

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

        conn.execute("""
            CREATE TABLE IF NOT EXISTS student_accounts (
                student_id TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                is_active INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (student_id) REFERENCES students(student_id)
            )
        """)

        session_columns = {
            row[1] for row in conn.execute(
                "PRAGMA table_info(sessions)"
            ).fetchall()
        }

        if session_columns and "section" not in session_columns:
            try:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN section TEXT"
                )
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error).lower():
                    raise

        conn.commit()

    finally:
        conn.close()


# Initialize database in the correct order.
create_tables()
initialize_role_tables()
