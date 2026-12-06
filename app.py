import os
import sqlite3

from flask import (
    Flask, g, redirect, render_template, request, session, url_for,
)

from database.db import (  # noqa: F401
    create_user, get_db, get_user_by_id, init_db, seed_db, verify_user,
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
        return redirect(url_for("landing"))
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
        return redirect(url_for("landing"))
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
    return redirect(url_for("landing"))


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


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/profile")
def profile():
    return "Profile page — coming in Step 4"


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
