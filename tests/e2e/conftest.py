"""The end-to-end tests need Docker and build images: they run only with FRISCO_E2E=1."""

import os
from pathlib import Path

import pytest

E2E_DIR = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if os.environ.get("FRISCO_E2E") == "1":
        return
    skip = pytest.mark.skip(reason="end-to-end: run `make e2e` (needs Docker)")
    for item in items:  # this hook sees every collected test, not only this folder's
        if E2E_DIR in item.path.parents:
            item.add_marker(skip)
