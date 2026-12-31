import calendar
import os
import re
import sqlite3
from datetime import date, datetime
from decimal import Decimal

from flask import (
    Flask,
    abort,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from database.db import (  # noqa: F401
    CATEGORIES,
    create_expense,
    create_user,
    delete_expense_by_id,
    get_category_breakdown,
    get_db,
    get_expense_by_id,
    get_expense_summary,
    get_recent_expenses,
    get_user_by_id,
    init_db,
    seed_db,
    update_expense,
    verify_user,
)

app = Flask(__name__)
# DEVELOPMENT-ONLY fallback so the app starts with no setup. Set the
# SECRET_KEY environment variable to a long random value in any real deployment.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-insecure-key-change-me")
# On Vercel each instance has its own temporary database, so a new account would
# vanish, and its id could belong to someone else on another instance. Only the
# seeded demo user, identical everywhere, may sign in there.
app.config["DEMO_MODE"] = bool(os.environ.get("VERCEL"))
if app.config["DEMO_MODE"] and not os.environ.get("SECRET_KEY"):
    raise RuntimeError("Set SECRET_KEY: the development key is public.")
# Browsers then withhold the session cookie on cross-site POSTs, a first layer
# against CSRF. Token checks on every form POST are still a separate task.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

with app.app_context():
    init_db()
    seed_db()


def _is_valid_email(email):
    """Basic shape check: one '@', text on both sides, a dot inside the domain."""
    if any(char.isspace() for char in email) or email.count("@") != 1:
        return False
    local, _, domain = email.partition("@")
    return (
        bool(local)
        and "." in domain
        and not domain.startswith(".")
        and not domain.endswith(".")
    )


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


# ASCII digits only: Decimal() alone would also accept "1_000" and non-ASCII digits.
_AMOUNT_RE = re.compile(r"(\d+\.?\d*|\.\d+)", re.ASCII)
_MAX_AMOUNT = Decimal("9999999.99")
_CENT = Decimal("0.01")
_MAX_DESCRIPTION = 200
_AMOUNT_ERROR = "Please enter an amount greater than 0, with at most 2 decimal places."


def _parse_amount(raw_amount):
    """Return the amount as a Decimal, or None if it is not a valid amount.

    Valid means: plain ASCII digits with an optional decimal point, greater
    than 0, at most _MAX_AMOUNT, and at most 2 decimal places.
    """
    raw_amount = (raw_amount or "").strip()
    if len(raw_amount) > 20 or not _AMOUNT_RE.fullmatch(raw_amount):
        return None
    # The regex allows only digits and one dot, so Decimal() cannot raise here
    # and nan/inf/exponents never get this far.
    amount = Decimal(raw_amount)
    if not 0 < amount <= _MAX_AMOUNT or amount != amount.quantize(_CENT):
        return None
    return amount


def _parse_expense_form(form):
    """Validate the expense form used by both add and edit.

    Returns (values, error). On success values holds amount (float, 2 places),
    category, date (ISO string) and description (str or None) and error is None;
    on failure values is None and error holds the first problem found.
    """
    amount = _parse_amount(form.get("amount"))
    if amount is None:
        return None, _AMOUNT_ERROR

    category = form.get("category") or ""
    if category not in CATEGORIES:
        return None, "Please choose a category."

    raw_date = (form.get("date") or "").strip()
    try:
        expense_date = datetime.strptime(raw_date, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None, "Please enter the date as YYYY-MM-DD."

    description = (form.get("description") or "").strip()
    if len(description) > _MAX_DESCRIPTION:
        return None, "Description must be 200 characters or fewer."

    values = {
        # float because the expenses.amount column is REAL
        "amount": float(amount.quantize(_CENT)),
        "category": category,
        "date": expense_date,
        "description": description or None,
    }
    return values, None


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
        {
            "label": "This year",
            "start": date(today.year, 1, 1).isoformat(),
            "end": date(today.year, 12, 31).isoformat(),
        },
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
    if app.config["DEMO_MODE"]:
        return render_template(
            "register.html",
            error="Sign-up is off in this demo. Sign in with "
            "demo@spendly.com and password demo123.",
        )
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
        categories=get_category_breakdown(
            current["id"], start_date=start, end_date=end
        ),
        recent=get_recent_expenses(current["id"], start_date=start, end_date=end),
        filter_start=start,
        filter_end=end,
        filter_error=error,
        form_start=form_start,
        form_end=form_end,
        presets=_date_presets(date.today()),
    )


@app.route("/expenses/add", methods=["GET", "POST"])
def add_expense():
    """Show the add-expense form (GET) or save a new expense (POST)."""
    if not g.current_user:
        return redirect(url_for("login"))

    form_values = {
        "amount": "",
        "category": "",
        "description": "",
        "date": date.today().isoformat(),
    }
    error = None
    if request.method == "POST":
        values, error = _parse_expense_form(request.form)
        if not error:
            create_expense(
                g.current_user["id"],
                values["amount"],
                values["category"],
                values["date"],
                values["description"],
            )
            return redirect(url_for("profile"))
        form_values = {key: request.form.get(key, "") for key in form_values}

    return render_template(
        "add_expense.html",
        categories=CATEGORIES,
        error=error,
        form=form_values,
    )


@app.route("/expenses/<int:id>/edit", methods=["GET", "POST"])
def edit_expense(id):
    """Show a user's expense pre-filled (GET) or save the changes (POST)."""
    if not g.current_user:
        return redirect(url_for("login"))
    expense = get_expense_by_id(id, g.current_user["id"])
    if expense is None:
        abort(404)

    error = None
    if request.method == "POST":
        values, error = _parse_expense_form(request.form)
        if not error:
            update_expense(
                id,
                g.current_user["id"],
                values["amount"],
                values["category"],
                values["date"],
                values["description"],
            )
            return redirect(url_for("profile"))
        form_values = {
            key: request.form.get(key, "")
            for key in ("amount", "category", "date", "description")
        }
    else:
        form_values = {
            "amount": f"{expense['amount']:.2f}",
            "category": expense["category"],
            "date": expense["date"],
            "description": expense["description"] or "",
        }

    return render_template(
        "edit_expense.html",
        categories=CATEGORIES,
        error=error,
        form=form_values,
        expense_id=id,
    )


@app.route("/expenses/<int:id>/delete", methods=["GET", "POST"])
def delete_expense(id):
    """Ask for confirmation (GET) or delete a user's expense (POST)."""
    if not g.current_user:
        return redirect(url_for("login"))
    expense = get_expense_by_id(id, g.current_user["id"])
    if expense is None:
        abort(404)

    if request.method == "POST":
        delete_expense_by_id(id, g.current_user["id"])
        return redirect(url_for("profile"))

    return render_template("delete_expense.html", expense=expense)


if __name__ == "__main__":
    app.run(debug=True, port=5001)
