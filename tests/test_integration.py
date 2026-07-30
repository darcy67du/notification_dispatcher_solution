"""
Integration Test Suite for NotificationEngine.

Requirement: exercise the engine against a real in-memory SQLite database
(no mocked repository) so that schema / SQL mistakes are actually caught.
"""

import sqlite3
from unittest.mock import Mock

import pytest

from notification_engine import NotificationEngine, WalletRepository


class SqliteWalletRepository(WalletRepository):
    """Real SQLite implementation of WalletRepository."""

    def __init__(self, conn):
        self.conn = conn

    def get_status(self, msg_id):
        row = self.conn.execute(
            "SELECT status FROM messages WHERE msg_id = ?",
            (msg_id,),
        ).fetchone()

        return row[0] if row else None

    def save_status(self, msg_id, phone, status):
        self.conn.execute(
            """
            INSERT OR REPLACE INTO messages
            (msg_id, phone, status)
            VALUES (?, ?, ?)
            """,
            (msg_id, phone, status),
        )
        self.conn.commit()


class BuggyWalletRepository(SqliteWalletRepository):
    """
    Deliberately incorrect repository used to demonstrate that
    mocks cannot detect SQL mistakes.
    """

    def save_status(self, msg_id, phone, status):
        self.conn.execute(
            """
            INSERT INTO msg_logs
            (msg_id, phone, status)
            VALUES (?, ?, ?)
            """,
            (msg_id, phone, status),
        )
        self.conn.commit()


@pytest.fixture
def sqlite_conn():
    """
    Creates a brand-new in-memory SQLite database
    for every integration test.
    """

    conn = sqlite3.connect(":memory:")

    conn.execute(
        """
        CREATE TABLE messages(
            msg_id TEXT,
            phone TEXT,
            status TEXT
        )
        """
    )

    yield conn

    conn.close()


# ---------------------------------------------------------
# Successful Dispatch
# ---------------------------------------------------------
def test_successful_dispatch_persists_to_sqlite(sqlite_conn):
    repo = SqliteWalletRepository(sqlite_conn)

    gateway = Mock()
    gateway.send_sms.return_value = True

    engine = NotificationEngine(
        repo=repo,
        primary_gateway=gateway,
    )

    result = engine.dispatch(
        "msg-1",
        "+250780000000",
        "Hello",
    )

    assert result == "SENT_PRIMARY"

    row = sqlite_conn.execute(
        """
        SELECT status
        FROM messages
        WHERE msg_id = ?
        """,
        ("msg-1",),
    ).fetchone()

    assert row is not None
    assert row[0] == "SENT"


# ---------------------------------------------------------
# Mock Lie Demonstration
# ---------------------------------------------------------
def test_mock_lie_unit_style_passes_integration_style_fails(sqlite_conn):

    gateway = Mock()
    gateway.send_sms.return_value = True

    # -----------------------------
    # Unit-test style using Mock()
    # -----------------------------
    mock_repo = Mock()
    mock_repo.get_status.return_value = None

    engine_mock = NotificationEngine(
        repo=mock_repo,
        primary_gateway=gateway,
    )

    result = engine_mock.dispatch(
        "msg-2",
        "+250780000000",
        "Hello",
    )

    assert result == "SENT_PRIMARY"

    mock_repo.save_status.assert_called_once_with(
        "msg-2",
        "+250780000000",
        "SENT",
    )

    # ------------------------------------------------
    # Real SQLite catches the repository bug
    # ------------------------------------------------
    buggy_repo = BuggyWalletRepository(sqlite_conn)

    engine_bug = NotificationEngine(
        repo=buggy_repo,
        primary_gateway=gateway,
    )

    with pytest.raises(
        sqlite3.OperationalError,
        match="no such table: msg_logs",
    ):
        engine_bug.dispatch(
            "msg-3",
            "+250780000000",
            "Hello",
        )

    row = sqlite_conn.execute(
        """
        SELECT status
        FROM messages
        WHERE msg_id = ?
        """,
        ("msg-3",),
    ).fetchone()

    assert row is None