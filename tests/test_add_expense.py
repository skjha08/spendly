import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

import app as app_module
import database.db as db_module

ROOT = Path(__file__).resolve().parent.parent
TODAY = date.today().isoformat()

AMOUNT_ERROR = "Please enter an amount greater than 0, with at most 2 decimal places."
CATEGORY_ERROR = "Please choose a category."
DATE_ERROR = "Please enter the date as YYYY-MM-DD."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
OTHER = {"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"}
THIRD = {"name": "Ben Lee", "email": "ben@example.com", "password": "secret123"}


# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #


def post_login(client, email=DEMO["email"], password=DEMO["password"]):
    return client.post("/login", data={"email": email, "password": password})


def sign_in_new_user(client, **user):
    user = {**OTHER, **user}
    user_id = db_module.create_user(user["name"], user["email"], user["password"])
    post_login(client, user["email"], user["password"])
    return user_id


def demo_id(fetch_user):
    return fetch_user(DEMO["email"])["id"]


def valid_form(**overrides):
    form = {
        "amount": "12.50",
        "category": "Food",
        "date": TODAY,
        "description": "Lunch",
    }
    form.update(overrides)
    return form


def post_add(client, **overrides):
    return client.post("/expenses/add", data=valid_form(**overrides))


def fetch_expenses(user_id):
    with closing(db_module.get_db()) as conn:
        return conn.execute(
            "SELECT * FROM expenses WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchall()


def expense_count(user_id):
    return len(fetch_expenses(user_id))


def profile_html(client):
    response = client.get("/profile")
    assert response.status_code == 200
    return response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# create_expense / CATEGORIES                                                 #
# --------------------------------------------------------------------------- #


def test_categories_match_the_seed_data():
    assert db_module.CATEGORIES == (
        "Food",
        "Transport",
        "Bills",
        "Health",
        "Entertainment",
        "Shopping",
        "Other",
    )
    assert {row[2] for row in db_module.SAMPLE_EXPENSES} <= set(db_module.CATEGORIES)


def test_create_expense_inserts_the_row(app):
    user_id = db_module.create_user("Asha Rao", "asha@example.com", "secret123")
    new_id = db_module.create_expense(user_id, 12.5, "Food", "2026-12-01", "Lunch")
    rows = fetch_expenses(user_id)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == new_id
    assert row["user_id"] == user_id
    assert row["amount"] == 12.5
    assert row["category"] == "Food"
    assert row["date"] == "2026-12-01"
    assert row["description"] == "Lunch"
    assert row["created_at"]


def test_create_expense_stores_none_description_as_null(app):
    user_id = db_module.create_user("Asha Rao", "asha@example.com", "secret123")
    db_module.create_expense(user_id, 5.0, "Other", "2026-12-01", None)
    assert fetch_expenses(user_id)[0]["description"] is None


def test_create_expense_belongs_to_one_user_only(app, fetch_user):
    user_id = db_module.create_user("Asha Rao", "asha@example.com", "secret123")
    before = expense_count(demo_id(fetch_user))
    db_module.create_expense(user_id, 5.0, "Other", "2026-12-01", None)
    assert expense_count(demo_id(fetch_user)) == before
    other_id = db_module.create_user("Ben Lee", "ben@example.com", "secret123")
    assert expense_count(other_id) == 0


# --------------------------------------------------------------------------- #
# Access                                                                      #
# --------------------------------------------------------------------------- #


def test_signed_out_get_redirects_to_login(client):
    response = client.get("/expenses/add")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_signed_out_post_redirects_and_inserts_nothing(client, fetch_user):
    before = expense_count(demo_id(fetch_user))
    response = post_add(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    with closing(db_module.get_db()) as conn:
        total = conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    assert total == before


# --------------------------------------------------------------------------- #
# GET                                                                         #
# --------------------------------------------------------------------------- #


def test_get_renders_the_form(client):
    post_login(client)
    response = client.get("/expenses/add")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    for category in db_module.CATEGORIES:
        assert f'<option value="{category}"' in html
    assert len(re.findall(r"<option", html)) == 8
    assert f'value="{TODAY}"' in html
    assert 'method="post"' in html
    assert 'action="/expenses/add"' in html
    assert 'name="amount"' in html
    assert 'name="description"' in html
    assert 'href="/profile"' in html
    assert "expense_form.css" in html


# --------------------------------------------------------------------------- #
# Valid POST                                                                  #
# --------------------------------------------------------------------------- #


def test_valid_post_inserts_and_redirects_to_profile(client, fetch_user):
    post_login(client)
    user_id = demo_id(fetch_user)
    before = expense_count(user_id)
    response = post_add(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")
    rows = fetch_expenses(user_id)
    assert len(rows) == before + 1
    row = rows[-1]
    assert row["amount"] == 12.5
    assert row["category"] == "Food"
    assert row["date"] == TODAY
    assert row["description"] == "Lunch"
    assert row["user_id"] == user_id


def test_new_expense_appears_on_profile(client):
    post_login(client)
    post_add(client, description="Coffee beans", amount="45.50")
    assert "Coffee beans" in profile_html(client)


def test_new_expense_updates_dashboard_totals(client, fetch_user):
    post_login(client)
    user_id = demo_id(fetch_user)
    before = db_module.get_expense_summary(user_id)
    post_add(client, amount="45.50")
    after = db_module.get_expense_summary(user_id)
    assert after["expense_count"] == before["expense_count"] + 1
    assert after["total_spent"] == pytest.approx(before["total_spent"] + 45.50)


def test_first_expense_of_a_new_user_shows_on_dashboard(client):
    user_id = sign_in_new_user(client)
    assert "No expenses yet" in profile_html(client)
    post_add(client, amount="30.00", category="Bills", description="Water bill")
    html = profile_html(client)
    assert "No expenses yet" not in html
    assert "Water bill" in html
    assert "₹30.00" in html
    summary = db_module.get_expense_summary(user_id)
    assert summary["expense_count"] == 1
    assert summary["top_category"] == "Bills"


def test_empty_description_is_stored_as_null_and_shown_as_dash(client):
    user_id = sign_in_new_user(client)
    post_add(client, description="   ")
    assert fetch_expenses(user_id)[0]["description"] is None
    assert '<td class="profile-desc">—</td>' in profile_html(client)


def test_missing_description_field_is_allowed(client):
    user_id = sign_in_new_user(client)
    form = valid_form()
    del form["description"]
    response = client.post("/expenses/add", data=form)
    assert response.status_code == 302
    assert fetch_expenses(user_id)[0]["description"] is None


def test_refreshing_profile_after_add_does_not_duplicate(client):
    user_id = sign_in_new_user(client)
    post_add(client)
    profile_html(client)
    profile_html(client)
    assert expense_count(user_id) == 1


def test_future_dates_are_accepted(client):
    user_id = sign_in_new_user(client)
    future = (date.today() + timedelta(days=40)).isoformat()
    assert post_add(client, date=future).status_code == 302
    assert fetch_expenses(user_id)[0]["date"] == future


def test_unpadded_date_is_normalised(client):
    user_id = sign_in_new_user(client)
    assert post_add(client, date="2026-1-5").status_code == 302
    assert fetch_expenses(user_id)[0]["date"] == "2026-01-05"


@pytest.mark.parametrize("category", db_module.CATEGORIES)
def test_every_category_is_accepted(client, category):
    user_id = sign_in_new_user(client)
    assert post_add(client, category=category).status_code == 302
    assert fetch_expenses(user_id)[0]["category"] == category


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        (" 5 ", 5.0),
        ("0.01", 0.01),
        ("9999999.99", 9999999.99),
        ("1.20", 1.2),
        ("1.200", 1.2),
        (".5", 0.5),
        ("5.", 5.0),
        ("12", 12.0),
    ],
)
def test_valid_amounts_are_stored_to_two_places(client, raw, stored):
    user_id = sign_in_new_user(client)
    assert post_add(client, amount=raw).status_code == 302
    assert fetch_expenses(user_id)[0]["amount"] == stored


def test_description_of_200_characters_is_accepted(client):
    user_id = sign_in_new_user(client)
    text = "x" * 200
    assert post_add(client, description=text).status_code == 302
    assert fetch_expenses(user_id)[0]["description"] == text


def test_description_is_stripped_before_the_length_check(client):
    user_id = sign_in_new_user(client)
    assert post_add(client, description="  " + "x" * 200 + "  ").status_code == 302
    assert fetch_expenses(user_id)[0]["description"] == "x" * 200


# --------------------------------------------------------------------------- #
# Invalid POST                                                                #
# --------------------------------------------------------------------------- #


def assert_rejected(client, user_id, response, message):
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert message in html
    assert 'role="alert"' in html
    assert expense_count(user_id) == 0
    return html


@pytest.mark.parametrize(
    "amount",
    [
        "0",
        "0.00",
        "-5",
        "abc",
        "",
        "   ",
        "nan",
        "inf",
        "-inf",
        "1.234",
        "10000000",
        "9999999.991",
        "1e2",
        "1,000",
        "1_000",
        "5 5",
        "+5",
        "٣",
        "1" * 21,
        "--5",
        "5.5.5",
    ],
)
def test_invalid_amounts_are_rejected(client, amount):
    user_id = sign_in_new_user(client)
    response = post_add(client, amount=amount)
    assert_rejected(client, user_id, response, AMOUNT_ERROR)


def test_missing_amount_field_is_rejected(client):
    user_id = sign_in_new_user(client)
    form = valid_form()
    del form["amount"]
    response = client.post("/expenses/add", data=form)
    assert_rejected(client, user_id, response, AMOUNT_ERROR)


@pytest.mark.parametrize("category", ["Nope", "", "food", "Food ", " Food", "FOOD"])
def test_invalid_categories_are_rejected(client, category):
    user_id = sign_in_new_user(client)
    response = post_add(client, category=category)
    assert_rejected(client, user_id, response, CATEGORY_ERROR)


def test_missing_category_field_is_rejected(client):
    user_id = sign_in_new_user(client)
    form = valid_form()
    del form["category"]
    response = client.post("/expenses/add", data=form)
    assert_rejected(client, user_id, response, CATEGORY_ERROR)


@pytest.mark.parametrize(
    "value",
    ["garbage", "2026-13-01", "20261201", "", "   ", "2026-02-30", "01/02/2026"],
)
def test_invalid_dates_are_rejected(client, value):
    user_id = sign_in_new_user(client)
    response = post_add(client, date=value)
    assert_rejected(client, user_id, response, DATE_ERROR)


def test_missing_date_field_is_rejected(client):
    user_id = sign_in_new_user(client)
    form = valid_form()
    del form["date"]
    response = client.post("/expenses/add", data=form)
    assert_rejected(client, user_id, response, DATE_ERROR)


def test_description_of_201_characters_is_rejected(client):
    user_id = sign_in_new_user(client)
    response = post_add(client, description="x" * 201)
    assert_rejected(client, user_id, response, DESCRIPTION_ERROR)


def test_first_failure_wins(client):
    user_id = sign_in_new_user(client)
    response = post_add(client, amount="0", category="Nope", date="garbage")
    html = assert_rejected(client, user_id, response, AMOUNT_ERROR)
    assert CATEGORY_ERROR not in html
    assert DATE_ERROR not in html


def test_category_error_comes_before_date_error(client):
    user_id = sign_in_new_user(client)
    response = post_add(client, category="Nope", date="garbage")
    html = assert_rejected(client, user_id, response, CATEGORY_ERROR)
    assert DATE_ERROR not in html


def test_failed_post_keeps_what_the_user_typed(client):
    sign_in_new_user(client)
    response = post_add(
        client,
        amount="1.234",
        category="Bills",
        date="2026-03-04",
        description="Phone bill",
    )
    html = response.get_data(as_text=True)
    assert 'value="1.234"' in html
    assert 'value="2026-03-04"' in html
    assert 'value="Phone bill"' in html
    assert re.search(r'<option value="Bills"\s+selected', html)
    assert not re.search(r'<option value="Food"\s+selected', html)


def test_failed_post_keeps_category_selected_but_not_placeholder(client):
    sign_in_new_user(client)
    html = post_add(client, amount="0", category="Health").get_data(as_text=True)
    assert re.search(r'<option value="Health"\s+selected', html)
    assert not re.search(r'<option value=""\s+disabled\s+selected', html)


def test_failed_post_escapes_echoed_values(client):
    sign_in_new_user(client)
    html = post_add(
        client, amount="0", description='"><script>alert(1)</script>'
    ).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# --------------------------------------------------------------------------- #
# Security                                                                    #
# --------------------------------------------------------------------------- #


def test_user_id_in_the_form_is_ignored(client, fetch_user):
    me = sign_in_new_user(client)
    demo = demo_id(fetch_user)
    before = expense_count(demo)
    response = client.post("/expenses/add", data={**valid_form(), "user_id": str(demo)})
    assert response.status_code == 302
    assert expense_count(me) == 1
    assert expense_count(demo) == before


def test_script_in_description_is_escaped_on_profile(client):
    sign_in_new_user(client)
    post_add(client, description="<script>alert(1)</script>")
    html = profile_html(client)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_sql_text_in_description_is_stored_verbatim(client):
    user_id = sign_in_new_user(client)
    text = "'; DROP TABLE expenses; --"
    assert post_add(client, description=text).status_code == 302
    assert fetch_expenses(user_id)[0]["description"] == text
    with closing(db_module.get_db()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] > 0


def test_another_users_dashboard_is_unaffected(app, client, fetch_user):
    first = sign_in_new_user(client)
    other_client = app.test_client()
    second = db_module.create_user(THIRD["name"], THIRD["email"], THIRD["password"])
    post_login(other_client, THIRD["email"], THIRD["password"])
    post_add(client, description="Private purchase")
    assert expense_count(first) == 1
    assert expense_count(second) == 0
    other_html = profile_html(other_client)
    assert "Private purchase" not in other_html
    assert "No expenses yet" in other_html


def test_get_does_not_create_an_expense(client, fetch_user):
    post_login(client)
    user_id = demo_id(fetch_user)
    before = expense_count(user_id)
    client.get("/expenses/add")
    assert expense_count(user_id) == before


def test_real_database_is_not_touched(client, real_db_state):
    _, unchanged = real_db_state
    sign_in_new_user(client)
    post_add(client)
    assert unchanged()


# --------------------------------------------------------------------------- #
# Templates and CSS                                                           #
# --------------------------------------------------------------------------- #

HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def read_source(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_template_source_has_no_inline_styles_or_hex_colours():
    source = read_source("templates", "add_expense.html")
    assert not re.search(r"\sstyle=", source)
    assert "<style" not in source
    assert not HEX_COLOUR.search(source)
    assert "|safe" not in source


def test_expense_form_css_has_no_hex_colours():
    assert not HEX_COLOUR.search(read_source("static", "css", "expense_form.css"))


def test_rendered_page_has_no_inline_styles(client):
    post_login(client)
    html = client.get("/expenses/add").get_data(as_text=True)
    assert not re.search(r"\sstyle=", html)
    assert "<style" not in html


# --------------------------------------------------------------------------- #
# Other stubs                                                                 #
# --------------------------------------------------------------------------- #


def test_edit_and_delete_are_still_stubs(client):
    assert "Step 8" in client.get("/expenses/1/edit").get_data(as_text=True)
    assert "Step 9" in client.get("/expenses/1/delete").get_data(as_text=True)


# =========================================================================== #
# Additional coverage                                                         #
# =========================================================================== #


def this_month_range():
    today = date.today()
    start = today.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return start.isoformat(), end.isoformat()


def last_month_range():
    end = date.today().replace(day=1) - timedelta(days=1)
    return end.replace(day=1).isoformat(), end.isoformat()


def filtered_profile(client, start, end):
    response = client.get("/profile", query_string={"start": start, "end": end})
    assert response.status_code == 200
    return response.get_data(as_text=True)


def stat_values(html):
    """Return the [total spent, expenses, top category] stat card values."""
    return re.findall(r'<p class="profile-stat-value">([^<]*)</p>', html)


def form_tag(html, tag, element_id):
    match = re.search(rf'<{tag}\b[^>]*\bid="{element_id}"[^>]*>', html)
    assert match, f"no <{tag} id={element_id}> in page"
    return match.group(0)


def get_form_html(client):
    post_login(client)
    response = client.get("/expenses/add")
    assert response.status_code == 200
    return response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# create_expense: extra contract                                              #
# --------------------------------------------------------------------------- #


def test_create_expense_returns_distinct_increasing_ids(app):
    user_id = db_module.create_user("Asha Rao", "asha@example.com", "secret123")
    first = db_module.create_expense(user_id, 1.0, "Food", "2026-12-01", None)
    second = db_module.create_expense(user_id, 2.0, "Food", "2026-12-01", None)
    assert isinstance(first, int)
    assert second > first


def test_create_expense_stores_amount_as_real_and_date_as_text(app):
    user_id = db_module.create_user("Asha Rao", "asha@example.com", "secret123")
    new_id = db_module.create_expense(user_id, 12.5, "Food", "2026-12-01", "Lunch")
    with closing(db_module.get_db()) as conn:
        row = conn.execute(
            "SELECT typeof(amount) AS amount_type, typeof(date) AS date_type"
            " FROM expenses WHERE id = ?",
            (new_id,),
        ).fetchone()
    assert row["amount_type"] == "real"
    assert row["date_type"] == "text"


def test_create_expense_rejects_unknown_user_when_foreign_keys_are_on(app):
    with closing(db_module.get_db()) as conn:
        before = conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        db_module.create_expense(999999, 5.0, "Food", "2026-12-01", None)
    with closing(db_module.get_db()) as conn:
        after = conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    assert after == before


def test_create_expense_does_not_change_other_rows(app, fetch_user):
    demo = demo_id(fetch_user)
    before = [dict(row) for row in fetch_expenses(demo)]
    user_id = db_module.create_user("Asha Rao", "asha@example.com", "secret123")
    db_module.create_expense(user_id, 5.0, "Other", "2026-12-01", None)
    assert [dict(row) for row in fetch_expenses(demo)] == before


# --------------------------------------------------------------------------- #
# _parse_expense_form contract                                                #
# --------------------------------------------------------------------------- #


def test_parse_expense_form_success_returns_clean_values_and_no_error():
    values, error = app_module._parse_expense_form(
        MultiDict(
            {
                "amount": " 12.50 ",
                "category": "Food",
                "date": "2026-1-5",
                "description": "  Lunch  ",
            }
        )
    )
    assert error is None
    assert values["amount"] == 12.5
    assert values["category"] == "Food"
    assert values["date"] == "2026-01-05"
    assert values["description"] == "Lunch"


def test_parse_expense_form_blank_description_becomes_none():
    values, error = app_module._parse_expense_form(
        MultiDict(valid_form(description="   "))
    )
    assert error is None
    assert values["description"] is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"amount": "0"}, AMOUNT_ERROR),
        ({"category": "Nope"}, CATEGORY_ERROR),
        ({"date": "garbage"}, DATE_ERROR),
        ({"description": "x" * 201}, DESCRIPTION_ERROR),
    ],
)
def test_parse_expense_form_failure_returns_none_and_one_message(overrides, message):
    values, error = app_module._parse_expense_form(MultiDict(valid_form(**overrides)))
    assert values is None
    assert error == message


