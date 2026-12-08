import pytest
from fastapi.testclient import TestClient

from taskflow.api import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "test.sqlite3")) as test_client:
        yield test_client


@pytest.fixture
def account(client):
    def provision(username="user-a"):
        password = "Study-only-password!"
        response = client.post("/auth/register", json={"username": username, "password": password})
        assert response.status_code == 201
        response = client.post("/auth/login", json={"username": username, "password": password})
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    return provision
