"""Targets for live checks. The defaults match the Compose setup with its sample store.

tests.install_journey --sample-store saves the matching credentials file.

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
    return Path(os.getenv("REEVE_TEST_CREDENTIALS", str(root / ".secrets/sample-store/credentials.json")))


def private_path(root, name):
    # A deployed member/key file must stay beside that deployment's credentials.
    return credentials_path(root).parent / name


def output_path(root, *parts):
    return Path(os.getenv("REEVE_TEST_OUTPUT_DIR", str(root / ".runtime"))).joinpath(*parts)
