"""Targets for live checks. The defaults match the Compose setup with its sample store.

sample_store.json holds the public values of compose.sample-store.yaml and the
account that tests.install_journey --sample-store creates.

Set REEVE_URL, REEVE_STORE_URL, REEVE_TEST_CREDENTIALS and
REEVE_TEST_OUTPUT_DIR before starting a harness. The credentials setting points
to a private JSON file, never a credential value. Reports and screenshots use
separate subdirectories beneath the output directory. Keep both paths ignored.
"""

import os
from pathlib import Path


def console_url(default="http://localhost:8080"):
    return os.getenv("REEVE_URL", default).rstrip("/")


def store_url():
    return os.getenv("REEVE_STORE_URL", "http://localhost:8081").rstrip("/")


def credentials_path(root):
    return Path(os.getenv("REEVE_TEST_CREDENTIALS", str(root / "tests/sample_store.json")))


def private_path(root, name):
    # Accounts and keys made during a run stay with that installation's private files.
    configured = os.getenv("REEVE_TEST_CREDENTIALS")
    return (Path(configured).parent if configured else root / ".secrets/sample-store") / name


def output_path(root, *parts):
    return Path(os.getenv("REEVE_TEST_OUTPUT_DIR", str(root / ".runtime"))).joinpath(*parts)
