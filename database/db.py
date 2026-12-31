import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

# Vercel's filesystem is read-only apart from the temp directory, and that is
# wiped whenever an instance is recycled: data there is for the demo only.
_DB_DIR = (
    Path(tempfile.gettempdir())
    if os.environ.get("VERCEL")
    else Path(__file__).resolve().parent.parent
)
DB_PATH = _DB_DIR / "expense_tracker.db"

# Checked against when an email is unknown, so a failed login costs one hash
# verification whether or not the account exists.
_DUMMY_HASH = generate_password_hash("not-a-real-password")

# Largest id SQLite can store.
_MAX_ROW_ID = 2**63 - 1

# (day of month, amount, category, description); days <= 28 are valid in any month
SAMPLE_EXPENSES = (
    (1, 12.50, "Food", "Lunch"),
    (4, 40.00, "Transport", "Transit pass top-up"),
    (8, 85.20, "Bills", "Electricity bill"),
    (11, 25.00, "Health", "Pharmacy"),
    (15, 15.99, "Entertainment", "Movie ticket"),
    (19, 60.75, "Shopping", "T-shirt and socks"),
    (23, 10.00, "Other", "Miscellaneous"),
    (27, 32.40, "Food", "Groceries"),
)

# The categories an expense may use; the add-expense form validates against this.
CATEGORIES = (
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
)


def get_db():
    """Return a new connection. The caller must close it."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create the tables if they do not exist."""
    with closing(get_db()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT NOT NULL,
                email         TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at    TEXT DEFAULT (datetime('now'))
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL REFERENCES users (id),
                amount      REAL NOT NULL,
                category    TEXT NOT NULL,
                date        TEXT NOT NULL,
                description TEXT,
                created_at  TEXT DEFAULT (datetime('now'))
            )
            """)


def seed_db():
    """Insert the demo user and sample expenses into an empty database."""
    with closing(get_db()) as conn, conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return

        user_id = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("Demo User", "demo@spendly.com", generate_password_hash("demo123")),
        ).lastrowid

        today = date.today()
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (user_id, amount, category, today.replace(day=day).isoformat(), text)
                for day, amount, category, text in SAMPLE_EXPENSES
            ],
        )


def create_user(name, email, password):
    """Insert a new user with a hashed password and return the new id.

    Raises sqlite3.IntegrityError if the email is already registered.
    """
    with closing(get_db()) as conn, conn:
        return conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email.strip().lower(), generate_password_hash(password)),
        ).lastrowid


def create_expense(user_id, amount, category, expense_date, description):
    """Insert one expense for a user and return the new id.

    Does no validation; the caller passes an ISO date string and a description
    that is either text or None.
    """
    with closing(get_db()) as conn, conn:
        return conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, expense_date, description),
        ).lastrowid


def get_expense_by_id(expense_id, user_id):
    """Return the expense row if it exists and belongs to user_id, otherwise None."""
    # sqlite3 raises OverflowError past its 64-bit range; no row can have such an id.
    if expense_id > _MAX_ROW_ID:
        return None
    with closing(get_db()) as conn:
        return conn.execute(
            "SELECT id, amount, category, date, description FROM expenses"
            " WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).fetchone()


def update_expense(expense_id, user_id, amount, category, expense_date, description):
    """Update one of a user's expenses and return the number of rows changed.

    Does no validation; the arguments are as for create_expense.
    """
    with closing(get_db()) as conn, conn:
        return conn.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, description = ?"
            " WHERE id = ? AND user_id = ?",
            (amount, category, expense_date, description, expense_id, user_id),
        ).rowcount


def delete_expense_by_id(expense_id, user_id):
    """Delete one of a user's expenses and return the number of rows removed."""
    if expense_id > _MAX_ROW_ID:
        return 0
    with closing(get_db()) as conn, conn:
        return conn.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).rowcount