def test_parse_expense_form_reports_the_first_failure_in_spec_order():
    form = MultiDict(
        valid_form(amount="abc", category="Nope", date="garbage", description="x" * 201)
    )
    assert app_module._parse_expense_form(form)[1] == AMOUNT_ERROR
    form["amount"] = "1"
    assert app_module._parse_expense_form(form)[1] == CATEGORY_ERROR
    form["category"] = "Food"
    assert app_module._parse_expense_form(form)[1] == DATE_ERROR
    form["date"] = TODAY
    assert app_module._parse_expense_form(form)[1] == DESCRIPTION_ERROR


# --------------------------------------------------------------------------- #
# Form markup (GET)                                                           #
# --------------------------------------------------------------------------- #


def test_form_page_title_and_heading(client):
    html = get_form_html(client)
    assert re.search(r"<title>[^<]*Add expense — Spendly", html)
    assert re.search(r"<h1[^>]*>\s*Add expense\s*</h1>", html)


def test_form_labels_are_tied_to_their_fields(client):
    html = get_form_html(client)
    for field in ("amount", "category", "date", "description"):
        assert re.search(rf'<label[^>]*\bfor="{field}"', html)
        assert re.search(rf'<(input|select)\b[^>]*\bid="{field}"', html)


def test_description_label_says_optional(client):
    html = get_form_html(client)
    assert re.search(
        r'<label[^>]*\bfor="description"[^>]*>[^<]*optional', html, re.IGNORECASE
    )


