"""Sign-up is switched off on the hosted demo, where data is temporary."""

import pytest


@pytest.mark.parametrize("method", ["get", "post"])
def test_demo_mode_creates_no_account(
    app, client, user_count, monkeypatch, method
):
    monkeypatch.setitem(app.config, "DEMO_MODE", True)
    before = user_count()
    response = getattr(client, method)(
        "/register",
        data={"name": "A", "email": "a@example.com", "password": "secret123"},
    )
    assert "Sign-up is off in this demo" in response.get_data(as_text=True)
    assert user_count() == before


def test_demo_mode_is_off_locally(app):
    assert app.config["DEMO_MODE"] is False
