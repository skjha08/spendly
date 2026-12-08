"""Tests for Step 6: date filter on the profile page.

Expected values come from the spec (.claude/specs/06-date-filter-profile-page.md)
and the seed data: the demo user has 8 expenses in the current month on days
1, 4, 8, 11, 15, 19, 23 and 27.
"""
import re
from contextlib import closing
from datetime import date, timedelta
from html import unescape

import pytest

import app as app_module
import database.db as db_module

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
OTHER = {"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"}

FORMAT_ERROR = "Please enter dates as YYYY-MM-DD."
ORDER_ERROR = "Start date must be on or before the end date."
PRESET_LABELS = ["This month", "Last month", "This year", "All time"]

FIRST_OF_MONTH = date.today().replace(day=1)
LAST_MONTH_END = FIRST_OF_MONTH - timedelta(days=1)
LAST_MONTH_START = LAST_MONTH_END.replace(day=1)


def _next_month_first(d):
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


THIS_MONTH_END = _next_month_first(FIRST_OF_MONTH) - timedelta(days=1)


def d(day):
    """ISO date string for `day` of the current month."""
    return FIRST_OF_MONTH.replace(day=day).isoformat()


def label(iso):
    """Spec's date label format, e.g. '1 Dec 2026'."""
    parsed = date.fromisoformat(iso)
    return f"{parsed.day} {parsed.strftime('%b %Y')}"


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


def profile_html(client, query_string=None, **kwargs):
    response = client.get("/profile", query_string=query_string, **kwargs)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def table_rows(html):
    tbody = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    return re.findall(r"<tr>", tbody.group(1)) if tbody else []


def stat_values(html):
    return re.findall(r'profile-stat-value">([^<]*)<', html)


def category_pcts(html):
    return re.findall(
        r'profile-category-name">([^<]+)<.*?profile-category-pct">(\d+)%<',
        html, re.S,
    )


def presets(html):
    """Return {label: (href, is_active, has_aria_current)} for the preset links."""
    found = {}
    for attrs, text in re.findall(
        r'<a\b([^>]*\bclass="profile-filter-preset[^"]*"[^>]*)>([^<]+)</a>', html
    ):
        href = re.search(r'href="([^"]*)"', attrs).group(1)
        classes = re.search(r'class="([^"]*)"', attrs).group(1).split()
        found[text.strip()] = (
            href, "is-active" in classes, 'aria-current="true"' in attrs,
        )
    return found


def active_presets(html):
    return [name for name, (_, active, _) in presets(html).items() if active]


def input_value(html, name):
    tag = re.search(rf'<input\b[^>]*\bname="{name}"[^>]*>', html).group(0)
    return re.search(r'value="([^"]*)"', tag).group(1)


def has_clear_link(html):
    return re.search(r'<a href="/profile"[^>]*>Clear</a>', html) is not None


def _add_expense(user_id, amount, category, day_iso, description=None):
    with closing(db_module.get_db()) as conn, conn:
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, day_iso, description),
        )


@pytest.fixture
def demo_id(fetch_user):
    return fetch_user(DEMO["email"])["id"]


# --------------------------------------------------------------------------- #
# _date_clause                                                                #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("start, end, expected", [
    (None, None, ("", [])),
    ("2026-12-01", None, (" AND date >= ?", ["2026-12-01"])),
    (None, "2026-12-31", (" AND date <= ?", ["2026-12-31"])),
    ("2026-12-01", "2026-12-31",
     (" AND date >= ? AND date <= ?", ["2026-12-01", "2026-12-31"])),
])
def test_date_clause_rows(start, end, expected):
    sql, params = db_module._date_clause(start, end)
    assert (sql, list(params)) == expected


def test_date_clause_never_puts_values_in_sql():
    nasty = "2026-12-01' OR '1'='1"
    sql, params = db_module._date_clause(nasty, nasty)
    assert nasty not in sql
    assert "'" not in sql
    assert list(params) == [nasty, nasty]


