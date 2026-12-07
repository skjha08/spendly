import random
from contextlib import closing

import pytest

import database.db as db_module

SEED_TOTALS = [85.20, 60.75, 44.90, 40.00, 25.00, 15.99, 10.00]
SEED_CATEGORIES = [
    "Bills", "Shopping", "Food", "Transport", "Health", "Entertainment", "Other",
]
SEED_PCTS = [30, 22, 16, 14, 9, 6, 3]
SEED_COUNTS = [1, 1, 2, 1, 1, 1, 1]


def _add_expense(user_id, amount, category, day="2026-01-15"):
    with closing(db_module.get_db()) as conn, conn:
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, day, "test"),
        )


def _demo_user_id():
    return db_module.get_user_by_email("demo@spendly.com")["id"]


# --- _whole_percentages: fixed cases -------------------------------------


@pytest.mark.parametrize(
    "amounts, expected",
    [
        (SEED_TOTALS, SEED_PCTS),
        ([], []),
        ([50.0], [100]),
        ([1, 1, 1], [34, 33, 33]),
        ([0, 0], [0, 0]),
        ([0.1, 0.2], [33, 67]),
    ],
)
def test_whole_percentages_known_cases(amounts, expected):
    assert db_module._whole_percentages(amounts) == expected


# --- _whole_percentages: property test -----------------------------------


def _property_cases():
    rng = random.Random(0)
    cases = [
        [round(rng.uniform(0.01, 1000), 2) for _ in range(rng.randint(1, 12))]
        for _ in range(200)
    ]
    cases += [[0.01] * 7, [33.33, 33.33, 33.34], [1e6, 0.01]]
    return cases


def test_whole_percentages_properties():
    for amounts in _property_cases():
        result = db_module._whole_percentages(amounts)
        assert len(result) == len(amounts), amounts
        assert sum(result) == 100, amounts
        assert all(isinstance(value, int) for value in result), amounts

        paise = [round(amount * 100) for amount in amounts]
        total = sum(paise)
        for p, value in zip(paise, result):
            floor = (p * 100) // total  # floor of the exact share p*100/total
            assert value in (floor, floor + 1), (amounts, result)


# --- get_category_breakdown against the database --------------------------


def test_breakdown_for_seeded_demo_user(app):
    breakdown = db_module.get_category_breakdown(_demo_user_id())

    assert len(breakdown) == 7
    for row in breakdown:
        assert set(row) == {"category", "total", "count", "pct"}
    assert [row["category"] for row in breakdown] == SEED_CATEGORIES
    assert [row["pct"] for row in breakdown] == SEED_PCTS
    assert sum(row["pct"] for row in breakdown) == 100
    assert [row["total"] for row in breakdown] == pytest.approx(SEED_TOTALS)
    assert [row["count"] for row in breakdown] == SEED_COUNTS


def test_breakdown_for_user_without_expenses_is_empty(app):
    user_id = db_module.create_user("Empty User", "empty@spendly.com", "secret123")
    assert db_module.get_category_breakdown(user_id) == []


def test_breakdown_single_expense_is_100_percent(app):
    user_id = db_module.create_user("Solo User", "solo@spendly.com", "secret123")
    _add_expense(user_id, 42.42, "Food")

    breakdown = db_module.get_category_breakdown(user_id)

    assert len(breakdown) == 1
    assert breakdown[0]["category"] == "Food"
    assert breakdown[0]["count"] == 1
    assert breakdown[0]["pct"] == 100
    assert breakdown[0]["total"] == pytest.approx(42.42)


def test_breakdown_is_scoped_to_each_user(app):
    other_id = db_module.create_user("Other User", "other@spendly.com", "secret123")
    _add_expense(other_id, 99.99, "Travel")
    _add_expense(other_id, 5.00, "Food")

    other = db_module.get_category_breakdown(other_id)
    assert {row["category"] for row in other} == {"Travel", "Food"}
    food = next(row for row in other if row["category"] == "Food")
    assert food["total"] == pytest.approx(5.00)
    assert sum(row["pct"] for row in other) == 100

    demo = db_module.get_category_breakdown(_demo_user_id())
    assert len(demo) == 7
    assert "Travel" not in {row["category"] for row in demo}
