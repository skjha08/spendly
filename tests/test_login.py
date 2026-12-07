import pytest

import database.db as db_module

DEMO = {"email": "demo@spendly.com", "password": "demo123"}

EMAIL_MSG = "Please enter your email address."
PASSWORD_MSG = "Please enter your password."
INVALID_MSG = "Invalid email or password."


def post_login(client, **overrides):
    return client.post("/login", data={**DEMO, **overrides})


def session_user_id(client):
    with client.session_transaction() as sess:
        return sess.get("user_id")


# --------------------------------------------------------------------------- #
# GET                                                                         #
# --------------------------------------------------------------------------- #

def test_get_renders_form(client):
    response = client.get("/login")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    for field in ("email", "password"):
        assert f'name="{field}"' in html
    assert "auth-error" not in html


def test_form_action_uses_url_for(client):
    response = client.get("/login", environ_overrides={"SCRIPT_NAME": "/spendly"})
    assert 'action="/spendly/login"' in response.get_data(as_text=True)


def test_signed_in_get_redirects_to_profile(client):
    post_login(client)
    response = client.get("/login")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")


def test_signed_in_post_redirects_to_profile(client):
    post_login(client)
    response = post_login(client, email="nobody@example.com")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")


def test_signed_in_get_register_redirects_to_profile(client):
    post_login(client)
    response = client.get("/register")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")


def test_signed_in_post_register_creates_no_user(client, user_count):
    post_login(client)
    before = user_count()
    response = client.post(
        "/register",
        data={"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")
    assert user_count() == before


# --------------------------------------------------------------------------- #
# Successful login                                                            #
# --------------------------------------------------------------------------- #

def test_valid_login_redirects_and_sets_session(client, fetch_user):
    response = post_login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")
    assert session_user_id(client) == fetch_user(DEMO["email"])["id"]


def test_navbar_shows_name_and_sign_out_after_login(client):
    post_login(client)
    html = client.get("/").get_data(as_text=True)
    assert "Demo User" in html
    assert "Sign out" in html
    assert "Get started" not in html


def test_navbar_shows_sign_in_when_signed_out(client):
    html = client.get("/").get_data(as_text=True)
    assert "Sign in" in html
    assert "Get started" in html
    assert "Sign out" not in html


@pytest.mark.parametrize(
    "email", ["  Demo@Spendly.com ", "DEMO@SPENDLY.COM", "\tdemo@spendly.com\n"]
)
def test_email_is_case_and_whitespace_insensitive(client, email):
    response = post_login(client, email=email)
    assert response.status_code == 302
    assert session_user_id(client) is not None


def test_registered_user_can_log_in(client):
    client.post(
        "/register",
        data={"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"},
    )
    response = post_login(client, email="asha@example.com", password="secret123")
    assert response.status_code == 302
    assert session_user_id(client) is not None


# --------------------------------------------------------------------------- #
# Failed login                                                                #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "overrides",
    [{"password": "wrong-password"}, {"email": "nobody@example.com"}],
)
def test_bad_credentials_show_generic_error(client, overrides):
    response = post_login(client, **overrides)
    assert response.status_code == 200
    assert INVALID_MSG in response.get_data(as_text=True)
    assert session_user_id(client) is None


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"email": ""}, EMAIL_MSG),
        ({"email": "   "}, EMAIL_MSG),
        ({"password": ""}, PASSWORD_MSG),
        ({"email": "", "password": ""}, EMAIL_MSG),
    ],
)
def test_empty_fields_show_matching_error(client, overrides, message):
    response = post_login(client, **overrides)
    assert response.status_code == 200
    assert message in response.get_data(as_text=True)
    assert session_user_id(client) is None


def test_email_kept_and_password_not_echoed(client):
    response = post_login(client, email="typed@example.com", password="hunter2-secret")
    html = response.get_data(as_text=True)
    assert 'value="typed@example.com"' in html
    assert "hunter2-secret" not in html


def test_repopulated_email_is_escaped(client):
    response = post_login(client, email='"><script>x</script>')
    html = response.get_data(as_text=True)
    assert "<script>x</script>" not in html


# --------------------------------------------------------------------------- #
# Logout                                                                      #
# --------------------------------------------------------------------------- #

def test_logout_clears_session_and_redirects(client):
    post_login(client)
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")
    assert session_user_id(client) is None
    html = client.get("/").get_data(as_text=True)
    assert "Sign in" in html
    assert "Get started" in html


def test_logout_when_signed_out_redirects(client):
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")


# --------------------------------------------------------------------------- #
# Session                                                                     #
# --------------------------------------------------------------------------- #

def test_session_contains_only_user_id(client):
    response = post_login(client)
    with client.session_transaction() as sess:
        assert set(sess.keys()) == {"user_id"}
    cookie = response.headers.get("Set-Cookie", "")
    assert "demo@spendly.com" not in cookie
    assert "scrypt" not in cookie and "pbkdf2" not in cookie


def test_stale_session_id_is_cleared(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 99999
    html = client.get("/").get_data(as_text=True)
    assert "Sign in" in html
    assert session_user_id(client) is None


def test_app_has_secret_key_without_env_var():
    import app as app_module

    assert app_module.app.secret_key


# --------------------------------------------------------------------------- #
# Database helpers                                                            #
# --------------------------------------------------------------------------- #

def test_get_user_by_id(app, fetch_user):
    demo = fetch_user(DEMO["email"])
    assert db_module.get_user_by_id(demo["id"])["email"] == DEMO["email"]
    assert db_module.get_user_by_id(99999) is None


def test_verify_user(app):
    assert db_module.verify_user(DEMO["email"], DEMO["password"]) is not None
    assert db_module.verify_user("  DEMO@spendly.com ", DEMO["password"]) is not None
    assert db_module.verify_user(DEMO["email"], "wrong") is None
    assert db_module.verify_user("nobody@example.com", "whatever") is None


# --------------------------------------------------------------------------- #
# Isolation                                                                   #
# --------------------------------------------------------------------------- #

def test_real_database_is_untouched(client, real_db_state):
    post_login(client)
    client.get("/logout")
    _, unchanged = real_db_state
    assert unchanged()