def test_amount_input_attributes(client):
    tag = form_tag(get_form_html(client), "input", "amount")
    assert 'type="number"' in tag
    assert 'name="amount"' in tag
    assert 'step="0.01"' in tag
    assert 'min="0.01"' in tag
    assert 'inputmode="decimal"' in tag
    assert "required" in tag
    assert "autofocus" in tag


def test_amount_input_has_a_visible_rupee_prefix(client):
    html = get_form_html(client)
    label_end = html.index('for="amount"')
    input_start = html.index('id="amount"')
    assert "₹" in html[label_end:input_start]


def test_date_input_attributes_and_prefill(client):
    tag = form_tag(get_form_html(client), "input", "date")
    assert 'type="date"' in tag
    assert 'name="date"' in tag
    assert "required" in tag
    assert f'value="{TODAY}"' in tag


def test_description_input_attributes_and_empty_by_default(client):
    tag = form_tag(get_form_html(client), "input", "description")
    assert 'type="text"' in tag
    assert 'name="description"' in tag
    assert 'maxlength="200"' in tag
    assert "required" not in tag
    assert 'value=""' in tag


def test_amount_is_empty_by_default(client):
    tag = form_tag(get_form_html(client), "input", "amount")
    assert 'value=""' in tag


def test_category_select_is_required_with_a_disabled_placeholder_first(client):
    html = get_form_html(client)
    select = form_tag(html, "select", "category")
    assert 'name="category"' in select
    assert "required" in select
    values = re.findall(r'<option value="([^"]*)"', html)
    assert values == ["", *db_module.CATEGORIES]
    placeholder = re.search(r'<option value=""[^>]*>\s*([^<]*?)\s*</option>', html)
    assert "disabled" in placeholder.group(0)
    assert placeholder.group(1) == "Choose a category"


