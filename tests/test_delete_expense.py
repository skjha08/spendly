"""Tests for deleting an expense (.claude/specs/09-delete-expense.md)."""

import re
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

import database.db as db_module

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
OTHER = {"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"}

HUGE_ID = 2**63
ROOT = Path(__file__).resolve().parent.parent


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


def delete_url(expense_id):
    return f"/expenses/{expense_id}/delete"


def page(client, url):
    return client.get(url).get_data(as_text=True)


# --- helper ----------------------------------------------------------------


def test_helper_deletes_one_row_for_the_owner(app):
    expense_id = make_expense()
    before = all_expenses()
    assert db_module.delete_expense_by_id(expense_id, demo_id()) == 1
    assert all_expenses() == [r for r in before if r["id"] != expense_id]


def test_helper_ignores_another_user_and_huge_ids(app):
    expense_id = make_expense()
    before = all_expenses()
    assert db_module.delete_expense_by_id(expense_id, demo_id() + 1) == 0
    assert db_module.delete_expense_by_id(HUGE_ID, demo_id()) == 0
    assert all_expenses() == before


# --- access ----------------------------------------------------------------


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("expense_id", [1, 99999, HUGE_ID])
def test_logged_out_is_redirected_and_nothing_changes(client, method, expense_id):
    before = all_expenses()
    response = getattr(client, method)(delete_url(expense_id))
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert all_expenses() == before


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("expense_id", [99999, HUGE_ID])
def test_missing_expense_is_404(client, method, expense_id):
    post_login(client)
    before = all_expenses()
    assert getattr(client, method)(delete_url(expense_id)).status_code == 404
    assert all_expenses() == before


@pytest.mark.parametrize("method", ["get", "post"])
def test_another_users_expense_is_404(client, method):
    expense_id = make_expense()
    before = all_expenses()
    sign_in_other(client)
    response = getattr(client, method)(delete_url(expense_id))
    assert response.status_code == 404
    assert "Original note" not in response.get_data(as_text=True)
    assert all_expenses() == before


# --- confirm and delete ----------------------------------------------------


def test_get_shows_the_expense_and_deletes_nothing(client):
    expense_id = make_expense(amount=12.5)
    before = all_expenses()
    post_login(client)
    html = page(client, delete_url(expense_id))
    assert f'action="{delete_url(expense_id)}"' in html
    for text in (date.today().isoformat(), "Food", "Original note", "₹12.50"):
        assert text in html
    assert "cannot be undone" in html
    assert 'href="/profile"' in html
    assert all_expenses() == before


def test_null_description_shows_a_dash(client):
    expense_id = make_expense(description=None)
    post_login(client)
    assert "<dd>—</dd>" in page(client, delete_url(expense_id))


def test_post_removes_only_that_row_and_updates_totals(client):
    expense_id = make_expense()
    before = all_expenses()
    summary = db_module.get_expense_summary(demo_id())
    post_login(client)

    response = client.post(delete_url(expense_id))

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")
    assert all_expenses() == [r for r in before if r["id"] != expense_id]
    after = db_module.get_expense_summary(demo_id())
    assert after["expense_count"] == summary["expense_count"] - 1
    assert after["total_spent"] == pytest.approx(summary["total_spent"] - 20.0)
    assert "Original note" not in page(client, "/profile")


def test_second_post_is_404(client):
    expense_id = make_expense()
    post_login(client)
    client.post(delete_url(expense_id))
    before = all_expenses()
    assert client.post(delete_url(expense_id)).status_code == 404
    assert all_expenses() == before


def test_extra_id_and_user_id_fields_are_ignored(client):
    target, bystander = make_expense(), make_expense("Leave me")
    post_login(client)
    client.post(delete_url(target), data={"id": str(bystander), "user_id": "999"})
    ids = [row["id"] for row in all_expenses()]
    assert target not in ids
    assert bystander in ids


def test_deleting_every_expense_shows_the_empty_state(client):
    post_login(client)
    for row in all_expenses():
        client.post(delete_url(row["id"]))
    assert "No expenses yet" in page(client, "/profile")


# --- pages -----------------------------------------------------------------


def test_each_profile_row_links_to_its_own_delete_page(client):
    post_login(client)
    html = page(client, "/profile")
    links = re.findall(r'href="/expenses/(\d+)/delete"', html)
    expected = [str(r["id"]) for r in db_module.get_recent_expenses(demo_id())]
    assert links == expected


def test_script_in_description_is_escaped(client):
    expense_id = make_expense("<script>alert(1)</script>")
    post_login(client)
    html = page(client, delete_url(expense_id))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_new_files_follow_the_style_rules():
    css = (ROOT / "static" / "css" / "delete_expense.css").read_text(encoding="utf-8")
    html = (ROOT / "templates" / "delete_expense.html").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert not re.search(r"\sstyle=|<style|<script", html)
