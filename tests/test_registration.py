import re
import sqlite3

import pytest
from werkzeug.security import check_password_hash

import database.db as db_module

VALID = {"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"}

DUPLICATE_MSG = "An account with that email already exists."
NAME_MSG = "Please enter your name."
EMAIL_MSG = "Please enter a valid email address."
PASSWORD_MSG = "Password must be at least 8 characters."


def post(client, **overrides):
    return client.post("/register", data={**VALID, **overrides})


# --------------------------------------------------------------------------- #
# GET                                                                         #
# --------------------------------------------------------------------------- #

def test_get_renders_form(client):
    response = client.get("/register")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    for field in ("name", "email", "password"):
        assert f'name="{field}"' in html
    assert "auth-error" not in html


def test_form_action_uses_url_for(client):
    response = client.get(
        "/register", environ_overrides={"SCRIPT_NAME": "/spendly"}
    )
    assert 'action="/spendly/register"' in response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# Successful registration                                                     #
# --------------------------------------------------------------------------- #

def test_valid_post_redirects_to_login(client):
    response = post(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert client.get("/login").status_code == 200


def test_valid_post_creates_user_with_hashed_password(client, user_count, fetch_user):
    before = user_count()
    post(client, name="  Asha Rao ", email="  Asha@Example.COM ")
    assert user_count() == before + 1

    row = fetch_user("asha@example.com")
    assert row is not None
    assert row["name"] == "Asha Rao"
    assert row["password_hash"] != VALID["password"]
    assert check_password_hash(row["password_hash"], VALID["password"])


def test_password_not_exposed(client):
    response = post(client)
    assert VALID["password"] not in response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# Duplicate email                                                             #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "email", ["demo@spendly.com", "DEMO@Spendly.com", "  demo@spendly.com "]
)
def test_duplicate_email_rejected(client, user_count, email):
    before = user_count()
    response = post(client, email=email)
    assert response.status_code == 200
    assert DUPLICATE_MSG in response.get_data(as_text=True)
    assert user_count() == before


def test_registering_same_email_twice(client, user_count):
    assert post(client).status_code == 302
    before = user_count()
    response = post(client)
    assert DUPLICATE_MSG in response.get_data(as_text=True)
    assert user_count() == before


def test_valid_registration_works_after_duplicate_failure(client, user_count):
    post(client, email="demo@spendly.com")
    before = user_count()
    assert post(client).status_code == 302
    assert user_count() == before + 1


# --------------------------------------------------------------------------- #
# Validation                                                                  #
# --------------------------------------------------------------------------- #

def test_short_password_rejected(client, user_count):
    before = user_count()
    response = post(client, password="1234567")
    assert PASSWORD_MSG in response.get_data(as_text=True)
    assert user_count() == before


def test_eight_character_password_accepted(client):
    assert post(client, password="12345678").status_code == 302


def test_whitespace_only_password_of_eight_is_accepted(client):
    # Spec says "at least 8 characters" and does not strip passwords.
    assert post(client, password=" " * 8).status_code == 302


@pytest.mark.parametrize("name", ["", "   "])
def test_blank_name_rejected(client, user_count, name):
    before = user_count()
    response = post(client, name=name)
    assert response.status_code == 200
    assert NAME_MSG in response.get_data(as_text=True)
    assert user_count() == before


@pytest.mark.parametrize(
    "email", ["a", "a@b", "@x.com", "a@", "a@.com", "a@x.", "a b@x.com", "a@@x.com", ""]
)
def test_invalid_email_rejected(client, user_count, email):
    before = user_count()
    response = post(client, email=email)
    assert response.status_code == 200
    assert EMAIL_MSG in response.get_data(as_text=True)
    assert user_count() == before


def test_validation_order(client):
    html = post(client, name="", email="bad", password="x").get_data(as_text=True)
    assert NAME_MSG in html and EMAIL_MSG not in html

    html = post(client, email="bad", password="x").get_data(as_text=True)
    assert EMAIL_MSG in html and PASSWORD_MSG not in html

    html = post(client, password="x").get_data(as_text=True)
    assert PASSWORD_MSG in html


def test_empty_post_body_shows_name_error(client):
    response = client.post("/register", data={})
    assert response.status_code == 200
    assert NAME_MSG in response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# Re-populating the form after a failed submit                                #
# --------------------------------------------------------------------------- #

def test_failed_submit_keeps_name_and_email_but_not_password(client):
    response = post(client, name='<b>"Asha"', email="asha@example.com", password="xq7pw!z")
    html = response.get_data(as_text=True)

    assert 'value="asha@example.com"' in html
    assert "<b>" not in html          # name was HTML-escaped
    assert "&lt;b&gt;" in html
    assert "xq7pw!z" not in html

    password_tag = re.search(r'<input[^>]*name="password"[^>]*>', html).group(0)
    assert "value=" not in password_tag


# --------------------------------------------------------------------------- #
# Database helpers                                                            #
# --------------------------------------------------------------------------- #

def test_create_user_returns_id(app):
    assert isinstance(db_module.create_user("A", "a@example.com", "password1"), int)


def test_create_user_duplicate_email_raises(app):
    db_module.create_user("A", "a@example.com", "password1")
    with pytest.raises(sqlite3.IntegrityError):
        db_module.create_user("B", "A@Example.com", "password2")


def test_get_user_by_email(app):
    assert db_module.get_user_by_email("DEMO@spendly.com")["name"] == "Demo User"
    assert db_module.get_user_by_email("nobody@example.com") is None


# --------------------------------------------------------------------------- #
# Isolation                                                                   #
# --------------------------------------------------------------------------- #

def test_real_database_is_untouched(client, real_db_state):
    real_path, is_unchanged = real_db_state
    post(client)
    assert db_module.DB_PATH != real_path
    assert is_unchanged()
