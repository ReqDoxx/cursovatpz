"""HTTP adapter with opaque bearer sessions and owner-scoped task access."""

import secrets
import sqlite3
import time
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from taskflow.domain import (
    hash_password,
    new_salt,
    normalize_title,
    password_matches,
    token_digest,
    transition_allowed,
    validate_priority,
)
from taskflow.store import Store


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[A-Za-z0-9_-]{3,32}$")
    password: str = Field(min_length=12, max_length=72)


class Login(BaseModel):
    username: str
    password: str


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    priority: StrictInt = 3


class StatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    version: Annotated[int, Field(ge=1)]


def create_app(database: Path) -> FastAPI:
    app = FastAPI(title="TaskFlow API", version="1.0.0")
    store = Store(database)
    app.state.store = store
    bearer = HTTPBearer(auto_error=False)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials is None:
            raise HTTPException(401, "authentication required")
        with store.connect() as connection:
            session = connection.execute(
                "SELECT user_id FROM sessions WHERE token_hash=? AND expires_at>?",
                (token_digest(credentials.credentials), time.time()),
            ).fetchone()
        if session is None:
            raise HTTPException(401, "invalid or expired session")
        return session["user_id"]

    def owned_task(connection, task_id: str, user_id: str):
        task = connection.execute(
            "SELECT * FROM tasks WHERE id=? AND owner_id=?", (task_id, user_id)
        ).fetchone()
        if task is None:
            raise HTTPException(404, "task not found")
        return dict(task)

    @app.get("/health")
    def health():
        with store.connect() as connection:
            connection.execute("SELECT 1")
        return {"status": "ok"}

    @app.post("/auth/register", status_code=201)
    def register(data: Registration):
        user_id, salt = str(uuid4()), new_salt()
        try:
            with store.connect() as connection:
                connection.execute(
                    "INSERT INTO users VALUES(?,?,?,?)",
                    (user_id, data.username, hash_password(data.password, salt), salt),
                )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "username already exists") from exc
        return {"id": user_id, "username": data.username}

    @app.post("/auth/login")
    def login(data: Login):
        with store.connect() as connection:
            user = connection.execute(
                "SELECT * FROM users WHERE username=?", (data.username,)
            ).fetchone()
            if user is None or not password_matches(
                data.password, user["salt"], user["password_hash"]
            ):
                raise HTTPException(401, "invalid credentials")
            token = secrets.token_urlsafe(32)
            connection.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (token_digest(token), user["id"], time.time() + 3600),
            )
        # The public bearer scheme label is not an authentication secret.
        return {
            "access_token": token,
            "token_type": "bearer",  # nosec B105
            "expires_in": 3600,
        }

    @app.post("/auth/logout", status_code=204)
    def logout(
        user_id: str = Depends(current_user),
        credentials: HTTPAuthorizationCredentials = Depends(bearer),
    ):
        with store.connect() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash=? AND user_id=?",
                (token_digest(credentials.credentials), user_id),
            )
        return Response(status_code=204)

    @app.post("/tasks", status_code=201)
    def create_task(data: TaskInput, user_id: str = Depends(current_user)):
        try:
            title, priority = normalize_title(data.title), validate_priority(data.priority)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        task_id = str(uuid4())
        with store.connect() as connection:
            connection.execute(
                "INSERT INTO tasks(id,owner_id,title,priority,status) VALUES(?,?,?,?,?)",
                (task_id, user_id, title, priority, "new"),
            )
            return owned_task(connection, task_id, user_id)

    @app.get("/tasks")
    def list_tasks(user_id: str = Depends(current_user)):
        with store.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM tasks WHERE owner_id=? ORDER BY id", (user_id,)
                ).fetchall()
            ]

    @app.get("/tasks/{task_id}")
    def get_task(task_id: str, user_id: str = Depends(current_user)):
        with store.connect() as connection:
            return owned_task(connection, task_id, user_id)

    @app.patch("/tasks/{task_id}/status")
    def update_status(task_id: str, data: StatusInput, user_id: str = Depends(current_user)):
        with store.connect() as connection:
            task = owned_task(connection, task_id, user_id)
            if not transition_allowed(task["status"], data.status):
                raise HTTPException(409, "invalid status transition")
            updated = connection.execute(
                "UPDATE tasks SET status=?,version=version+1 WHERE id=? AND owner_id=? AND version=?",
                (data.status, task_id, user_id, data.version),
            )
            if updated.rowcount != 1:
                raise HTTPException(409, "version conflict")
            return owned_task(connection, task_id, user_id)

    @app.delete("/tasks/{task_id}", status_code=204)
    def delete_task(task_id: str, user_id: str = Depends(current_user)):
        with store.connect() as connection:
            owned_task(connection, task_id, user_id)
            connection.execute("DELETE FROM tasks WHERE id=? AND owner_id=?", (task_id, user_id))
        return Response(status_code=204)

    return app