def test_no_real_category_is_preselected_on_a_fresh_form(client):
    html = get_form_html(client)
    for category in db_module.CATEGORIES:
        assert not re.search(rf'<option value="{category}"[^>]*\bselected', html)


def test_category_options_are_labelled_with_their_names(client):
    html = get_form_html(client)
    for category in db_module.CATEGORIES:
        assert re.search(
            rf'<option value="{category}"[^>]*>\s*{category}\s*</option>', html
        )


def test_no_error_is_shown_on_a_fresh_form(client):
    assert 'role="alert"' not in get_form_html(client)


def test_save_button_and_cancel_link(client):
    html = get_form_html(client)
    assert re.search(
        r'<button[^>]*type="submit"[^>]*class="[^"]*btn-primary[^"]*"[^>]*>\s*'
        r"Save expense\s*</button>",
        html,
    ) or re.search(
        r'<button[^>]*class="[^"]*btn-primary[^"]*"[^>]*type="submit"[^>]*>\s*'
        r"Save expense\s*</button>",
        html,
    )
    assert re.search(
        r'<a[^>]*href="/profile"[^>]*class="[^"]*btn-ghost[^"]*"[^>]*>\s*Cancel\s*</a>',
        html,
    ) or re.search(
        r'<a[^>]*class="[^"]*btn-ghost[^"]*"[^>]*href="/profile"[^>]*>\s*Cancel\s*</a>',
        html,
    )


