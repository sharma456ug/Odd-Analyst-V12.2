"""Regression tests for the database cursor adapter contract."""
import sqlite3

from app.main import ConnectionAdapter


def test_connection_adapter_exposes_affected_row_count():
    raw = sqlite3.connect(":memory:")
    adapter = ConnectionAdapter(raw)
    try:
        adapter.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, state TEXT)")
        inserted = adapter.execute(
            "INSERT INTO jobs (id, state) VALUES (?, ?)", (1, "queued")
        )
        assert inserted.rowcount == 1

        claimed = adapter.execute(
            "UPDATE jobs SET state=? WHERE id=? AND state=?",
            ("running", 1, "queued"),
        )
        assert claimed.rowcount == 1

        already_claimed = adapter.execute(
            "UPDATE jobs SET state=? WHERE id=? AND state=?",
            ("running", 1, "queued"),
        )
        assert already_claimed.rowcount == 0
    finally:
        adapter.close()
