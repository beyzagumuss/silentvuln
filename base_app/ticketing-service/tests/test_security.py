from ticketing.security import (
    hash_password,
    hash_session_token,
    needs_rehash,
    new_session_token,
    verify_password,
)


def test_hash_roundtrip():
    encoded = hash_password("s3cret-passphrase", iterations=1_000)

    assert encoded.startswith("pbkdf2_sha256$1000$")
    assert verify_password("s3cret-passphrase", encoded)
    assert not verify_password("wrong", encoded)


def test_same_password_gets_different_salts():
    assert hash_password("same", iterations=1_000) != hash_password("same", iterations=1_000)


def test_malformed_hash_is_rejected():
    assert not verify_password("anything", "")
    assert not verify_password("anything", "md5$abc")
    assert not verify_password("anything", "bcrypt$10$abc$def")


def test_needs_rehash_on_iteration_change():
    encoded = hash_password("pw", iterations=1_000)

    assert not needs_rehash(encoded, iterations=1_000)
    assert needs_rehash(encoded, iterations=2_000)


def test_session_tokens_are_unique_and_hashed():
    token = new_session_token()

    assert token != new_session_token()
    assert len(hash_session_token(token)) == 64
    assert hash_session_token(token) != token
