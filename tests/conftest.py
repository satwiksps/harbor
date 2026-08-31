import pytest
from argon2 import PasswordHasher

from backend import security


@pytest.fixture(autouse=True, scope="session")
def light_password_hashing():
    """Production hashing uses 64 MiB and four threads, which dominated the suite's runtime.

    scripts/verify_auth_budget.py checks the real cost against the built image.
    """
    original = security.password_hasher
    security.password_hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    yield
    security.password_hasher = original