# --------------------------------------------------------------------------- #
# _parse_date_range                                                           #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("args, expected", [
    ({}, (None, None, None)),
    ({"start": "", "end": ""}, (None, None, None)),
    ({"start": "2026-12-01"}, ("2026-12-01", None, None)),
    ({"end": "2026-12-31"}, (None, "2026-12-31", None)),
    ({"start": "2026-12-01", "end": "2026-12-31"},
     ("2026-12-01", "2026-12-31", None)),
    ({"start": "2026-12-08", "end": "2026-12-08"},
     ("2026-12-08", "2026-12-08", None)),
    ({"start": "2026-1-5"}, ("2026-01-05", None, None)),
    ({"start": "  2026-12-01 ", "end": " 2026-12-31\t"},
     ("2026-12-01", "2026-12-31", None)),
    ({"start": "2028-02-29"}, ("2028-02-29", None, None)),
])
def test_parse_date_range_valid(args, expected):
    assert app_module._parse_date_range(args) == expected


@pytest.mark.parametrize("args", [
    {"start": "garbage"},
    {"end": "garbage"},
    {"start": "20261201"},
    {"start": "2026-02-30"},
    {"start": "2026-13-01"},
    {"start": "2026/12/01"},
    {"start": "<script>alert(1)</script>"},
    {"start": "2026-12-01", "end": "abc"},
    {"start": "abc", "end": "2026-12-31"},
])
def test_parse_date_range_rejects_malformed(args):
    assert app_module._parse_date_range(args) == (None, None, FORMAT_ERROR)


def test_parse_date_range_rejects_start_after_end():
    result = app_module._parse_date_range(
        {"start": "2026-12-20", "end": "2026-12-01"})
    assert result == (None, None, ORDER_ERROR)


# --------------------------------------------------------------------------- #
# _date_presets                                                               #
# --------------------------------------------------------------------------- #

def _preset_list(this_m, last_m, year):
    return [
        {"label": "This month", "start": this_m[0], "end": this_m[1]},
        {"label": "Last month", "start": last_m[0], "end": last_m[1]},
        {"label": "This year", "start": f"{year}-01-01", "end": f"{year}-12-31"},
        {"label": "All time", "start": None, "end": None},
    ]


@pytest.mark.parametrize("today, expected", [
    (date(2026, 12, 8), _preset_list(("2026-12-01", "2026-12-31"),
                                     ("2026-11-01", "2026-11-30"), 2026)),
    (date(2027, 1, 15), _preset_list(("2027-01-01", "2027-01-31"),
                                     ("2026-12-01", "2026-12-31"), 2027)),
    (date(2028, 3, 10), _preset_list(("2028-03-01", "2028-03-31"),
                                     ("2028-02-01", "2028-02-29"), 2028)),
    (date(2027, 2, 3), _preset_list(("2027-02-01", "2027-02-28"),
                                    ("2027-01-01", "2027-01-31"), 2027)),
])
def test_date_presets(today, expected):
    result = app_module._date_presets(today)
    assert [dict(p) for p in result] == expected


# --------------------------------------------------------------------------- #
# Query helpers: expected-values table                                        #
# --------------------------------------------------------------------------- #

ALL_PCTS = [("Bills", 30), ("Shopping", 22), ("Food", 16), ("Transport", 14),
            ("Health", 9), ("Entertainment", 6), ("Other", 3)]

EXPECTED_ROWS = [
    # (id, start, end, count, total, top, pcts)
    ("all_time", None, None, 8, 281.84, "Bills", ALL_PCTS),
    ("this_month", FIRST_OF_MONTH.isoformat(), THIS_MONTH_END.isoformat(),
     8, 281.84, "Bills", ALL_PCTS),
    ("d1_to_d10", d(1), d(10), 3, 137.70, "Bills",
     [("Bills", 62), ("Transport", 29), ("Food", 9)]),
    ("start_d23", d(23), None, 2, 42.40, "Food", [("Food", 76), ("Other", 24)]),
    ("end_d4", None, d(4), 2, 52.50, "Transport",
     [("Transport", 76), ("Food", 24)]),
    ("last_month", LAST_MONTH_START.isoformat(), LAST_MONTH_END.isoformat(),
     0, 0.0, None, []),
]


