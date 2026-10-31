"""Tests for web dashboard HTML endpoint."""

from app.main import get_dashboard


def test_get_dashboard():
    response = get_dashboard()
    assert response.status_code == 200
    body = response.body.decode("utf-8")
    assert "ChangeRadar" in body
    assert "calculate_shipping" in body
    assert "create_order" in body
    assert "Interactive Swagger Docs" in body
