"""
Unit Test Suite for NotificationEngine.

Requirement: runs entirely in memory using unittest.mock.Mock — no real
database, no real network calls — and completes in well under 1 second.
"""
import time
import unittest
from unittest.mock import Mock

from notification_engine import NotificationEngine


class TestNotificationEngineUnit(unittest.TestCase):

    def setUp(self):
        self.mock_repo = Mock()
        self.mock_repo.get_status.return_value = "NEW"
        self.primary = Mock()
        self.backup = Mock()
        self.engine = NotificationEngine(self.mock_repo, self.primary, self.backup)

    # ------------------------------------------------------------------
    # Speed guard: proves the whole suite is in-memory / mock-only.
    # ------------------------------------------------------------------
    def test_suite_runs_in_under_one_second(self):
        start = time.perf_counter()
        self.primary.send_sms.return_value = True
        self.engine.dispatch("speed-1", "+250780000000", "hi")
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 1.0)

    # ------------------------------------------------------------------
    # Validation Boundary Test
    # ------------------------------------------------------------------
    def test_valid_e164_phone_number_is_accepted(self):
        self.primary.send_sms.return_value = True
        result = self.engine.dispatch("v1", "+250780000000", "hi")
        self.assertEqual(result, "SENT_PRIMARY")

    def test_invalid_phone_missing_country_code_plus_raises(self):
        with self.assertRaises(ValueError):
            self.engine.dispatch("v2", "0780000000", "hi")
        self.mock_repo.get_status.assert_not_called()
        self.primary.send_sms.assert_not_called()

    def test_invalid_phone_leading_zero_after_plus_raises(self):
        with self.assertRaises(ValueError):
            self.engine.dispatch("v3", "+00012", "hi")
        self.mock_repo.get_status.assert_not_called()
        self.primary.send_sms.assert_not_called()

    # ------------------------------------------------------------------
    # Idempotency Mock Check
    # ------------------------------------------------------------------
    def test_already_sent_message_short_circuits(self):
        self.mock_repo.get_status.return_value = "SENT"
        result = self.engine.dispatch("idem-1", "+250780000000", "hi")
        self.assertEqual(result, "ALREADY_SENT")
        self.primary.send_sms.assert_not_called()
        self.backup.send_sms.assert_not_called()

    # ------------------------------------------------------------------
    # Retry Logic Verification
    # ------------------------------------------------------------------
    def test_primary_gateway_retried_after_transient_failure(self):
        self.primary.send_sms.side_effect = [Exception("timeout"), True]
        result = self.engine.dispatch("retry-1", "+250780000000", "hi")
        self.assertEqual(result, "SENT_PRIMARY")
        self.assertEqual(self.primary.send_sms.call_count, 2)
        self.mock_repo.save_status.assert_called_once_with(
            "retry-1", "+250780000000", "SENT"
        )

    # ------------------------------------------------------------------
    # Fallback Gateway Failover
    # ------------------------------------------------------------------
    def test_backup_gateway_used_when_primary_exhausts_retries(self):
        self.primary.send_sms.side_effect = [False, False]
        self.backup.send_sms.return_value = True
        result = self.engine.dispatch("fallback-1", "+250780000000", "hi")
        self.assertEqual(result, "SENT_BACKUP")
        self.assertEqual(self.primary.send_sms.call_count, 2)
        self.mock_repo.save_status.assert_called_once_with(
            "fallback-1", "+250780000000", "SENT_BACKUP"
        )

    # ------------------------------------------------------------------
    # Complete Failure Path
    # ------------------------------------------------------------------
    def test_all_gateways_failing_marks_failed_and_raises(self):
        self.primary.send_sms.side_effect = [False, False]
        self.backup.send_sms.return_value = False
        with self.assertRaises(RuntimeError):
            self.engine.dispatch("fail-1", "+250780000000", "hi")
        self.mock_repo.save_status.assert_called_once_with(
            "fail-1", "+250780000000", "FAILED"
        )


if __name__ == "__main__":
    unittest.main()
