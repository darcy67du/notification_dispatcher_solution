"""
Unit Test Suite for NotificationEngine.

Requirement: Runs entirely in memory using unittest.mock.Mock.
No real database or network calls are made, so the whole suite executes
in well under 1 second.
"""

import unittest
from unittest.mock import Mock

from notification_engine import NotificationEngine, WalletRepository, SMSGatewayClient


class TestNotificationEngineUnit(unittest.TestCase):
    def setUp(self):
        self.mock_repo = Mock(spec=WalletRepository)
        self.mock_primary = Mock(spec=SMSGatewayClient)
        self.mock_backup = Mock(spec=SMSGatewayClient)
        self.engine = NotificationEngine(
            self.mock_repo, self.mock_primary, self.mock_backup
        )

    # ---------------------------------------------------------------
    # Validation Boundary Tests
    # ---------------------------------------------------------------
    def test_valid_e164_phone_number_is_accepted(self):
        self.mock_repo.get_status.return_value = None
        self.mock_primary.send_sms.return_value = True

        result = self.engine.dispatch("msg-1", "+250780000000", "Hello")

        self.assertEqual(result, "SENT_PRIMARY")

    def test_invalid_phone_missing_plus_prefix_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.engine.dispatch("msg-2", "0780000000", "Hello")
        # Must fail validation before ever touching the repository
        self.mock_repo.get_status.assert_not_called()

    def test_invalid_phone_bad_country_code_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.engine.dispatch("msg-3", "+00012", "Hello")
        self.mock_repo.get_status.assert_not_called()

    # ---------------------------------------------------------------
    # Idempotency Mock Check
    # ---------------------------------------------------------------
    def test_idempotency_returns_already_sent_without_calling_gateways(self):
        self.mock_repo.get_status.return_value = "SENT"

        result = self.engine.dispatch("msg-4", "+250780000000", "Hello")

        self.assertEqual(result, "ALREADY_SENT")
        self.mock_primary.send_sms.assert_not_called()
        self.mock_backup.send_sms.assert_not_called()

    # ---------------------------------------------------------------
    # Retry Logic Verification
    # ---------------------------------------------------------------
    def test_retry_logic_primary_fails_once_then_succeeds(self):
        self.mock_repo.get_status.return_value = None
        self.mock_primary.send_sms.side_effect = [Exception("timeout"), True]

        result = self.engine.dispatch("msg-5", "+250780000000", "Hello")

        self.assertEqual(result, "SENT_PRIMARY")
        self.assertEqual(self.mock_primary.send_sms.call_count, 2)
        self.mock_repo.save_status.assert_called_once_with(
            "msg-5", "+250780000000", "SENT"
        )

    # ---------------------------------------------------------------
    # Fallback Gateway Failover
    # ---------------------------------------------------------------
    def test_fallback_gateway_failover_when_primary_exhausts_retries(self):
        self.mock_repo.get_status.return_value = None
        self.mock_primary.send_sms.side_effect = Exception("primary down")
        self.mock_backup.send_sms.return_value = True

        result = self.engine.dispatch("msg-6", "+250780000000", "Hello")

        self.assertEqual(result, "SENT_BACKUP")
        self.assertEqual(self.mock_primary.send_sms.call_count, 2)
        self.mock_backup.send_sms.assert_called_once()
        self.mock_repo.save_status.assert_called_once_with(
            "msg-6", "+250780000000", "SENT_BACKUP"
        )

    # ---------------------------------------------------------------
    # Complete Failure Path
    # ---------------------------------------------------------------
    def test_complete_failure_raises_runtime_error_and_saves_failed_status(self):
        self.mock_repo.get_status.return_value = None
        self.mock_primary.send_sms.side_effect = Exception("primary down")
        self.mock_backup.send_sms.side_effect = Exception("backup down")

        with self.assertRaises(RuntimeError):
            self.engine.dispatch("msg-7", "+250780000000", "Hello")

        self.mock_repo.save_status.assert_called_once_with(
            "msg-7", "+250780000000", "FAILED"
        )

    def test_complete_failure_without_backup_gateway_configured(self):
        engine = NotificationEngine(
            self.mock_repo, self.mock_primary, backup_gateway=None
        )
        self.mock_repo.get_status.return_value = None
        self.mock_primary.send_sms.side_effect = Exception("primary down")

        with self.assertRaises(RuntimeError):
            engine.dispatch("msg-8", "+250780000000", "Hello")

        self.mock_repo.save_status.assert_called_once_with(
            "msg-8", "+250780000000", "FAILED"
        )

    def test_primary_returns_false_then_falls_back_to_backup(self):
        self.mock_repo.get_status.return_value = None
        self.mock_primary.send_sms.return_value = False
        self.mock_backup.send_sms.return_value = True

        result = self.engine.dispatch("msg-9", "+250780000000", "Hello")

        self.assertEqual(result, "SENT_BACKUP")


if __name__ == "__main__":
    unittest.main()
