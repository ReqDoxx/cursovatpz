import time

import pytest

from taskflow.domain import token_digest

pytestmark = pytest.mark.integration


def task(client, headers, **overrides):
    return client.post(
        "/tasks", headers=headers, json={"title": "Test task", "priority": 3, **overrides}
    )


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_register_does_not_expose_credentials(client):
    r = client.post("/auth/register", json={"username": "user-a", "password": "Study-password!"})
    assert r.status_code == 201
    assert set(r.json()) == {"id", "username"}
    with client.app.state.store.connect() as db:
        user = db.execute("SELECT * FROM users").fetchone()
        assert user["password_hash"] != "Study-password!"


def test_duplicate_registration(client, account):
    account()
    assert (
        client.post(
            "/auth/register", json={"username": "user-a", "password": "Study-password!"}
        ).status_code
        == 409
    )


@pytest.mark.parametrize(
    "data",
    [
        {"username": "ab", "password": "Study-password!"},
        {"username": "bad name", "password": "Study-password!"},
        {"username": "valid-user", "password": "short"},
        {"username": "valid-user", "password": "Study-password!", "role": "admin"},
    ],
)
def test_invalid_registration(client, data):
    assert client.post("/auth/register", json=data).status_code == 422


@pytest.mark.parametrize(
    "username,password", [("user-a", "wrong"), ("absent", "wrong"), ("' OR 1=1 --", "wrong")]
)
def test_login_rejected(client, account, username, password):
    account()
    assert (
        client.post("/auth/login", json={"username": username, "password": password}).status_code
        == 401
    )


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid-test-value"}])
def test_auth_required(client, headers):
    assert client.get("/tasks", headers=headers).status_code == 401


def test_expired_session(client, account):
    headers = account()
    digest = token_digest(headers["Authorization"].split()[1])
    with client.app.state.store.connect() as db:
        db.execute("UPDATE sessions SET expires_at=? WHERE token_hash=?", (time.time() - 1, digest))
    assert client.get("/tasks", headers=headers).status_code == 401


def test_logout_revokes_session(client, account):
    headers = account()
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/tasks", headers=headers).status_code == 401


@pytest.mark.parametrize("title,priority", [("a", 1), ("x" * 120, 5), ("  normal task  ", 3)])
def test_create_task_boundaries(client, account, title, priority):
    headers = account()
    r = task(client, headers, title=title, priority=priority)
    assert r.status_code == 201
    assert r.json()["title"] == title.strip()
    assert r.json()["status"] == "new"
    assert client.get("/tasks/" + r.json()["id"], headers=headers).json()["priority"] == priority


@pytest.mark.parametrize(
    "title,priority",
    [("", 3), (" " * 4, 3), ("x" * 121, 3), ("task", 0), ("task", 6), ("task", True)],
)
def test_invalid_task(client, account, title, priority):
    assert task(client, account(), title=title, priority=priority).status_code == 422


def test_owner_isolation(client, account):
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


def test_state_machine_and_version(client, account):
    headers = account()
    identifier = task(client, headers).json()["id"]
    url = "/tasks/" + identifier + "/status"
    assert (
        client.patch(url, headers=headers, json={"status": "done", "version": 1}).status_code == 409
    )
    r = client.patch(url, headers=headers, json={"status": "in_progress", "version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert (
        client.patch(url, headers=headers, json={"status": "done", "version": 1}).status_code == 409
    )
    r = client.patch(url, headers=headers, json={"status": "done", "version": 2})
    assert r.status_code == 200 and r.json()["version"] == 3
    assert (
        client.patch(url, headers=headers, json={"status": "new", "version": 3}).status_code == 409
    )


def test_delete_and_missing(client, account):
    headers = account()
    identifier = task(client, headers).json()["id"]
    assert client.delete("/tasks/" + identifier, headers=headers).status_code == 204
    assert client.get("/tasks/" + identifier, headers=headers).status_code == 404
    assert client.delete("/tasks/" + identifier, headers=headers).status_code == 404


def test_parameterized_sql_title(client, account):
    headers = account()
    title = "'; DROP TABLE tasks; --"
    r = task(client, headers, title=title)
    assert r.status_code == 201 and r.json()["title"] == title
    assert len(client.get("/tasks", headers=headers).json()) == 1
