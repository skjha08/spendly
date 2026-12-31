"""Tests for editing an expense (.claude/specs/08-edit-expense.md)."""

import html as html_lib
import re
from contextlib import closing
from datetime import date

import pytest

import database.db as db_module

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
OTHER = {"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"}

HUGE_ID = 2**63


def post_login(client, user=DEMO):
    return client.post(
        "/login", data={"email": user["email"], "password": user["password"]}
    )


def sign_in_other(client):
    db_module.create_user(OTHER["name"], OTHER["email"], OTHER["password"])
    post_login(client, OTHER)


def demo_id():
    return db_module.get_user_by_email(DEMO["email"])["id"]


def make_expense(description="Original note", amount=20.0):
    return db_module.create_expense(
        demo_id(), amount, "Food", date.today().isoformat(), description
    )


def all_expenses():
    with closing(db_module.get_db()) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM expenses ORDER BY id")]


def stored(expense_id):
    return next(row for row in all_expenses() if row["id"] == expense_id)


def edit_url(expense_id):
    return f"/expenses/{expense_id}/edit"


def valid_form(**overrides):
    form = {
        "amount": "45.50",
        "category": "Bills",
        "date": date.today().replace(day=2).isoformat(),
        "description": "Corrected note",
    }
    form.update(overrides)
    return form


def page(client, url):
    return client.get(url).get_data(as_text=True)


# --- helpers ---------------------------------------------------------------


def test_get_expense_by_id_returns_only_the_owners_row(app):
    expense_id = make_expense()
    row = db_module.get_expense_by_id(expense_id, demo_id())
    assert (row["id"], row["amount"], row["category"]) == (expense_id, 20.0, "Food")
    assert db_module.get_expense_by_id(expense_id, demo_id() + 1) is None
    assert db_module.get_expense_by_id(HUGE_ID, demo_id()) is None


def test_update_expense_changes_one_row_for_the_owner(app):
    expense_id = make_expense()
    before = stored(expense_id)
    changed = db_module.update_expense(
        expense_id, demo_id(), 5.0, "Health", "2026-01-05", None
    )
    after = stored(expense_id)
    assert changed == 1
    assert after == {
        **before,
        "amount": 5.0,
        "category": "Health",
        "date": "2026-01-05",
        "description": None,
    }


def test_update_expense_ignores_another_users_row(app):
    expense_id = make_expense()
    before = all_expenses()
    changed = db_module.update_expense(
        expense_id, demo_id() + 1, 5.0, "Health", "2026-01-05", None
    )
    assert changed == 0
    assert all_expenses() == before


# --- access ----------------------------------------------------------------


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("expense_id", [1, 99999, HUGE_ID])
def test_logged_out_is_redirected_and_nothing_changes(client, method, expense_id):
    before = all_expenses()
    response = getattr(client, method)(edit_url(expense_id), data=valid_form())
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert all_expenses() == before


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("expense_id", [99999, HUGE_ID])
def test_missing_expense_is_404(client, method, expense_id):
    post_login(client)
    response = getattr(client, method)(edit_url(expense_id), data=valid_form())
    assert response.status_code == 404


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("amount", ["45.50", "abc"])
def test_another_users_expense_is_404(client, method, amount):
    expense_id = make_expense()
    before = all_expenses()
    sign_in_other(client)
    response = getattr(client, method)(
        edit_url(expense_id), data=valid_form(amount=amount)
    )
    assert response.status_code == 404
    assert "Original note" not in response.get_data(as_text=True)
    assert all_expenses() == before


# --- form ------------------------------------------------------------------


def test_get_prefills_the_stored_values(client):
    expense_id = make_expense(amount=12.5)
    post_login(client)
    html = page(client, edit_url(expense_id))
    assert f'action="{edit_url(expense_id)}"' in html
    assert 'value="12.50"' in html
    assert '<option value="Food" selected>' in html
    assert f'value="{date.today().isoformat()}"' in html
    assert 'value="Original note"' in html
    assert "Save changes" in html


def test_null_description_is_an_empty_field(client):
    expense_id = make_expense(description=None)
    post_login(client)
    html = page(client, edit_url(expense_id))
    field = re.search(r'<input[^>]*name="description"[^>]*>', html).group(0)
    assert 'value=""' in field


def test_valid_post_updates_the_row_and_totals(client):
    expense_id = make_expense()
    count = len(all_expenses())
    total = db_module.get_expense_summary(demo_id())["total_spent"]
    post_login(client)

    response = client.post(edit_url(expense_id), data=valid_form())

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")
    row = stored(expense_id)
    assert (row["amount"], row["category"]) == (45.5, "Bills")
    assert row["description"] == "Corrected note"
    assert len(all_expenses()) == count
    new_total = db_module.get_expense_summary(demo_id())["total_spent"]
    assert new_total == pytest.approx(total + 25.5)
    assert "Corrected note" in page(client, "/profile")


def test_extra_id_and_user_id_fields_are_ignored(client):
    target, bystander = make_expense(), make_expense("Leave me")
    untouched = stored(bystander)
    post_login(client)
    client.post(edit_url(target), data=valid_form(id=str(bystander), user_id="999"))
    assert stored(target)["description"] == "Corrected note"
    assert stored(target)["user_id"] == demo_id()
    assert stored(bystander) == untouched


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"amount": "0"}, "Please enter an amount greater than 0"),
        ({"amount": "1.234"}, "Please enter an amount greater than 0"),
        ({"category": "Travel"}, "Please choose a category."),
        ({"date": "2026-13-01"}, "Please enter the date as YYYY-MM-DD."),
        ({"description": "x" * 201}, "Description must be 200 characters or fewer."),
    ],
)
def test_invalid_post_keeps_typed_values_and_row(client, overrides, message):
    expense_id = make_expense()
    before = all_expenses()
    post_login(client)

    form = valid_form(**overrides)
    response = client.post(edit_url(expense_id), data=form)
    html = html_lib.unescape(response.get_data(as_text=True))

    assert response.status_code == 200
    assert 'role="alert"' in html
    assert message in html
    assert f'value="{form["amount"]}"' in html
    assert f'value="{form["description"]}"' in html
    assert "Original note" not in html
    assert all_expenses() == before


# --- profile page ----------------------------------------------------------


def test_each_profile_row_links_to_its_own_edit_page(client):
    post_login(client)
    html = page(client, "/profile")
    links = re.findall(r'href="/expenses/(\d+)/edit"', html)
    expected = [str(r["id"]) for r in db_module.get_recent_expenses(demo_id())]
    assert links == expected


def test_script_in_description_is_escaped(client):
    expense_id = make_expense("<script>alert(1)</script>")
    post_login(client)
    for url in (edit_url(expense_id), "/profile"):
        html = page(client, url)
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;" in html


def test_delete_is_still_a_stub(client):
    assert page(client, "/expenses/1/delete") == "Delete expense — coming in Step 9"
