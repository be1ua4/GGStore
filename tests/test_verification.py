import json
import unittest

from PySide6.QtWidgets import QApplication
from ggapp.core import verification_challenge
from ggapp.verification import VerificationDialog


class VerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def challenge(self, **fields):
        return verification_challenge({'state': 'method', **fields})

    def test_opening_dialog_sends_nothing_and_cancel_is_explicit(self):
        dialog = VerificationDialog(self.challenge())
        self.assertIsNone(dialog.payload)
        dialog.reject()
        self.assertEqual(json.loads(dialog.payload), {'action': 'cancel'})

    def test_selected_phone_id_and_cooldown(self):
        dialog = VerificationDialog(self.challenge(state='phones', retry_after=30, phones=[
            {'id': 7, 'label': 'Телефон ••••07'}, {'id': 42, 'label': 'Телефон ••••42'}]))
        self.assertFalse(dialog.send_buttons[0][0].isEnabled())
        dialog.until = 0
        dialog.update_cooldown()
        dialog.phones.setCurrentIndex(1)
        dialog.send_buttons[0][0].click()
        self.assertEqual(json.loads(dialog.payload), {'action': 'send_sms', 'phone_id': 42})

    def test_code_is_available_in_every_state_despite_unconfirmed_send(self):
        for state in ('method', 'phones', 'code'):
            dialog = VerificationDialog(self.challenge(state=state, channel='sms', sent=False,
                retry_after=30, error='delivery_not_confirmed'))
            for value in ('123', '１２３４５６', 'abcdef'):
                dialog.code.setText(value)
                self.assertFalse(dialog.verify_button.isEnabled())
            dialog.code.setText('654321')
            self.assertTrue(dialog.verify_button.isEnabled())
            self.assertTrue(all(not item.isEnabled() for item, _ in dialog.send_buttons))
            dialog.verify_button.click()
            self.assertEqual(json.loads(dialog.payload), {'action': 'verify', 'code': '654321'})
            self.assertEqual(dialog.code.text(), '')
            dialog.close()

    def test_challenge_whitelist_rejects_full_phone_or_markup(self):
        for label in ('+12345678907', '<img src="https://attacker.invalid/">'):
            with self.assertRaises(ValueError):
                self.challenge(phones=[{'id': 7, 'label': label}])
        challenge = self.challenge(password='synthetic-secret', headers={'token': 'synthetic-secret'})
        self.assertNotIn('synthetic-secret', json.dumps(challenge))
