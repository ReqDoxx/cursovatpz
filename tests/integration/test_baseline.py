"""B02-B09: eight core API scenarios, prepared with AI assistance."""

import time

import pytest

from taskflow.domain import token_digest

pytestmark = [pytest.mark.integration, pytest.mark.baseline]


def task(client, headers, **overrides):
    return client.post("/tasks", headers=headers, json={"title": "Test task", **overrides})


def test_B02_registration_and_uniqueness(client):
    payload = {"username": "user-a", "password": "Study-password!"}
    response = client.post("/auth/register", json=payload)
    assert response.status_code == 201
    assert set(response.json()) == {"id", "username"}
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT password_hash FROM users").fetchone()[0] != payload["password"]
    assert client.post("/auth/register", json=payload).status_code == 409
    assert (
        client.post("/auth/register", json={"username": "ab", "password": "short"}).status_code
        == 422
    )


def test_B03_invalid_login(client, account):
    account()
    assert (
        client.post("/auth/login", json={"username": "user-a", "password": "wrong"}).status_code
        == 401
    )
    assert (
        client.post("/auth/login", json={"username": "absent", "password": "wrong"}).status_code
        == 401
    )


def test_B04_session_access(client, account):
    assert client.get("/tasks").status_code == 401
    assert client.get("/tasks", headers={"Authorization": "Bearer invalid"}).status_code == 401
    headers = account()
    assert client.get("/tasks", headers=headers).status_code == 200
    digest = token_digest(headers["Authorization"].split()[1])
    with client.app.state.store.connect() as db:
        db.execute("UPDATE sessions SET expires_at=? WHERE token_hash=?", (time.time() - 1, digest))
    assert client.get("/tasks", headers=headers).status_code == 401


def test_B05_logout(client, account):
    headers = account()
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/tasks", headers=headers).status_code == 401


def test_B06_create_and_read_task(client, account):
    headers = account()
    response = task(client, headers, title="  Prepare demo  ")
    assert response.status_code == 201
    record = response.json()
    assert record["title"] == "Prepare demo" and record["priority"] == 3
    assert record["status"] == "new" and record["version"] == 1
    assert client.get("/tasks/" + record["id"], headers=headers).json() == record
    assert client.get("/tasks", headers=headers).json() == [record]


def test_B07_owner_isolation(client, account):
    owner, stranger = account("owner-a"), account("owner-b")
    identifier = task(client, owner).json()["id"]
    assert client.get("/tasks", headers=stranger).json() == []
    assert client.get("/tasks/" + identifier, headers=stranger).status_code == 404
    assert (
        client.patch(
            "/tasks/" + identifier + "/status",
            headers=stranger,
            json={"status": "in_progress", "version": 1},
        ).status_code
        == 404
    )
    assert client.delete("/tasks/" + identifier, headers=stranger).status_code == 404
    assert client.get("/tasks/" + identifier, headers=owner).status_code == 200


def test_B08_transitions_and_stale_version(client, account):
    headers = account()
    url = "/tasks/" + task(client, headers).json()["id"] + "/status"
    assert (
        client.patch(url, headers=headers, json={"status": "done", "version": 1}).status_code == 409
    )
    first = client.patch(url, headers=headers, json={"status": "in_progress", "version": 1})
    assert first.status_code == 200 and first.json()["version"] == 2
    assert (
        client.patch(url, headers=headers, json={"status": "done", "version": 1}).status_code == 409
    )
    second = client.patch(url, headers=headers, json={"status": "done", "version": 2})
    assert second.status_code == 200 and second.json()["version"] == 3
    assert (
        client.patch(url, headers=headers, json={"status": "new", "version": 3}).status_code == 409
    )


def test_B09_delete_task(client, account):
    headers = account()
    identifier = task(client, headers).json()["id"]
    assert client.delete("/tasks/" + identifier, headers=headers).status_code == 204
    assert client.get("/tasks/" + identifier, headers=headers).status_code == 404
    assert client.delete("/tasks/" + identifier, headers=headers).status_code == 404
