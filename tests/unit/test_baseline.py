"""B01: baseline scenario, prepared with AI assistance."""

import pytest

from taskflow.domain import hash_password, new_salt, password_matches, token_digest

pytestmark = [pytest.mark.unit, pytest.mark.baseline]


def test_B01_credential_hashes():
    salt = new_salt()
    digest = hash_password("Study-password!", salt)
    assert len(salt) == 32 and len(digest) == 64
    assert password_matches("Study-password!", salt, digest)
    assert not password_matches("wrong-password", salt, digest)
    assert hash_password("Study-password!", new_salt()) != digest
    assert len(token_digest("test-token")) == 64
    assert token_digest("token-a") != token_digest("token-b")