def get_user_by_email(email):
    """Return the user row matching the email, or None."""
    with closing(get_db()) as conn:
        return conn.execute(
            "SELECT * FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()


def get_user_by_id(user_id):
    """Return the user row with this id, or None."""
    with closing(get_db()) as conn:
        return conn.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()


def verify_user(email, password):
    """Return the user row if the email and password match, otherwise None."""
    user = get_user_by_email(email)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if check_password_hash(user["password_hash"], password):
        return user
    return None


def _date_clause(start_date=None, end_date=None):
    """Return (sql_fragment, params) limiting expenses to an inclusive date range.

    The fragment is built only from fixed strings; the ISO dates go into
    params, so user input never becomes part of the SQL text. Either side
    may be None, meaning no limit on that side.
    """
    sql, params = "", []
    if start_date:
        sql += " AND date >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND date <= ?"
        params.append(end_date)
    return sql, params


def get_expense_summary(user_id, start_date=None, end_date=None):
    """Return totals for one user: total_spent, expense_count, top_category.

    Only expenses within the optional inclusive date range are counted.
    top_category is None when there are no such expenses; ties on the summed
    amount are broken alphabetically.
    """
    clause, params = _date_clause(start_date, end_date)
    with closing(get_db()) as conn:
        totals = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total_spent,"
            " COUNT(*) AS expense_count"
            " FROM expenses WHERE user_id = ?" + clause,
            (user_id, *params),
        ).fetchone()
        top = conn.execute(
            "SELECT category FROM expenses WHERE user_id = ?"
            + clause
            + " GROUP BY category"
            " ORDER BY ROUND(SUM(amount), 2) DESC, category ASC LIMIT 1",
            (user_id, *params),
        ).fetchone()
    return {
        "total_spent": float(totals["total_spent"]),
        "expense_count": totals["expense_count"],
        "top_category": top["category"] if top else None,
    }


def _whole_percentages(amounts):
    """Return whole-number shares of the total, in input order, summing to 100.

    Largest-remainder method on whole paise, so float error cannot change the
    result; equal remainders favour the earlier entry. [] gives []; a total of
    0 or less gives all zeros.
    """
    paise = [round(amount * 100) for amount in amounts]
    total = sum(paise)
    if total <= 0:
        return [0] * len(paise)
    shares = [divmod(p * 100, total) for p in paise]
    result = [whole for whole, _ in shares]
    leftover = 100 - sum(result)
    by_remainder = sorted(range(len(shares)), key=lambda i: (-shares[i][1], i))
    for i in by_remainder[:leftover]:
        result[i] += 1
    return result


def get_category_breakdown(user_id, start_date=None, end_date=None):
    """Return one dict per category (category, total, count, pct), biggest total first.

    Only expenses within the optional inclusive date range are counted.
    Ties on total are broken alphabetically. pct is the whole-number share of
    the spending in range; across all categories the shares add up to 100.
    """
    clause, params = _date_clause(start_date, end_date)
    with closing(get_db()) as conn:
        rows = conn.execute(
            "SELECT category, SUM(amount) AS total, COUNT(*) AS count"
            " FROM expenses WHERE user_id = ?" + clause + " GROUP BY category"
            " ORDER BY ROUND(SUM(amount), 2) DESC, category ASC",
            (user_id, *params),
        ).fetchall()
    pcts = _whole_percentages([row["total"] for row in rows])
    return [
        {
            "category": row["category"],
            "total": row["total"],
            "count": row["count"],
            "pct": pct,
        }
        for row, pct in zip(rows, pcts)
    ]


def get_recent_expenses(user_id, limit=10, start_date=None, end_date=None):
    """Return up to `limit` rows (id, date, category, description, amount), newest first.

    Only expenses within the optional inclusive date range are returned.
    """
    clause, params = _date_clause(start_date, end_date)
    with closing(get_db()) as conn:
        return conn.execute(
            "SELECT id, date, category, description, amount FROM expenses"
            " WHERE user_id = ?" + clause + " ORDER BY date DESC, id DESC LIMIT ?",
            (user_id, *params, limit),
        ).fetchall()
