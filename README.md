
# Smart University Attendance System

A Python-based university attendance management system that uses Face Recognition and Liveness Detection to automate student attendance.

## Features

- Face-based student registration and recognition
- Multiple face samples for improved recognition
- Blink-based liveness detection to reduce photo-based proxy attendance
- Student, Teacher, HOD and Admin roles
- Department and subject management
- Attendance session creation and management
- Attendance records with timestamps
- SQLite database integration
- Streamlit-based user interface

## Technologies Used

- Python
- Streamlit
- OpenCV
- DeepFace
- MediaPipe
- TensorFlow
- NumPy
- Pandas
- Plotly
- SQLite

## Project Structure

```text
Smart-University-Attendance/
│
├── app.py
├── session_creation.py
├── database.py
├── upgrade_database.py
├── register_student.py
├── recognize_student.py
├── face_engine.py
├── camera_test.py
├── create_session.py
├── add_subject.py
├── replace_cse_data.py
├── face_landmarker.task
├── requirements.txt
└── README.md
```

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/Amanraj455/Smart-University-Attendance.git
cd Smart-University-Attendance
```

### 2. Create virtual environment

```bash
python -m venv venv
```

### 3. Activate virtual environment

Windows:

```powershell
venv\Scripts\activate
```

### 4. Install dependencies

```bash
pip install -r requirements.txt
```

## Database Setup

Initialize the database:

```bash
python database.py
```

Create role-management tables:

```bash
python upgrade_database.py
```

The migration script creates a backup before modifying an existing database.

## Run the Application

```bash
streamlit run app.py
```

Open the local URL displayed in the terminal, usually:

```text
http://localhost:8501
```

## Important Notes

- A working webcam is required for face registration and recognition.
- Keep `face_landmarker.task` in the project root.
- The application uses a local SQLite database.
- Each user should register their own students and face samples.
- Do not upload personal student photos, database files, passwords or secret credentials to GitHub.
- The project is intended for local academic demonstration and testing.

## Author

**Aman Pathak**

GitHub: https://github.com/Amanraj455