def test_cancel_link_goes_to_profile_and_adds_nothing(client, fetch_user):
    html = get_form_html(client)
    user_id = demo_id(fetch_user)
    before = expense_count(user_id)
    cancel = re.search(r'<a[^>]*href="([^"]*)"[^>]*>\s*Cancel\s*</a>', html)
    if cancel is None:
        cancel = re.search(r"<a[^>]*>\s*Cancel\s*</a>", html)
    assert cancel is not None
    assert 'href="/profile"' in cancel.group(0)
    assert client.get("/profile").status_code == 200
    assert expense_count(user_id) == before


def test_form_page_loads_its_stylesheet(client):
    html = get_form_html(client)
    match = re.search(r'href="([^"]*expense_form\.css[^"]*)"', html)
    assert match
    assert client.get(match.group(1)).status_code == 200


@pytest.mark.parametrize("method", ["put", "delete", "patch"])
def test_add_expense_only_allows_get_and_post(client, method):
    post_login(client)
    assert getattr(client, method)("/expenses/add").status_code == 405


# --------------------------------------------------------------------------- #
# Profile page links                                                          #
# --------------------------------------------------------------------------- #


def test_profile_header_add_expense_link_points_at_the_form(client):
    post_login(client)
    html = profile_html(client)
    assert re.search(r'<a[^>]*href="/expenses/add"[^>]*>\s*Add expense\s*</a>', html)


