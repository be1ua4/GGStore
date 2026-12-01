import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ggapp import auth_shield


class AuthShieldTests(unittest.TestCase):
    def test_stores_only_hashed_email_and_escalates_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {'LOCALAPPDATA': tmp}):
                email = 'User.Example@iCloud.com'
                self.assertEqual(auth_shield.remaining_cooldown(email, now=1000)[0], 0)

                dur1, r1 = auth_shield.record_failure(email, 'operation_failed', now=1000)
                self.assertEqual((dur1, r1), (60, 'failed'))
                self.assertEqual(auth_shield.remaining_cooldown(email, now=1025), (35, 'failed'))

                dur2, r2 = auth_shield.record_failure(email, 'operation_failed', now=1100)
                self.assertEqual((dur2, r2), (300, 'failed'))

                dur3, r3 = auth_shield.record_failure(email, 'operation_failed', now=1500)
                self.assertEqual((dur3, r3), (900, 'failed'))

                shield_file = Path(tmp) / 'GG IPA' / 'Session' / 'auth-shield.json'
                if shield_file.is_file():
                    raw = shield_file.read_text(encoding='utf-8')
                    self.assertNotIn('icloud.com', raw.lower())
                    self.assertNotIn('user.example', raw.lower())

                auth_shield.record_success(email)
                self.assertEqual(auth_shield.remaining_cooldown(email, now=1505)[0], 0)

    def test_immediate_long_cooldown_on_apple_lockout(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {'LOCALAPPDATA': tmp}):
                dur, reason = auth_shield.record_failure('locked@icloud.com', 'apple_account_locked', now=2000)
                self.assertEqual((dur, reason), (900, 'locked'))
                left, active_reason = auth_shield.remaining_cooldown('locked@icloud.com', now=2100)
                self.assertEqual((left, active_reason), (800, 'locked'))

                auth_shield.clear_cooldown('locked@icloud.com')
                self.assertEqual(auth_shield.remaining_cooldown('locked@icloud.com', now=2105)[0], 0)
