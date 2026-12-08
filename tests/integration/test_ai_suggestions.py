"""AI01-AI03: three additional edge scenarios proposed by the AI assistant.

Expected outcomes are taken from the API requirements.
"""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.ai_assisted]


def test_AI01_sql_like_title_is_data(client, account):
    headers = account()
    title = "'; DROP TABLE tasks; --"
    response = client.post("/tasks", headers=headers, json={"title": title})
    assert response.status_code == 201 and response.json()["title"] == title
    assert len(client.get("/tasks", headers=headers).json()) == 1


def test_AI02_blank_normalized_title(client, account):
    response = client.post("/tasks", headers=account(), json={"title": "   "})
    assert response.status_code == 422


def test_AI03_boolean_is_not_priority(client, account):
    response = client.post("/tasks", headers=account(), json={"title": "Valid", "priority": True})
    assert response.status_code == 422
