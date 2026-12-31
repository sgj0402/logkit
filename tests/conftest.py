"""Fixture shared by all tests."""

import logging
import sys

import pytest

from logkit import setup_file_logging

# Module that keeps the installed handlers and changed levels as module state.
LOGKIT_MODULE = sys.modules[setup_file_logging.__module__]


@pytest.fixture(autouse=True)
def reset_logging(monkeypatch):
    """Undo every global change logkit makes, so that tests stay independent."""
    root = logging.getLogger()
    root_level = root.level
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    yield
    for handler, _ in LOGKIT_MODULE._installed.values():
        root.removeHandler(handler)
        handler.close()
    LOGKIT_MODULE._installed.clear()
    for name, level in LOGKIT_MODULE._original_levels.items():
        logging.getLogger(name).setLevel(level)
    LOGKIT_MODULE._original_levels.clear()
    logging.captureWarnings(False)
    # setLevel (rather than assigning .level) also clears logging's per-logger level cache.
    root.setLevel(root_level)