def test_profile_empty_state_add_expense_link_points_at_the_form(client):
    sign_in_new_user(client)
    html = profile_html(client)
    assert "No expenses yet" in html
    links = re.findall(r'<a[^>]*href="/expenses/add"[^>]*>\s*Add expense\s*</a>', html)
    assert len(links) >= 2


def test_following_the_profile_add_expense_link_opens_the_form(client):
    post_login(client)
    href = re.search(
        r'<a[^>]*href="([^"]*)"[^>]*>\s*Add expense\s*</a>', profile_html(client)
    ).group(1)
    response = client.get(href)
    assert response.status_code == 200
    assert 'name="amount"' in response.get_data(as_text=True)


# --------------------------------------------------------------------------- #
# Redirect behaviour                                                          #
# --------------------------------------------------------------------------- #


def test_following_the_redirect_lands_on_profile_with_the_new_row(client):
    sign_in_new_user(client)
    response = client.post(
        "/expenses/add",
        data=valid_form(description="Followed redirect"),
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert response.request.path == "/profile"
    assert "Followed redirect" in response.get_data(as_text=True)


def test_successful_post_does_not_render_a_page(client):
    sign_in_new_user(client)
    response = post_add(client)
    assert response.status_code == 302
    assert "Save expense" not in response.get_data(as_text=True)


def test_signed_out_post_with_invalid_data_still_redirects_to_login(client, fetch_user):
    before = expense_count(demo_id(fetch_user))
    response = post_add(client, amount="abc")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert expense_count(demo_id(fetch_user)) == before


# --------------------------------------------------------------------------- #
# Profile display of the new expense                                          #
# --------------------------------------------------------------------------- #


def test_new_expense_row_shows_amount_category_and_date_on_profile(client):
    sign_in_new_user(client)
    post_add(
        client,
        amount="12.5",
        category="Health",
        date="2026-1-5",
        description="Pharmacy",
    )
    html = profile_html(client)
    assert "₹12.50" in html
    assert '<span class="profile-tag">Health</span>' in html
    assert 'datetime="2026-01-05"' in html
    assert "Pharmacy" in html


def test_dashboard_stat_cards_after_two_adds(client):
    sign_in_new_user(client)
    post_add(client, amount="10.10", category="Food", description="One")
    post_add(client, amount="20.20", category="Bills", description="Two")
    assert stat_values(profile_html(client)) == ["₹30.30", "2", "Bills"]


def test_dashboard_stat_cards_for_a_first_expense(client):
    sign_in_new_user(client)
    post_add(client, amount="45.50", category="Shopping")
    assert stat_values(profile_html(client)) == ["₹45.50", "1", "Shopping"]


def test_category_breakdown_includes_the_new_category(client):
    sign_in_new_user(client)
    post_add(client, amount="8.00", category="Transport")
    html = profile_html(client)
    assert "Spending by category" in html
    assert '<span class="profile-category-name">Transport</span>' in html
    assert "100%" in html
    assert "1 expense<" in html


def test_recent_expenses_are_ordered_by_date_newest_first(client):
    sign_in_new_user(client)
    newer = (date.today() - timedelta(days=1)).isoformat()
    older = (date.today() - timedelta(days=30)).isoformat()
    post_add(client, date=newer, description="Newer item")
    post_add(client, date=older, description="Older item")
    html = profile_html(client)
    assert html.index("Newer item") < html.index("Older item")


def test_new_expense_for_demo_leaves_seeded_rows_unchanged(client, fetch_user):
    post_login(client)
    user_id = demo_id(fetch_user)
    before = [dict(row) for row in fetch_expenses(user_id)]
    post_add(client)
    after = [dict(row) for row in fetch_expenses(user_id)]
    assert after[:-1] == before
    assert len(after) == len(before) + 1


@pytest.mark.parametrize(
    ("raw", "stored"),
    [("19.99", 19.99), ("0.07", 0.07), ("1234567.89", 1234567.89), ("3.10", 3.1)],
)
def test_amount_is_stored_as_the_exact_two_place_value(client, raw, stored):
    user_id = sign_in_new_user(client)
    assert post_add(client, amount=raw).status_code == 302
    assert fetch_expenses(user_id)[0]["amount"] == stored


def test_description_surrounding_whitespace_is_stripped_on_save(client):
    user_id = sign_in_new_user(client)
    post_add(client, description="  Coffee  beans  ")
    assert fetch_expenses(user_id)[0]["description"] == "Coffee  beans"


# --------------------------------------------------------------------------- #
# Date filter interaction                                                     #
# --------------------------------------------------------------------------- #


def test_expense_dated_this_month_appears_under_this_month_filter(client):
    user_id = sign_in_new_user(client)
    start, end = this_month_range()
    post_add(
        client,
        date=date.today().isoformat(),
        amount="7.25",
        description="This month purchase",
    )
    html = filtered_profile(client, start, end)
    assert "This month purchase" in html
    assert "No expenses in this period" not in html
    assert stat_values(html)[:2] == ["₹7.25", "1"]
    summary = db_module.get_expense_summary(user_id, start_date=start, end_date=end)
    assert summary["expense_count"] == 1


def test_expense_dated_last_month_appears_under_last_month_filter(client):
    user_id = sign_in_new_user(client)
    start, end = last_month_range()
    post_add(client, date=start, amount="9.50", description="Last month purchase")
    html = filtered_profile(client, start, end)
    assert "Last month purchase" in html
    assert stat_values(html)[:2] == ["₹9.50", "1"]
    summary = db_module.get_expense_summary(user_id, start_date=start, end_date=end)
    assert summary["expense_count"] == 1


def test_expense_dated_last_month_is_absent_from_this_month_filter(client):
    sign_in_new_user(client)
    last_start, _ = last_month_range()
    this_start, this_end = this_month_range()
    post_add(client, date=last_start, description="Last month purchase")
    html = filtered_profile(client, this_start, this_end)
    assert "Last month purchase" not in html
    assert "No expenses in this period" in html


def test_expense_dated_this_month_is_absent_from_last_month_filter(client):
    sign_in_new_user(client)
    last_start, last_end = last_month_range()
    post_add(client, date=date.today().isoformat(), description="This month purchase")
    html = filtered_profile(client, last_start, last_end)
    assert "This month purchase" not in html
    assert "No expenses in this period" in html


def test_expense_on_the_last_day_of_last_month_is_in_last_month_only(client):
    user_id = sign_in_new_user(client)
    last_start, last_end = last_month_range()
    this_start, this_end = this_month_range()
    post_add(client, date=last_end)
    assert (
        db_module.get_expense_summary(
            user_id, start_date=last_start, end_date=last_end
        )["expense_count"]
        == 1
    )
    assert (
        db_module.get_expense_summary(
            user_id, start_date=this_start, end_date=this_end
        )["expense_count"]
        == 0
    )


def test_unpadded_date_is_found_by_the_date_filter(client):
    user_id = sign_in_new_user(client)
    post_add(client, date="2026-1-5")
    summary = db_module.get_expense_summary(
        user_id, start_date="2026-01-01", end_date="2026-01-31"
    )
    assert summary["expense_count"] == 1


def test_adding_last_month_expense_for_demo_changes_only_last_month_counts(
    client, fetch_user
):
    post_login(client)
    user_id = demo_id(fetch_user)
    last_start, last_end = last_month_range()
    this_start, this_end = this_month_range()
    last_before = db_module.get_expense_summary(
        user_id, start_date=last_start, end_date=last_end
    )
    this_before = db_module.get_expense_summary(
        user_id, start_date=this_start, end_date=this_end
    )
    post_add(client, date=last_start, amount="15.00")
    last_after = db_module.get_expense_summary(
        user_id, start_date=last_start, end_date=last_end
    )
    this_after = db_module.get_expense_summary(
        user_id, start_date=this_start, end_date=this_end
    )
    assert last_after["expense_count"] == last_before["expense_count"] + 1
    assert last_after["total_spent"] == pytest.approx(last_before["total_spent"] + 15.0)
    assert this_after == this_before


# --------------------------------------------------------------------------- #
# Rejections leave everything unchanged                                       #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "0"},
        {"amount": "1.234"},
        {"category": "Nope"},
        {"date": "garbage"},
        {"description": "x" * 201},
    ],
)
def test_rejected_post_leaves_dashboard_totals_unchanged(client, fetch_user, overrides):
    post_login(client)
    user_id = demo_id(fetch_user)
    summary_before = db_module.get_expense_summary(user_id)
    stats_before = stat_values(profile_html(client))
    response = post_add(client, **overrides)
    assert response.status_code == 200
    assert db_module.get_expense_summary(user_id) == summary_before
    assert stat_values(profile_html(client)) == stats_before


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"amount": "-5"}, AMOUNT_ERROR),
        ({"category": "Nope"}, CATEGORY_ERROR),
        ({"date": "garbage"}, DATE_ERROR),
        ({"description": "x" * 201}, DESCRIPTION_ERROR),
    ],
)
def test_each_error_keeps_every_submitted_value(client, overrides, message):
    sign_in_new_user(client)
    submitted = valid_form(**overrides)
    response = client.post("/expenses/add", data=submitted)
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert message in html
    assert f'value="{submitted["amount"]}"' in html
    assert f'value="{submitted["date"]}"' in html
    assert f'value="{submitted["description"]}"' in html
    if submitted["category"] in db_module.CATEGORIES:
        assert re.search(
            rf'<option value="{submitted["category"]}"[^>]*\bselected', html
        )


