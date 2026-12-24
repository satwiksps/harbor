import base64

import pytest

from reeve.vault import Vault, VaultError

SECRET = "synthetic-installation-secret-value-one"
OTHER = "synthetic-installation-secret-value-two"


def test_sealed_value_opens_only_for_its_owner():
    vault = Vault(SECRET)
    sealed = vault.seal("store-token", "connection:a")
    assert "store-token" not in sealed
    assert vault.open(sealed, "connection:a") == "store-token"
    with pytest.raises(VaultError, match="another record"):
        vault.open(sealed, "connection:b")


def test_equal_values_do_not_produce_equal_ciphertexts():
    vault = Vault(SECRET)
    assert vault.seal("same", "a") != vault.seal("same", "a")


def test_changed_ciphertext_is_rejected():
    vault = Vault(SECRET)
    version, key_id, payload = vault.seal("store-token", "a").split(".")
    data = bytearray(base64.urlsafe_b64decode(payload))
    data[-1] ^= 1
    changed = base64.urlsafe_b64encode(bytes(data)).decode()
    with pytest.raises(VaultError, match="damaged"):
        vault.open(f"{version}.{key_id}.{changed}", "a")


@pytest.mark.parametrize("token", ["", "plain-token", "v1.only", "v2.abcd1234.AAAA", "v1.x.!"])
def test_unknown_formats_fail_without_echoing_the_value(token):
    with pytest.raises(VaultError) as error:
        Vault(SECRET).open(token, "a")
    assert not token or token not in str(error.value)


def test_previous_key_reads_old_values_but_seals_with_the_new_key():
    old = Vault(SECRET).seal("store-token", "a")
    with pytest.raises(VaultError, match="different secret key"):
        Vault(OTHER).open(old, "a")
    rotated = Vault(OTHER, previous=(SECRET,))
    assert rotated.open(old, "a") == "store-token"
    assert not rotated.is_current(old)
    renewed = rotated.seal(rotated.open(old, "a"), "a")
    assert rotated.is_current(renewed)
    assert Vault(OTHER).open(renewed, "a") == "store-token"
