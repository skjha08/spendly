import calendar
import os
import sqlite3
from datetime import date, datetime

from flask import (
    Flask, g, redirect, render_template, request, session, url_for,
)

from database.db import (  # noqa: F401
    create_user, get_category_breakdown, get_db, get_expense_summary,
    get_recent_expenses, get_user_by_id, init_db, seed_db, verify_user,
)

app = Flask(__name__)
# DEVELOPMENT-ONLY fallback so the app starts with no setup. Set the
# SECRET_KEY environment variable to a long random value in any real deployment.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-insecure-key-change-me")

with app.app_context():
    init_db()
    seed_db()


def _is_valid_email(email):
    """Basic shape check: one '@', text on both sides, a dot inside the domain."""
    if any(char.isspace() for char in email) or email.count("@") != 1:
        return False
    local, _, domain = email.partition("@")
    return bool(local) and "." in domain and not domain.startswith(".") \
        and not domain.endswith(".")


def _initials(name):
    """First letter of the first and last word, uppercased ("Demo User" -> "DU")."""
    words = name.split()
    if not words:
        return ""
    if len(words) == 1:
        return words[0][0].upper()
    return (words[0][0] + words[-1][0]).upper()


def _member_since(created_at):
    """Turn a stored 'YYYY-MM-DD HH:MM:SS' timestamp into 'December 2026'."""
    try:
        return datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").strftime("%B %Y")
    except (TypeError, ValueError):
        return None


def _parse_date_range(args):
    """Read the optional start/end filter from query args.

    Returns (start, end, error). Dates are normalised ISO strings or None;
    on bad input both are None and error holds a message for the user.
    """
    parsed = {}
    for key in ("start", "end"):
        value = (args.get(key) or "").strip()
        if not value:
            parsed[key] = None
            continue
        try:
            parsed[key] = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return None, None, "Please enter dates as YYYY-MM-DD."
    start, end = parsed["start"], parsed["end"]
    if start and end and start > end:
        return None, None, "Start date must be on or before the end date."
    return (
        start.isoformat() if start else None,
        end.isoformat() if end else None,
        None,
    )


def _month_bounds(year, month):
    """Return the first and last day of a month as ISO strings."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1).isoformat(), date(year, month, last_day).isoformat()


def _date_presets(today):
    """Return the quick-filter presets as dicts of label, start and end."""
    if today.month == 1:
        last_year, last_month = today.year - 1, 12
    else:
        last_year, last_month = today.year, today.month - 1
    this_start, this_end = _month_bounds(today.year, today.month)
    last_start, last_end = _month_bounds(last_year, last_month)
    return [
        {"label": "This month", "start": this_start, "end": this_end},
        {"label": "Last month", "start": last_start, "end": last_end},
        {"label": "This year", "start": date(today.year, 1, 1).isoformat(),
         "end": date(today.year, 12, 31).isoformat()},
        {"label": "All time", "start": None, "end": None},
    ]


@app.template_filter("date_label")
def date_label(value):
    """Turn an ISO date ('2026-12-27') into '27 Dec 2026'; leave bad input as is."""
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return value
    return f"{parsed.day} {parsed.strftime('%b %Y')}"


@app.before_request
def load_current_user():
    """Resolve the signed-in user for this request; drop a stale session."""
    user_id = session.get("user_id")
    g.current_user = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and g.current_user is None:
        session.clear()


@app.context_processor
def inject_current_user():
    return {"current_user": g.get("current_user")}


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.current_user:
        return redirect(url_for("profile"))
    if request.method == "GET":
        return render_template("register.html")

    raw_name = request.form.get("name", "")
    raw_email = request.form.get("email", "")
    password = request.form.get("password", "")
    name = raw_name.strip()
    email = raw_email.strip().lower()

    error = None
    if not name:
        error = "Please enter your name."
    elif not _is_valid_email(email):
        error = "Please enter a valid email address."
    elif len(password) < 8:
        error = "Password must be at least 8 characters."
    else:
        try:
            create_user(name, email, password)
        except sqlite3.IntegrityError:
            error = "An account with that email already exists."

    if error:
        return render_template(
            "register.html", error=error, name=raw_name, email=raw_email
        )
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user:
        return redirect(url_for("profile"))
    if request.method == "GET":
        return render_template("login.html")

    raw_email = request.form.get("email", "")
    password = request.form.get("password", "")
    email = raw_email.strip().lower()

    user = None
    if not email:
        error = "Please enter your email address."
    elif not password:
        error = "Please enter your password."
    else:
        user = verify_user(email, password)
        error = None if user else "Invalid email or password."

    if error:
        return render_template("login.html", error=error, email=raw_email)

    session.clear()
    session["user_id"] = user["id"]
    return redirect(url_for("profile"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/profile")
def profile():
    if not g.current_user:
        return redirect(url_for("login"))
    current = g.current_user
    user = {
        "name": current["name"],
        "email": current["email"],
        "initials": _initials(current["name"]),
        "member_since": _member_since(current["created_at"]),
    }
    start, end, error = _parse_date_range(request.args)
    if error:
        form_start = request.args.get("start", "")
        form_end = request.args.get("end", "")
    else:
        form_start, form_end = start or "", end or ""
    return render_template(
        "profile.html",
        user=user,
        summary=get_expense_summary(current["id"], start_date=start, end_date=end),
        categories=get_category_breakdown(current["id"], start_date=start, end_date=end),
        recent=get_recent_expenses(current["id"], start_date=start, end_date=end),
        filter_start=start,
        filter_end=end,
        filter_error=error,
        form_start=form_start,
        form_end=form_end,
        presets=_date_presets(date.today()),
    )


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/expenses/add")
def add_expense():
    return "Add expense — coming in Step 7"


@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    app.run(debug=True, port=5001)