def test_error_message_is_shown_above_the_form_in_the_alert_element(client):
    sign_in_new_user(client)
    html = post_add(client, amount="0").get_data(as_text=True)
    alert = re.search(r'<[^>]*role="alert"[^>]*>\s*([^<]*?)\s*<', html)
    assert alert and alert.group(1) == AMOUNT_ERROR
    assert html.index('role="alert"') < html.index('action="/expenses/add"')
    assert "expense-form-error" in alert.group(0)


def test_only_one_error_message_is_shown(client):
    sign_in_new_user(client)
    html = post_add(
        client, amount="0", category="Nope", date="garbage", description="x" * 201
    ).get_data(as_text=True)
    assert html.count('role="alert"') == 1
    assert DESCRIPTION_ERROR not in html


# --------------------------------------------------------------------------- #
# Ownership                                                                   #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("fake_id", ["999999", "abc", "", "-1"])
def test_bogus_user_id_in_the_form_is_ignored(client, fake_id):
    me = sign_in_new_user(client)
    response = client.post("/expenses/add", data={**valid_form(), "user_id": fake_id})
    assert response.status_code == 302
    assert expense_count(me) == 1
    with closing(db_module.get_db()) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM expenses WHERE user_id = ?", (999999,)
            ).fetchone()[0]
            == 0
        )