@pytest.mark.parametrize("start, end, count, total, top, pcts",
                         [row[1:] for row in EXPECTED_ROWS],
                         ids=[row[0] for row in EXPECTED_ROWS])
def test_helpers_match_expected_values(app, demo_id, start, end, count, total,
                                       top, pcts):
    summary = db_module.get_expense_summary(demo_id, start_date=start,
                                            end_date=end)
    assert summary["expense_count"] == count
    assert summary["total_spent"] == pytest.approx(total)
    assert summary["top_category"] == top

    breakdown = db_module.get_category_breakdown(demo_id, start_date=start,
                                                 end_date=end)
    assert [(row["category"], row["pct"]) for row in breakdown] == pcts
    assert sum(row["count"] for row in breakdown) == count

    recent = db_module.get_recent_expenses(demo_id, start_date=start,
                                           end_date=end)
    assert len(recent) == count
    for row in recent:
        assert start is None or row["date"] >= start
        assert end is None or row["date"] <= end


def test_range_bounds_are_inclusive(app, demo_id):
    summary = db_module.get_expense_summary(demo_id, start_date=d(8),
                                            end_date=d(8))
    assert summary["expense_count"] == 1
    assert summary["total_spent"] == pytest.approx(85.20)
    assert summary["top_category"] == "Bills"
    # Start on one expense's day and end on another's: both ends counted.
    recent = db_module.get_recent_expenses(demo_id, start_date=d(4),
                                           end_date=d(11))
    assert [row["date"] for row in recent] == [d(11), d(8), d(4)]


def test_helpers_without_dates_are_unchanged(app, demo_id):
    summary = db_module.get_expense_summary(demo_id)
    assert summary == db_module.get_expense_summary(demo_id, start_date=None,
                                                    end_date=None)
    assert summary["expense_count"] == 8
    assert summary["total_spent"] == pytest.approx(281.84)
    assert summary["top_category"] == "Bills"

    breakdown = db_module.get_category_breakdown(demo_id)
    assert breakdown == db_module.get_category_breakdown(demo_id, None, None)
    assert [(row["category"], row["pct"]) for row in breakdown] == ALL_PCTS

    recent = db_module.get_recent_expenses(demo_id)
    assert [dict(r) for r in recent] == [
        dict(r) for r in db_module.get_recent_expenses(demo_id, 10, None, None)]
    dates = [row["date"] for row in recent]
    assert len(dates) == 8
    assert dates == sorted(dates, reverse=True)
    # Positional limit still works.
    assert len(db_module.get_recent_expenses(demo_id, 3)) == 3


@pytest.mark.parametrize("start, end", [
    (None, None), (d(1), d(10)), (d(23), None), (None, d(4)), (d(8), d(8)),
    (d(2), d(20)), (d(11), d(27)),
])
def test_pct_sums_to_100_for_non_empty_range(app, demo_id, start, end):
    breakdown = db_module.get_category_breakdown(demo_id, start_date=start,
                                                 end_date=end)
    assert breakdown
    assert sum(row["pct"] for row in breakdown) == 100


def test_second_user_expenses_never_leak_into_range(app, demo_id):
    other_id = db_module.create_user(OTHER["name"], OTHER["email"],
                                     OTHER["password"])
    _add_expense(other_id, 999.00, "Shopping", d(5), "Other user's TV")
    _add_expense(other_id, 1.00, "Food", d(1), "Other user's snack")

    summary = db_module.get_expense_summary(demo_id, start_date=d(1),
                                            end_date=d(10))
    assert summary["expense_count"] == 3
    assert summary["total_spent"] == pytest.approx(137.70)
    assert summary["top_category"] == "Bills"
    breakdown = db_module.get_category_breakdown(demo_id, start_date=d(1),
                                                 end_date=d(10))
    assert [(r["category"], r["pct"]) for r in breakdown] == [
        ("Bills", 62), ("Transport", 29), ("Food", 9)]
    recent = db_module.get_recent_expenses(demo_id, start_date=d(1),
                                           end_date=d(10))
    assert all("Other user" not in (r["description"] or "") for r in recent)
    assert len(recent) == 3

    other_summary = db_module.get_expense_summary(other_id, start_date=d(1),
                                                  end_date=d(10))
    assert other_summary["expense_count"] == 2
    assert other_summary["total_spent"] == pytest.approx(1000.00)


