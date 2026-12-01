"""Explicit 2FA actions: opening this dialog never sends a code."""
from __future__ import annotations

import json
import math
import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QComboBox

from .theme import apply_dark_titlebar


class VerificationDialog(QDialog):
    def __init__(self, challenge, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Подтверждение Apple Account')
        self.setMinimumWidth(520)
        apply_dark_titlebar(self)
        self.payload = None
        self.challenge = challenge
        self.until = time.monotonic() + challenge['retry_after']
        self.send_buttons = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)

        def text(value):
            widget = QLabel(value)
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setWordWrap(True)
            layout.addWidget(widget)
            return widget

        def action(title, name, row=None, sending=False, **fields):
            item = QPushButton(title)
            item.clicked.connect(lambda: self.submit(name, **fields))
            (row or layout).addWidget(item)
            if sending:
                self.send_buttons.append((item, title))
            return item

        errors = {
            'cooldown': 'Подождите перед следующим запросом кода.',
            'delivery_not_confirmed': 'Если код уже пришёл, введите его ниже. Иначе можно запросить код ещё раз.',
            'no_phone_numbers': 'Apple не вернула доступных доверенных номеров для этой сессии.',
            'store_not_verified': 'App Store не подтвердил вход с этим кодом. Не вводите коды подряд — лучше проверьте сеть или отмените и подождите 1–2 минуты.',
        }
        error = challenge['error']
        if error:
            err_lbl = text(errors[error])
            if error in ('store_not_verified', 'cooldown', 'no_phone_numbers'):
                err_lbl.setStyleSheet('color: #ff9f0a; font-weight: 500;')
        state = challenge['state']
        if state == 'method':
            text('Введите полученный код. Если его нет, выберите, куда его отправить.')
            action('На доверенные устройства', 'device', sending=True)
            action('SMS на доверенный номер…', 'sms', sending=True)
        elif state == 'phones':
            text('Выберите доверенный номер Apple Account. Показаны только последние цифры.')
            self.phones = QComboBox()
            for phone in challenge['phones']:
                self.phones.addItem(phone['label'], phone['id'])
            layout.addWidget(self.phones)
            send = action('Отправить SMS', 'send_sms', sending=True)
            send.setEnabled(self.phones.count() > 0)
            action('Другой способ', 'method')
        elif state == 'code':
            channel = 'на доверенные устройства' if challenge['channel'] == 'device' else 'на выбранный доверенный номер'
            if challenge['sent']:
                text(f'Apple приняла запрос отправки {channel}. Введите полученный код.')
            else:
                text('Ответ на последний запрос отправки не подтверждён. Уже полученный код можно ввести ниже.')
            action('Отправить повторно', 'resend', sending=True)
            action('Другой способ', 'method')
        text('Код подтверждения')
        self.code = QLineEdit()
        self.code.setPlaceholderText('6 цифр из уведомления или SMS')
        self.code.setEchoMode(QLineEdit.EchoMode.Password)
        self.code.setMaxLength(6)
        layout.addWidget(self.code)
        self.verify_button = action('Подтвердить вход', 'verify')
        self.verify_button.setObjectName('primary')
        self.verify_button.setEnabled(False)
        self.code.textChanged.connect(self.update_verify)
        self.code.returnPressed.connect(self.verify_if_valid)
        self.code.setFocus()
        note = text('Код не сохраняется. Защита аккаунта: не меняйте VPN и не отправляйте запросы подряд.')
        note.setObjectName('small')
        action('Отменить вход', 'cancel')
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_cooldown)
        self.timer.start(250)
        self.update_cooldown()

    def update_cooldown(self):
        seconds = max(0, math.ceil(self.until - time.monotonic()))
        for item, title in self.send_buttons:
            available = not (self.challenge['state'] == 'phones' and self.phones.count() == 0)
            item.setEnabled(seconds == 0 and available)
            item.setText(f'{title} · {seconds} с' if seconds else title)

    def update_verify(self):
        code = self.code.text()
        self.verify_button.setEnabled(len(code) == 6 and code.isascii() and code.isdecimal())

    def verify_if_valid(self):
        if self.verify_button.isEnabled():
            self.submit('verify')

    def submit(self, name, **fields):
        if name == 'verify':
            if not self.verify_button.isEnabled():
                return
            fields['code'] = self.code.text()
            self.code.clear()
        elif name == 'send_sms':
            if self.phones.currentData() is None:
                return
            fields['phone_id'] = self.phones.currentData()
        if hasattr(self, 'code'):
            self.code.clear()
        self.payload = json.dumps({'action': name, **fields}, ensure_ascii=True, separators=(',', ':'))
        self.accept()

    def reject(self):
        if hasattr(self, 'code'):
            self.code.clear()
        self.payload = '{"action":"cancel"}'
        super().reject()
