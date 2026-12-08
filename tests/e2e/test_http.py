import os
import socket
import subprocess
import sys
import time

import httpx
import pytest

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    directory = tmp_path_factory.mktemp("http-server")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "TASKFLOW_DB": str(directory / "e2e.sqlite3"), "PYTHONPATH": "src"}
    with (directory / "server.log").open("w") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "taskflow.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            end = time.monotonic() + 15
            while time.monotonic() < end:
                try:
                    if httpx.get(base + "/health", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("HTTP server did not become ready")
            yield base
        finally:
            process.terminate()
            process.wait(timeout=5)


def provision(base, username):
    password = "Study-e2e-password!"
    assert (
        httpx.post(
            base + "/auth/register", json={"username": username, "password": password}
        ).status_code
        == 201
    )
    token = httpx.post(
        base + "/auth/login", json={"username": username, "password": password}
    ).json()["access_token"]
    return {"Authorization": "Bearer " + token}


def test_full_task_lifecycle(server):
    headers = provision(server, "e2e-owner")
    r = httpx.post(
        server + "/tasks", headers=headers, json={"title": "HTTP lifecycle", "priority": 5}
    )
    assert r.status_code == 201
    identifier = r.json()["id"]
    for version, status in [(1, "in_progress"), (2, "done")]:
        r = httpx.patch(
            server + "/tasks/" + identifier + "/status",
            headers=headers,
            json={"status": status, "version": version},
        )
        assert r.status_code == 200 and r.json()["status"] == status
    assert httpx.delete(server + "/tasks/" + identifier, headers=headers).status_code == 204


def test_cross_user_access_over_http(server):
    owner, stranger = provision(server, "e2e-user-a"), provision(server, "e2e-user-b")
    identifier = httpx.post(server + "/tasks", headers=owner, json={"title": "private"}).json()[
        "id"
    ]
    assert httpx.get(server + "/tasks/" + identifier, headers=stranger).status_code == 404


def test_health_and_schema(server):
    assert httpx.get(server + "/health").json() == {"status": "ok"}
    schema = httpx.get(server + "/openapi.json").json()
    assert "/tasks/{task_id}/status" in schema["paths"]
