
import os
import streamlit as st
import psycopg


REQUIRED_TABLES = {
    "students",
    "subjects",
    "sessions",
    "attendance",
    "teachers",
    "teacher_subjects",
    "student_accounts",
    "hods",
    "audit_logs",
    "departments",
}


def get_database_url():
    """Read the Supabase connection URL securely."""
    url = os.getenv("SUPABASE_DB_URL")

    if not url:
        try:
            url = st.secrets["SUPABASE_DB_URL"]
        except (KeyError, FileNotFoundError):
            url = None

    if not url:
        raise RuntimeError(
            "SUPABASE_DB_URL is missing. "
            "Configure it in Streamlit Cloud Secrets."
        )

    return url


def get_connection():
    """Create a PostgreSQL connection to Supabase."""
    return psycopg.connect(
        get_database_url(),
        connect_timeout=20
    )


def create_tables():
    """
    Verify the existing migrated Supabase tables.
    Does not drop, recreate, or delete any records.
    """
    conn = get_connection()

    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
            """)

            existing_tables = {
                row[0] for row in cursor.fetchall()
            }

        missing_tables = REQUIRED_TABLES - existing_tables

        if missing_tables:
            raise RuntimeError(
                "Missing Supabase tables: "
                + ", ".join(sorted(missing_tables))
            )

        conn.commit()
        print("Supabase connection and table verification successful.")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    create_tables()
