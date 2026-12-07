import re
from contextlib import closing

import database.db as db_module

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
OTHER = {"name": "Asha Rao", "email": "asha@example.com", "password": "secret123"}


def post_login(client, email=DEMO["email"], password=DEMO["password"]):
    return client.post("/login", data={"email": email, "password": password})


def sign_in_new_user(client, **user):
    user = {**OTHER, **user}
    user_id = db_module.create_user(user["name"], user["email"], user["password"])
    post_login(client, user["email"], user["password"])
    return user_id


def profile_html(client, **kwargs):
    response = client.get("/profile", **kwargs)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def table_rows(html):
    tbody = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    return re.findall(r"<tr>", tbody.group(1)) if tbody else []


# --------------------------------------------------------------------------- #
# Access                                                                      #
# --------------------------------------------------------------------------- #

def test_signed_out_redirects_to_login(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_login_lands_on_profile(client):
    response = post_login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")


def test_after_logout_profile_redirects_again(client):
    post_login(client)
    client.get("/logout")
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


# --------------------------------------------------------------------------- #
# Demo user content                                                           #
# --------------------------------------------------------------------------- #

def test_header_shows_account_details(client):
    post_login(client)
    html = profile_html(client)
    assert ">DU<" in html
    assert "Demo User" in html
    assert "demo@spendly.com" in html
    assert re.search(r"Member since [A-Z][a-z]+ \d{4}", html)


def test_summary_shows_seeded_totals(client):
    post_login(client)
    html = profile_html(client)
    assert "₹281.84" in html
    assert re.search(r'profile-stat-value">8<', html)
    assert re.search(r'profile-stat-value">Bills<', html)
    assert "₹85.20" in html


def category_section(html):
    return html.split("Spending by category", 1)[1].split("Recent expenses", 1)[0]


def category_rows(html):
    rows = re.findall(r'<li class="profile-category">(.*?)</li>',
                      category_section(html), re.S)
    return {re.search(r'profile-category-name">([^<]+)<', row).group(1): row
            for row in rows}


def test_categories_sorted_with_whole_percentages(client):
    post_login(client)
    html = profile_html(client)
    section = category_section(html)
    names = re.findall(r'profile-category-name">([^<]+)<', section)
    assert names == ["Bills", "Shopping", "Food", "Transport",
                     "Health", "Entertainment", "Other"]
    # Shares of the 281.84 total are 30.23, 21.56, 15.93, 14.19, 8.87, 5.67
    # and 3.55. Plain rounding gives 30+22+16+14+9+6+4 = 101, so the shares
    # use largest-remainder rounding: floor each, then hand the 4 leftover
    # points to the largest remainders (Food, Health, Entertainment,
    # Shopping) — Other stays at 3 and the total is exactly 100.
    expected = ["30", "22", "16", "14", "9", "6", "3"]
    values = re.findall(r'<meter\b[^>]*\bvalue="(\d+)"', section)
    assert values == expected
    pcts = re.findall(r'profile-category-pct">(\d+)%<', section)
    assert pcts == expected
    assert sum(map(int, pcts)) == 100
    assert section.count("<meter") == 7
    assert "profile-bar-fill" not in section


def test_category_rows_show_amount_and_count(client):
    post_login(client)
    html = profile_html(client)
    assert "₹85.20" in category_section(html)
    rows = category_rows(html)
    assert 'profile-category-amount">₹85.20<' in rows["Bills"]
    assert 'profile-category-count">2 expenses<' in rows["Food"]
    assert 'profile-category-count">1 expense<' in rows["Bills"]


def test_recent_expenses_newest_first(client):
    post_login(client)
    html = profile_html(client)
    dates = re.findall(r'<time datetime="(\d{4}-\d{2}-\d{2})">', html)
    assert len(dates) == 8
    assert dates == sorted(dates, reverse=True)
    amounts = re.findall(r'profile-num">₹([^<]+)<', html)
    assert len(amounts) == 8
    assert all(re.fullmatch(r"\d+\.\d{2}", a) for a in amounts)


def test_recent_expenses_capped_at_ten(client, fetch_user):
    user_id = fetch_user(DEMO["email"])["id"]
    with closing(db_module.get_db()) as conn, conn:
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            [(user_id, 1.0, "Food", "2099-01-%02d" % day, f"Snack {day}")
             for day in range(1, 13)],
        )
    post_login(client)
    html = profile_html(client)
    assert len(table_rows(html)) == 10
    assert "Snack 12" in html
    assert "Snack 2<" not in html


def test_missing_description_shows_dash(client, fetch_user):
    user_id = fetch_user(DEMO["email"])["id"]
    with closing(db_module.get_db()) as conn, conn:
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date)"
            " VALUES (?, ?, ?, ?)",
            (user_id, 5.0, "Other", "2099-01-01"),
        )
    post_login(client)
    html = profile_html(client)
    assert 'profile-desc">—<' in html


# --------------------------------------------------------------------------- #
# Empty state and isolation                                                   #
# --------------------------------------------------------------------------- #

def test_new_user_sees_empty_state(client):
    sign_in_new_user(client)
    html = profile_html(client)
    assert "₹0.00" in html
    assert "No expenses yet" in html
    assert re.search(r'profile-stat-value">0<', html)
    assert re.search(r'profile-stat-value">—<', html)
    assert "Spending by category" not in html
    assert "<table" not in html


def test_users_only_see_their_own_expenses(client):
    sign_in_new_user(client)
    html = profile_html(client)
    assert "Asha Rao" in html
    for text in ("Electricity bill", "Demo User", "demo@spendly.com", "₹281.84"):
        assert text not in html


def test_single_word_name_gives_one_initial(client):
    sign_in_new_user(client, name="Cher", email="cher@example.com")
    html = profile_html(client)
    assert 'aria-hidden="true">C<' in html


def test_user_input_is_escaped(client):
    sign_in_new_user(client, name="<b>Eve</b>", email="eve@example.com")
    html = profile_html(client)
    assert "<b>Eve</b>" not in html
    assert "&lt;b&gt;Eve&lt;/b&gt;" in html


def test_password_hash_never_rendered(client, fetch_user):
    post_login(client)
    html = profile_html(client)
    stored_hash = fetch_user(DEMO["email"])["password_hash"]
    assert stored_hash not in html
    assert "password_hash" not in html


# --------------------------------------------------------------------------- #
# Links and layout                                                            #
# --------------------------------------------------------------------------- #

def test_links_use_url_for(client):
    post_login(client)
    html = profile_html(client, environ_overrides={"SCRIPT_NAME": "/spendly"})
    assert 'href="/spendly/static/css/profile.css"' in html
    assert 'href="/spendly/expenses/add"' in html
    assert 'href="/spendly/profile" class="nav-user" aria-current="page"' in html


def test_navbar_links_to_profile_on_other_pages(client):
    post_login(client)
    html = client.get("/").get_data(as_text=True)
    assert 'href="/profile" class="nav-user">Demo User<' in html


def test_page_has_no_inline_style_block(client):
    post_login(client)
    assert "<style" not in profile_html(client)


def test_page_has_no_style_attribute(client):
    post_login(client)
    assert not re.search(r'\sstyle=', profile_html(client))


def test_profile_css_has_no_hex_colours():
    css_path = db_module.Path(__file__).resolve().parents[1] / "static/css/profile.css"
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css_path.read_text(encoding="utf-8"))


def test_real_database_is_untouched(client, real_db_state):
    post_login(client)
    client.get("/profile")
    _, unchanged = real_db_state
    assert unchanged()