def test_recent_limit_still_applies_inside_range(app, demo_id):
    for day in range(1, 13):
        _add_expense(demo_id, 1.0, "Food", "2099-01-%02d" % day, f"Snack {day}")
    _add_expense(demo_id, 1.0, "Food", "2099-02-01", "Outside range")

    recent = db_module.get_recent_expenses(demo_id, start_date="2099-01-01",
                                           end_date="2099-01-31")
    assert len(recent) == 10
    assert [r["date"] for r in recent] == [
        "2099-01-%02d" % day for day in range(12, 2, -1)]
    assert len(db_module.get_recent_expenses(
        demo_id, limit=5, start_date="2099-01-01", end_date="2099-01-31")) == 5


# --------------------------------------------------------------------------- #
# Route: filtered views                                                       #
# --------------------------------------------------------------------------- #

def test_filtered_page_shows_range_values(client):
    post_login(client)
    html = profile_html(client, {"start": d(1), "end": d(10)})
    assert stat_values(html) == ["₹137.70", "3", "Bills"]
    assert category_pcts(html) == [("Bills", "62"), ("Transport", "29"),
                                   ("Food", "9")]
    assert (f'<p class="profile-range-label">Showing {label(d(1))} – '
            f'{label(d(10))}</p>') in html
    assert len(table_rows(html)) == 3
    dates = re.findall(r'<time datetime="(\d{4}-\d{2}-\d{2})">', html)
    assert dates == [d(8), d(4), d(1)]
    assert "₹281.84" not in html
    assert input_value(html, "start") == d(1)
    assert input_value(html, "end") == d(10)
    assert has_clear_link(html)
    assert active_presets(html) == []
    assert 'role="alert"' not in html


def test_start_only_gives_open_ended_range(client):
    post_login(client)
    html = profile_html(client, {"start": d(23)})
    assert stat_values(html) == ["₹42.40", "2", "Food"]
    assert category_pcts(html) == [("Food", "76"), ("Other", "24")]
    assert (f'<p class="profile-range-label">Showing from {label(d(23))}</p>'
            in html)
    assert len(table_rows(html)) == 2
    assert input_value(html, "start") == d(23)
    assert input_value(html, "end") == ""


def test_end_only_gives_open_ended_range(client):
    post_login(client)
    html = profile_html(client, {"end": d(4)})
    assert stat_values(html) == ["₹52.50", "2", "Transport"]
    assert category_pcts(html) == [("Transport", "76"), ("Food", "24")]
    assert (f'<p class="profile-range-label">Showing up to {label(d(4))}</p>'
            in html)
    assert len(table_rows(html)) == 2
    assert input_value(html, "start") == ""
    assert input_value(html, "end") == d(4)


def test_default_page_is_unfiltered_with_all_time_active(client):
    post_login(client)
    html = profile_html(client)
    assert stat_values(html) == ["₹281.84", "8", "Bills"]
    found = presets(html)
    assert list(found) == PRESET_LABELS
    assert active_presets(html) == ["All time"]
    assert found["All time"][0] == "/profile"
    assert found["All time"][2] is True
    assert all(not found[name][2] for name in PRESET_LABELS[:3])
    assert "profile-range-label" not in html
    assert not has_clear_link(html)
    assert 'role="alert"' not in html
    assert input_value(html, "start") == ""
    assert input_value(html, "end") == ""
    assert len(table_rows(html)) == 8
    pcts = [int(p) for _, p in category_pcts(html)]
    assert len(pcts) == 7 and sum(pcts) == 100


