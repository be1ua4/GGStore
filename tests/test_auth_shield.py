import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from ggapp import auth_shield
from ggapp.gui import Window, STYLE
from ggapp.store import StoreError


class AuthShieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle('Fusion')
        cls.app.setStyleSheet(STYLE)

    def test_stores_only_hashed_email_and_escalates_auth_failures_after_first_typo(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {'LOCALAPPDATA': tmp}):
                email = 'User.Example@iCloud.com'
                self.assertEqual(auth_shield.remaining_cooldown(email, now=1000)[0], 0)

                # Non-auth errors must never trigger a cooldown lock.
                for non_auth in ('network_error', 'timeout', 'prepare_assets_failed', 'prepare_runtime_failed', 'operation_failed', ''):
                    self.assertEqual(auth_shield.record_failure(email, non_auth, now=1000), (0, ''))
                    self.assertEqual(auth_shield.remaining_cooldown(email, now=1001)[0], 0)

                # First bad password / auth failure must not lock the user out immediately.
                self.assertEqual(auth_shield.record_failure(email, 'apple_credentials_rejected', now=1000), (0, ''))
                self.assertEqual(auth_shield.remaining_cooldown(email, now=1001)[0], 0)

                # Repeated auth failures inside the window escalate 60 -> 300 -> 900.
                self.assertEqual(auth_shield.record_failure(email, 'apple_credentials_rejected', now=1020), (60, 'repeated_auth'))
                self.assertEqual(auth_shield.remaining_cooldown(email, now=1045), (35, 'repeated_auth'))

                self.assertEqual(auth_shield.record_failure(email, 'verification_http_error', now=1100), (300, 'repeated_auth'))
                self.assertEqual(auth_shield.record_failure(email, 'apple_credentials_rejected', now=1500), (900, 'repeated_auth'))

                # Counter resets after inactivity window.
                self.assertEqual(
                    auth_shield.record_failure(email, 'apple_credentials_rejected', now=1500 + auth_shield.SHIELD_WINDOW_SECONDS + 5),
                    (0, ''),
                )

                shield_file = Path(tmp) / 'GG IPA' / 'Session' / 'auth-shield.json'
                if shield_file.is_file():
                    raw = shield_file.read_text(encoding='utf-8')
                    self.assertNotIn('icloud.com', raw.lower())
                    self.assertNotIn('user.example', raw.lower())

                auth_shield.record_success(email)
                self.assertEqual(auth_shield.remaining_cooldown(email, now=2500)[0], 0)

    def test_immediate_long_cooldown_on_apple_lockout_and_rate_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {'LOCALAPPDATA': tmp}):
                dur, reason = auth_shield.record_failure('locked@icloud.com', 'apple_account_locked', now=2000)
                self.assertEqual((dur, reason), (900, 'locked'))
                left, active_reason = auth_shield.remaining_cooldown('locked@icloud.com', now=2100)
                self.assertEqual((left, active_reason), (800, 'locked'))

                dur_rl, reason_rl = auth_shield.record_failure('limited@icloud.com', 'verification_rate_limited', now=2000)
                self.assertEqual((dur_rl, reason_rl), (300, 'rate_limit'))

                auth_shield.clear_cooldown('locked@icloud.com')
                self.assertEqual(auth_shield.remaining_cooldown('locked@icloud.com', now=2105)[0], 0)

    def test_gui_non_auth_error_shows_reason_without_shield_and_timer_keeps_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {'LOCALAPPDATA': tmp}):
                window = Window(autostart=False)
                window.operation = 'login'
                window.welcome_email.setText('user@example.invalid')
                window.operation_failed(StoreError('Сетевой запрос не завершён.', 'network_error'))
                self.assertFalse(window.cooldown_timer.isActive())
                self.assertFalse(window.clear_shield_btn.isVisible())
                self.assertEqual(window.welcome_title.text(), 'Не удалось войти')
                self.assertIn('Сетевой запрос не завершён.', window.welcome_detail.text())

                lock_msg = 'Apple временно заблокировала вход в аккаунт.'
                window.operation_failed(StoreError(lock_msg, 'apple_account_locked'))
                self.assertTrue(window.cooldown_timer.isActive())
                window._refresh_cooldown_banner()
                self.assertIn(lock_msg, window.welcome_detail.text())
                self.assertIn('iforgot.apple.com', window.welcome_detail.text())
                window.close()
