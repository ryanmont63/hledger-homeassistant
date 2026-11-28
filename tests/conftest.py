"""Shared test fixtures."""

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


def load_raw(name: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def raw_transactions() -> list[dict]:
    """hledger-web 1.52.4 /transactions for tests/fixtures/main.journal."""
    return load_raw("transactions_1_52.json")


@pytest.fixture
def raw_transactions_199() -> list[dict]:
    """The same, with 1.99.1's ptype -> preal rename applied."""
    return load_raw("transactions_1_99_synth.json")