def test_filter_form_is_get_form_to_profile(client):
    post_login(client)
    html = profile_html(client)
    form = re.search(r'<form\b[^>]*class="profile-filter-form"[^>]*>', html)
    assert form
    assert 'method="get"' in form.group(0)
    assert 'action="/profile"' in form.group(0)
    assert re.search(r'<input\b[^>]*type="date"[^>]*name="start"', html)
    assert re.search(r'<input\b[^>]*type="date"[^>]*name="end"', html)
    assert "Apply" in html


def test_this_month_preset_link_activates_this_month(client):
    post_login(client)
    href = unescape(presets(profile_html(client))["This month"][0])
    assert href.startswith("/profile?")
    assert f"start={FIRST_OF_MONTH.isoformat()}" in href
    assert f"end={THIS_MONTH_END.isoformat()}" in href

    html = profile_html(client, {"start": FIRST_OF_MONTH.isoformat(),
                                 "end": THIS_MONTH_END.isoformat()})
    assert stat_values(html) == ["₹281.84", "8", "Bills"]
    assert active_presets(html) == ["This month"]
    assert presets(html)["This month"][2] is True
    assert presets(html)["All time"][2] is False
    assert len(table_rows(html)) == 8
    assert has_clear_link(html)
    # Following the actual link from the page gives the same view.
    followed = client.get(href).get_data(as_text=True)
    assert active_presets(followed) == ["This month"]


def test_preset_hrefs_escape_ampersand(client):
    post_login(client)
    html = profile_html(client)
    for name in ("This month", "Last month", "This year"):
        href = presets(html)[name][0]
        assert "&amp;" in href
        assert re.search(r"&(?!amp;)", href) is None


def test_blank_query_values_are_treated_as_unfiltered(client):
    post_login(client)
    html = profile_html(client, {"start": "", "end": ""})
    assert stat_values(html) == ["₹281.84", "8", "Bills"]
    assert active_presets(html) == ["All time"]
    assert "profile-range-label" not in html
    assert 'role="alert"' not in html
    assert not has_clear_link(html)


def test_filtered_url_reloads_to_same_view(client):
    post_login(client)
    first = profile_html(client, {"start": d(1), "end": d(10)})
    second = profile_html(client, {"start": d(1), "end": d(10)})
    assert first == second


# --------------------------------------------------------------------------- #
# Route: bad input                                                            #
# --------------------------------------------------------------------------- #

def test_garbage_start_shows_unfiltered_page_with_format_error(client):
    post_login(client)
    response = client.get("/profile", query_string={"start": "garbage"})
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert stat_values(html) == ["₹281.84", "8", "Bills"]
    assert (f'<p class="profile-filter-error" role="alert">{FORMAT_ERROR}</p>'
            in html)
    assert active_presets(html) == ["All time"]
    assert "profile-range-label" not in html
    assert input_value(html, "start") == "garbage"
    assert len(table_rows(html)) == 8


@pytest.mark.parametrize("query", [
    {"start": "abc"},
    {"end": "2026-13-01"},
    {"start": "20261201"},
    {"start": d(1), "end": "nope"},
])
def test_malformed_dates_never_error_page(client, query):
    post_login(client)
    response = client.get("/profile", query_string=query)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert FORMAT_ERROR in html
    assert stat_values(html) == ["₹281.84", "8", "Bills"]


def test_bad_end_keeps_both_typed_values(client):
    post_login(client)
    html = profile_html(client, {"start": d(1), "end": "nope"})
    assert input_value(html, "start") == d(1)
    assert input_value(html, "end") == "nope"
    assert stat_values(html) == ["₹281.84", "8", "Bills"]


def test_reversed_range_shows_unfiltered_page_with_order_error(client):
    post_login(client)
    response = client.get("/profile",
                          query_string={"start": d(20), "end": d(1)})
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert stat_values(html) == ["₹281.84", "8", "Bills"]
    assert (f'<p class="profile-filter-error" role="alert">{ORDER_ERROR}</p>'
            in html)
    assert input_value(html, "start") == d(20)
    assert input_value(html, "end") == d(1)
    assert active_presets(html) == ["All time"]
    assert "profile-range-label" not in html
    assert not has_clear_link(html)
    assert len(table_rows(html)) == 8


