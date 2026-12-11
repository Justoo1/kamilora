# Kamilora Backend

A FastAPI-based backend API for managing ATTS Operations. This project includes modular routing, database setup with SQLAlchemy and Alembic, and file uploads for user profile pictures.

## 🚀 Quick Start

### 1) Clone & enter repo

```bash
git clone <repo-url>
```

### 2) Create & activate a virtual environment

```bash
python -m venv .venv
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# Windows CMD
.\.venv\Scripts\activate.bat

# unix
source ./.venv/bin/activate
```

### 3) Install dependencies

```bash
pip install -r requirements.txt
```

### 4) Configure environment variables

Create a `.env` file in the project root (it is loaded automatically via `python-dotenv`). Example:

```env
ENV=development
APP_NAME=Kamilora Backend
DATABASE_URL=sqlite:///./test.db
ASYNC_DATABASE_URL=sqlite+aiosqlite:///./test.db
SECRET_KEY=super-secret-key
ALLOWED_HOSTS=*
```

> ⚠️ For production, use a real database URL (e.g., PostgreSQL) and a strong `SECRET_KEY`.

### 5) Run database migrations (Alembic)

> Reference the "notes.txt" file for alembic installation instructions

```bash
alembic upgrade head
```

### 6) Start the app

```bash
fastapi dev main.py
```

Or using Uvicorn directly:

```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Then open: http://127.0.0.1:8000/docs

---

## 🧱 Project Structure

- `main.py` — application entrypoint
- `core/` — shared application configuration, database, middleware, module loader
- `api/v1/` — API modules (users, auth, user_profiles, ...)
- `uploads/` — file uploads (profile pictures)
- `alembic/` — DB migration scripts

### Key modules

- `core/app.py` — builds FastAPI app, mounts uploads, registers modules
- `core/config.py` — loads `.env` vars and sets defaults
- `core/db.py` — SQLAlchemy session factories (sync + async)
- `core/module_loader.py` — auto-registers routers from `api/v1/*/controllers.py`

---

## 🧩 Adding a New API Module

1. Create a new folder under `api/v1/` (e.g., `api/v1/items`).
2. Add a `controllers.py` with a FastAPI `APIRouter` named `router`.
3. Add models/services/schemas as needed.

The module loader automatically mounts the router at `/api/v1/<module_name>`.

---

## 📦 Notes

- Uploads served at `http://<host>/uploads/` (maps to `uploads/` folder).
- The database is configured via `DATABASE_URL` and `ASYNC_DATABASE_URL`.
- The app currently uses SQLite by default; switch to PostgreSQL (or another DB) via env vars.

---

## 🧪 Testing & Development

This repo does not include a test suite yet. Add tests under a `tests/` folder and run with your preferred test runner (e.g., pytest).

---

## 🚧 TODO / Improvements

- Add authentication/authorization docs.
- Add automated tests and CI.
