import pytest

from taskflow.domain import (
    hash_password,
    new_salt,
    normalize_title,
    password_matches,
    token_digest,
    transition_allowed,
    validate_priority,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("value", ["a", "x" * 120, "  task  "])
def test_title_valid(value):
    assert normalize_title(value) == value.strip()


@pytest.mark.parametrize("value", ["", "   ", "x" * 121])
def test_title_invalid(value):
    with pytest.raises(ValueError):
        normalize_title(value)


@pytest.mark.parametrize("value", [1, 3, 5])
def test_priority_valid(value):
    assert validate_priority(value) == value


@pytest.mark.parametrize("value", [0, 6, True, 1.5, "3"])
def test_priority_invalid(value):
    with pytest.raises(ValueError):
        validate_priority(value)


@pytest.mark.parametrize(
    "old,new,expected",
    [
        ("new", "in_progress", True),
        ("in_progress", "done", True),
        ("new", "done", False),
        ("done", "new", False),
        ("new", "new", False),
        ("unknown", "done", False),
    ],
)
def test_status_transition(old, new, expected):
    assert transition_allowed(old, new) is expected


def test_password_hash_and_verification():
    salt = new_salt()
    digest = hash_password("Study-password!", salt)
    assert len(salt) == 32
    assert len(digest) == 64
    assert password_matches("Study-password!", salt, digest)
    assert not password_matches("different-value", salt, digest)
    assert hash_password("Study-password!", new_salt()) != digest


def test_token_digest():
    assert len(token_digest("opaque-test-token")) == 64
    assert token_digest("token-a") != token_digest("token-b")
