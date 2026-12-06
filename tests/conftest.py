import atexit
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import pytest

# Make `import app` / `import database` work when pytest is run from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database.db as db_module  # noqa: E402

# app.py runs init_db()/seed_db() at import time. Point the DB at a throwaway
# file *before* importing it so the real expense_tracker.db is never touched.
REAL_DB_PATH = db_module.DB_PATH


def _snapshot(path):
    if not path.exists():
        return None
    stat = path.stat()
    return (stat.st_size, stat.st_mtime_ns)


REAL_DB_SNAPSHOT = _snapshot(REAL_DB_PATH)

_import_dir = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, _import_dir, ignore_errors=True)
db_module.DB_PATH = _import_dir / "import.db"

import app as app_module  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Flask app wired to a fresh, seeded temporary database."""
    monkeypatch.setattr(db_module, "DB_PATH", tmp_path / "test.db")
    db_module.init_db()
    db_module.seed_db()
    app_module.app.config["TESTING"] = True
    return app_module.app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def real_db_state():
    """Return (real DB path, True if it is unchanged since conftest loaded)."""
    return REAL_DB_PATH, lambda: _snapshot(REAL_DB_PATH) == REAL_DB_SNAPSHOT


@pytest.fixture
def user_count(app):
    def _count():
        with closing(sqlite3.connect(db_module.DB_PATH)) as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    return _count


@pytest.fixture
def fetch_user(app):
    def _fetch(email):
        with closing(sqlite3.connect(db_module.DB_PATH)) as conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(
                "SELECT * FROM users WHERE email = ?", (email,)
            ).fetchone()

    return _fetch