def test_new_expense_does_not_change_the_demo_dashboard(client, app, fetch_user):
    sign_in_new_user(client)
    demo = demo_id(fetch_user)
    before = db_module.get_expense_summary(demo)
    post_add(client, amount="500.00", description="Not for demo")
    assert db_module.get_expense_summary(demo) == before
    demo_client = app.test_client()
    post_login(demo_client)
    assert "Not for demo" not in profile_html(demo_client)


def test_two_users_each_see_only_their_own_new_expense(app, client):
    first = sign_in_new_user(client)
    second_client = app.test_client()
    second = db_module.create_user(THIRD["name"], THIRD["email"], THIRD["password"])
    post_login(second_client, THIRD["email"], THIRD["password"])
    post_add(client, description="First user item")
    post_add(second_client, description="Second user item")
    first_html = profile_html(client)
    second_html = profile_html(second_client)
    assert "First user item" in first_html and "Second user item" not in first_html
    assert "Second user item" in second_html and "First user item" not in second_html
    assert expense_count(first) == 1
    assert expense_count(second) == 1


def test_sql_text_in_description_is_shown_as_text_and_table_survives(client):
    sign_in_new_user(client)
    post_add(client, description="'; DROP TABLE expenses; --")
    html = profile_html(client)
    assert "DROP TABLE expenses" in html
    with closing(db_module.get_db()) as conn:
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'expenses'"
        ).fetchone()


# --------------------------------------------------------------------------- #
# Source and documentation checks                                             #
# --------------------------------------------------------------------------- #


def test_template_uses_url_for_and_has_no_hardcoded_urls_or_scripts():
    source = read_source("templates", "add_expense.html")
    assert "url_for('add_expense')" in source
    assert "url_for('profile')" in source
    assert 'href="/' not in source
    assert 'action="/' not in source
    assert "<script" not in source
    assert '{% extends "base.html" %}' in source


def test_expense_form_css_defines_the_documented_classes():
    css = read_source("static", "css", "expense_form.css")
    for selector in (
        ".expense-form-page",
        ".expense-form-card",
        ".expense-form-error",
        ".expense-form-amount",
        ".expense-form-actions",
    ):
        assert selector in css
    assert "720px" in css
    assert "var(--danger)" in css
    assert "var(--danger-light)" in css


def test_expense_form_css_has_no_style_tags():
    assert "<style" not in read_source("static", "css", "expense_form.css")


def test_claude_md_lists_add_expense_as_implemented():
    text = read_source("CLAUDE.md")
    row = next(line for line in text.splitlines() if "/expenses/add" in line)
    assert "GET, POST" in row
    assert "Implemented" in row
    assert "Stub" not in row


def test_edit_and_delete_stubs_keep_their_step_text(client):
    assert client.get("/expenses/1/edit").get_data(as_text=True) == (
        "Edit expense — coming in Step 8"
    )
    assert client.get("/expenses/1/delete").get_data(as_text=True) == (
        "Delete expense — coming in Step 9"
    )


# --------------------------------------------------------------------------- #
# Session cookie                                                              #
# --------------------------------------------------------------------------- #


def test_session_cookie_is_samesite_lax(client):
    response = post_login(client)
    cookies = response.headers.getlist("Set-Cookie")
    assert any("SameSite=Lax" in cookie for cookie in cookies)
