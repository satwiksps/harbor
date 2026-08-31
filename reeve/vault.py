"""Encrypt secrets before they reach the database.

Each value is sealed with AES-256-GCM and bound to the record it belongs to, so a
ciphertext copied to another row does not open. The format carries a key ID, which
lets an installation change its secret key and still read older values.
"""

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VERSION = "v1"
NONCE_BYTES = 12


class VaultError(Exception):
    """A stored secret cannot be opened. The message never contains secret material."""


def _derive(secret: str) -> tuple[str, AESGCM]:
    # Sessions are signed with the same installation secret. HKDF's context keeps
    # the encryption key independent of every other use.
    key = HKDF(SHA256(), length=32, salt=None, info=b"reeve stored credentials v1").derive(
        secret.encode()
    )
    return hashlib.sha256(key).hexdigest()[:8], AESGCM(key)


class Vault:
    def __init__(self, secret: str, previous: tuple[str, ...] = ()):
        self.key_id, self._current = _derive(secret)
        self._keys = dict(_derive(value) for value in previous) | {self.key_id: self._current}

    def seal(self, value: str, owner: str) -> str:
        nonce = os.urandom(NONCE_BYTES)
        sealed = self._current.encrypt(nonce, value.encode(), owner.encode())
        return f"{VERSION}.{self.key_id}.{base64.urlsafe_b64encode(nonce + sealed).decode()}"

    def open(self, token: str, owner: str) -> str:
        try:
            version, key_id, payload = token.split(".")
            data = base64.urlsafe_b64decode(payload)
        except ValueError:
            raise VaultError("Stored secret has an unknown format") from None
        if version != VERSION:
            raise VaultError("Stored secret has an unknown format")
        key = self._keys.get(key_id)
        if key is None:
            raise VaultError("Stored secret was encrypted with a different secret key")
        try:
            return key.decrypt(data[:NONCE_BYTES], data[NONCE_BYTES:], owner.encode()).decode()
        except (InvalidTag, ValueError):
            raise VaultError("Stored secret is damaged or belongs to another record") from None

    def is_current(self, token: str) -> bool:
        return token.startswith(f"{VERSION}.{self.key_id}.")
