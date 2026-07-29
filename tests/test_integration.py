"""
Integration Test Suite for NotificationEngine.

Requirement: Test against a REAL in-memory SQLite database (no mocks for
the persistence layer). This suite also demonstrates the "Mock Lie":
a bug that a mocked unit test cannot possibly catch, but that a real
database integration test catches immediately.
"""



import sqlite3
from unittest.mock import Mock

import pytest

from notification_engine import NotificationEngine, WalletRepository, SMSGatewayClient


class SQLiteWalletRepository(WalletRepository):
    """Real, correct SQLite-backed repository implementation."""

    def __init__(self, connection):
        self.conn = connection

    def get_status(self, msg_id):
        cursor = self.conn.execute(
            "SELECT status FROM messages WHERE msg_id = ?", (msg_id,)
        )
        row = cursor.fetchone()
        return row[0] if row else None

    def save_status(self, msg_id, phone, status):
        self.conn.execute(
            "INSERT INTO messages (msg_id, phone, status) VALUES (?, ?, ?)",
            (msg_id, phone, status),
        )
        self.conn.commit()


class BuggySQLiteWalletRepository(WalletRepository):
    """
    Deliberately broken repository: writes to 'msg_logs' instead of the
    real 'messages' table. Used to demonstrate the 'Mock Lie'.
    """

    def __init__(self, connection):
        self.conn = connection

    def get_status(self, msg_id):
        cursor = self.conn.execute(
            "SELECT status FROM messages WHERE msg_id = ?", (msg_id,)
        )
        row = cursor.fetchone()
        return row[0] if row else None

    def save_status(self, msg_id, phone, status):
        # BUG: 'msg_logs' does not exist in the schema (see sqlite_conn fixture).
        self.conn.execute(
            "INSERT INTO msg_logs (msg_id, phone, status) VALUES (?, ?, ?)",
            (msg_id, phone, status),
        )
        self.conn.commit()


class FakeSMSGateway(SMSGatewayClient):
    """A lightweight fake (not a Mock) standing in for the telecom provider."""

    def __init__(self, should_succeed=True):
        self.should_succeed = should_succeed
        self.calls = []

    def send_sms(self, phone, message):
        self.calls.append((phone, message))
        if not self.should_succeed:
            raise Exception("Gateway unavailable")
        return True


@pytest.fixture
def sqlite_conn():
    """Real in-memory SQLite database with the production schema."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE messages (msg_id TEXT, phone TEXT, status TEXT)")
    conn.commit()
    yield conn
    conn.close()


# ---------------------------------------------------------------------
# Successful dispatch against the real database
# ---------------------------------------------------------------------
def test_successful_dispatch_persists_sent_status(sqlite_conn):
    repo = SQLiteWalletRepository(sqlite_conn)
    primary = FakeSMSGateway(should_succeed=True)
    engine = NotificationEngine(repo, primary)

    result = engine.dispatch("msg-100", "+250780000000", "Payment received")

    assert result == "SENT_PRIMARY"

    row = sqlite_conn.execute(
        "SELECT status FROM messages WHERE msg_id = ?", ("msg-100",)
    ).fetchone()
    assert row is not None
    assert row[0] == "SENT"


def test_idempotency_against_real_database(sqlite_conn):
    repo = SQLiteWalletRepository(sqlite_conn)
    primary = FakeSMSGateway(should_succeed=True)
    engine = NotificationEngine(repo, primary)

    engine.dispatch("msg-101", "+250780000000", "Payment received")
    result = engine.dispatch("msg-101", "+250780000000", "Payment received")

    assert result == "ALREADY_SENT"
    # Only one row should have been written, from the first dispatch.
    count = sqlite_conn.execute(
        "SELECT COUNT(*) FROM messages WHERE msg_id = ?", ("msg-101",)
    ).fetchone()[0]
    assert count == 1


def test_failure_path_persists_failed_status(sqlite_conn):
    repo = SQLiteWalletRepository(sqlite_conn)
    dead_gateway = FakeSMSGateway(should_succeed=False)
    engine = NotificationEngine(repo, dead_gateway, dead_gateway)

    with pytest.raises(RuntimeError):
        engine.dispatch("msg-102", "+250780000000", "Payment received")

    row = sqlite_conn.execute(
        "SELECT status FROM messages WHERE msg_id = ?", ("msg-102",)
    ).fetchone()
    assert row is not None
    assert row[0] == "FAILED"


# ---------------------------------------------------------------------
# The "Mock Lie" demonstration
# ---------------------------------------------------------------------
def test_mock_lie_unit_style_test_passes_despite_the_bug():
    """
    A unit test built entirely on Mocks has no concept of the real
    database schema. It happily 'passes' even though the production
    code (BuggySQLiteWalletRepository) writes to a table, 'msg_logs',
    that doesn't exist. This is the 'Mock Lie': the mock lies about
    correctness because it was never wired to real infrastructure.
    """
    mock_repo = Mock(spec=WalletRepository)
    mock_repo.get_status.return_value = None
    mock_primary = Mock(spec=SMSGatewayClient)
    mock_primary.send_sms.return_value = True

    engine = NotificationEngine(mock_repo, mock_primary)
    result = engine.dispatch("msg-200", "+250780000000", "Payment received")

    assert result == "SENT_PRIMARY"
    mock_repo.save_status.assert_called_once_with(
        "msg-200", "+250780000000", "SENT"
    )
    # The mock never touched a real database, so it can never reveal
    # that save_status() is actually broken in production.


def test_mock_lie_integration_test_catches_the_same_bug(sqlite_conn):
    """
    The same scenario against a REAL SQLite database immediately
    surfaces the bug: the INSERT targets a table that does not exist.
    """
    buggy_repo = BuggySQLiteWalletRepository(sqlite_conn)
    primary = FakeSMSGateway(should_succeed=True)
    engine = NotificationEngine(buggy_repo, primary)

    with pytest.raises(sqlite3.OperationalError):
        engine.dispatch("msg-200", "+250780000000", "Payment received")
