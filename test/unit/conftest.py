"""Shared pytest fixtures for unit tests."""

from __future__ import annotations

import os
import sys
from collections.abc import Generator

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../../src")))


def pytest_configure(config: pytest.Config) -> None:
    """Register custom markers used by unit tests."""
    config.addinivalue_line(
        "markers",
        "auth_required: run test with user authentication enforcement enabled.",
    )


@pytest.fixture(autouse=True)
def disable_auth_for_legacy_tests(
    request: pytest.FixtureRequest,
) -> Generator[None, None, None]:
    """Allow legacy unit tests to test campaign features without signing in."""
    if request.node.get_closest_marker("auth_required"):
        yield
        return

    import main as main_module

    previous = main_module.app.config.get("AUTH_REQUIRED", True)
    main_module.app.config["AUTH_REQUIRED"] = False
    try:
        yield
    finally:
        main_module.app.config["AUTH_REQUIRED"] = previous