def test_script_in_start_is_escaped(client):
    post_login(client)
    payload = "<script>alert(1)</script>"
    html = profile_html(client, {"start": payload})
    assert payload not in html
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert FORMAT_ERROR in html


def test_quote_in_start_cannot_break_out_of_value_attribute(client):
    post_login(client)
    html = profile_html(client, {"start": '" autofocus onfocus="x'})
    assert 'onfocus="x' not in html
    assert "&#34;" in html or "&quot;" in html


# --------------------------------------------------------------------------- #
# Route: empty states                                                         #
# --------------------------------------------------------------------------- #

def test_last_month_shows_empty_period_card(client):
    post_login(client)
    html = profile_html(client, {"start": LAST_MONTH_START.isoformat(),
                                 "end": LAST_MONTH_END.isoformat()})
    assert stat_values(html) == ["₹0.00", "0", "—"]
    assert "No expenses in this period" in html
    assert re.search(r'<a href="/profile"[^>]*>Clear filter</a>', html)
    assert "No expenses yet" not in html
    assert "Spending by category" not in html
    assert "<table" not in html
    assert active_presets(html) == ["Last month"]
    assert (f'<p class="profile-range-label">Showing '
            f'{label(LAST_MONTH_START.isoformat())} – '
            f'{label(LAST_MONTH_END.isoformat())}</p>') in html


def test_clear_filter_link_returns_unfiltered_dashboard(client):
    post_login(client)
    html = profile_html(client, {"start": LAST_MONTH_START.isoformat(),
                                 "end": LAST_MONTH_END.isoformat()})
    href = re.search(r'<a href="([^"]*)"[^>]*>Clear filter</a>', html).group(1)
    assert href == "/profile"
    response = client.get(unescape(href))
    assert response.status_code == 200
    cleared = response.get_data(as_text=True)
    assert stat_values(cleared) == ["₹281.84", "8", "Bills"]
    assert active_presets(cleared) == ["All time"]


def test_new_user_without_filter_still_sees_no_expenses_yet(client):
    sign_in_new_user(client)
    html = profile_html(client)
    assert "No expenses yet" in html
    assert "No expenses in this period" not in html
    assert stat_values(html) == ["₹0.00", "0", "—"]


def test_new_user_with_filter_sees_empty_period_card(client):
    sign_in_new_user(client)
    html = profile_html(client, {"start": d(1), "end": d(10)})
    assert "No expenses in this period" in html
    assert "No expenses yet" not in html


def test_route_filter_isolates_users(client, fetch_user):
    other_id = db_module.create_user(OTHER["name"], OTHER["email"],
                                     OTHER["password"])
    _add_expense(other_id, 999.00, "Shopping", d(5), "Other user's TV")
    post_login(client)
    html = profile_html(client, {"start": d(1), "end": d(10)})
    assert stat_values(html) == ["₹137.70", "3", "Bills"]
    assert "Other user" not in html
    assert "₹999.00" not in html


# --------------------------------------------------------------------------- #
# Access, markup rules, isolation                                             #
# --------------------------------------------------------------------------- #

def test_logged_out_with_query_redirects_to_login_without_query(client):
    response = client.get("/profile",
                          query_string={"start": d(1), "end": d(10)})
    assert response.status_code == 302
    location = response.headers["Location"]
    assert location.endswith("/login")
    assert "?" not in location
    assert "next" not in location


@pytest.mark.parametrize("query", [
    {"start": d(1), "end": d(10)},
    {"start": LAST_MONTH_START.isoformat(), "end": LAST_MONTH_END.isoformat()},
    {"start": "garbage"},
    {"start": d(20), "end": d(1)},
])
def test_filtered_and_error_pages_have_no_inline_styles(client, query):
    post_login(client)
    html = profile_html(client, query)
    assert not re.search(r"\sstyle=", html)
    assert "<style" not in html


def test_real_database_is_untouched(client, real_db_state):
    post_login(client)
    client.get("/profile", query_string={"start": d(1), "end": d(10)})
    client.get("/profile", query_string={"start": "garbage"})
    _, unchanged = real_db_state
    assert unchanged()
