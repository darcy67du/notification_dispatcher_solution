"""
Integration Test Suite for NotificationEngine.

Requirement: exercise the engine against a *real* in-memory SQLite database
(no mocked repository) so that schema / SQL mistakes are actually caught —
something a Mock-based unit test can never do.
"""
import sqlite3
from unittest.mock import Mock

import pytest

from notification_engine import NotificationEngine, WalletRepository


class SqliteWalletRepository(WalletRepository):
    """Real repository implementation backed by SQLite."""

    def __init__(self, conn):
        self.conn = conn

    def get_status(self, msg_id):
        row = self.conn.execute(
            "SELECT status FROM messages WHERE msg_id = ?", (msg_id,)
        ).fetchone()
        return row[0] if row else None

    def save_status(self, msg_id, phone, status):
        self.conn.execute(
            "INSERT OR REPLACE INTO messages (msg_id, phone, status) VALUES (?, ?, ?)",
            (msg_id, phone, status),
        )
        self.conn.commit()


class BuggyWalletRepository(SqliteWalletRepository):
    """
    Deliberately broken repository used to demonstrate the 'Mock Lie':
    it writes to msg_logs instead of the real messages table.
    """

    def save_status(self, msg_id, phone, status):
        self.conn.execute(
            "INSERT INTO msg_logs (msg_id, phone, status) VALUES (?, ?, ?)",
            (msg_id, phone, status),
        )
        self.conn.commit()


@pytest.fixture
def sqlite_conn():
    """In-memory SQLite database matching the production schema."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE messages (msg_id TEXT, phone TEXT, status TEXT)")
    yield conn
    conn.close()


def test_successful_dispatch_persists_to_sqlite(sqlite_conn):
    repo = SqliteWalletRepository(sqlite_conn)
    gateway = Mock()
    gateway.send_sms.return_value = True
    engine = NotificationEngine(repo=repo, primary_gateway=gateway)

    result = engine.dispatch("msg-1", "+250780000000", "hello")

    assert result == "SENT_PRIMARY"
    row = sqlite_conn.execute(
        "SELECT status FROM messages WHERE msg_id = ?", ("msg-1",)
    ).fetchone()
    assert row is not None
    assert row[0] == "SENT"


def test_mock_lie_unit_style_passes_integration_style_fails(sqlite_conn):
    """
    Demonstrates the 'Mock Lie':

    A unit test that mocks the repository can't tell the difference between
    a repo that writes to 'messages' and one that writes to a nonexistent
    'msg_logs' table -- Mock() accepts any call blindly, so the unit test
    passes even though the persistence logic is completely broken.

    Only running the same code path against a real SQLite database (the
    integration test) exposes the bug.
    """
    gateway = Mock()
    gateway.send_sms.return_value = True

    # --- "Unit test" half: repo is a Mock, so the bug is invisible. ---
    mock_repo = Mock()
    mock_repo.get_status.return_value = None
    engine_with_mock = NotificationEngine(repo=mock_repo, primary_gateway=gateway)

    unit_result = engine_with_mock.dispatch("msg-2", "+250780000000", "hi")

    assert unit_result == "SENT_PRIMARY"
    mock_repo.save_status.assert_called_once_with("msg-2", "+250780000000", "SENT")
    # ^ Passes cleanly: the Mock has no idea 'msg_logs' isn't the real table.

    # --- Integration half: real SQLite exposes the same bug loudly. ---
    buggy_repo = BuggyWalletRepository(sqlite_conn)
    engine_with_bug = NotificationEngine(repo=buggy_repo, primary_gateway=gateway)

    with pytest.raises(sqlite3.OperationalError, match="no such table: msg_logs"):
        engine_with_bug.dispatch("msg-3", "+250780000000", "hi")

    # Confirm nothing ever reached the real table either.
    row = sqlite_conn.execute(
        "SELECT status FROM messages WHERE msg_id = ?", ("msg-3",)
    ).fetchone()
    assert row is None
