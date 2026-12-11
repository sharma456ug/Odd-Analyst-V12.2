"""Shared safety defaults for the backend test suite."""
import os

# Test modules must never inherit a production APP_ENV from a developer shell.
os.environ["APP_ENV"] = "test"
