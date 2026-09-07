"""Create the first administrator from the browser.

Whoever reaches a new installation first must not be able to claim it, so setup
asks for a code that only appears in the server log. The code follows from the
secret key: every copy of Reeve prints the same one, and nothing needs storing.
"""

import base64
import hashlib
import hmac

from sqlalchemy import select

from reeve.models import User


def setup_code(secret_key: str) -> str:
    mac = hmac.new(secret_key.encode(), b"reeve first administrator", hashlib.sha256).digest()
    text = base64.b32encode(mac)[:20].decode().lower()
    return "-".join(text[i : i + 5] for i in range(0, 20, 5))


def code_matches(secret_key: str, value: str) -> bool:
    # People retype this from a terminal, so spacing, case and dashes do not matter.
    entered = "".join(c for c in value.lower() if c.isalnum())
    return hmac.compare_digest(
        entered.encode(), setup_code(secret_key).replace("-", "").encode()
    )


def setup_required(session) -> bool:
    return session.scalar(select(User.id).limit(1)) is None
