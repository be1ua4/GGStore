"""Run our source-built Windows backend in a pseudoterminal.

Secrets are entered through terminal input, never command arguments or files.
Raw terminal output is deliberately never logged or emitted to the UI.
"""
from __future__ import annotations

import time
import re
from threading import Event
from winpty import PtyProcess

from .core import IPATOOL, PROMPTS, clean_terminal, json_events, verify_ipatool, verification_challenge
from .terminal import spawn_terminal


class Cancelled(RuntimeError):
    pass


class StoreError(RuntimeError):
    def __init__(self, message, code='operation_failed'):
        super().__init__(message)
        self.code = code


def run_store(arguments, ask, cancel: Event, status=lambda value: None,
              *, timeout_seconds=None, idle_seconds=None, account_scope=None):
    verify_ipatool()
    if account_scope is not None and (not isinstance(account_scope,str) or not re.fullmatch('[a-f0-9]{64}',account_scope)):
        raise ValueError('Некорректная привязка операции к аккаунту.')
    scope=['--account-scope',account_scope] if account_scope else []
    proc = spawn_terminal([str(IPATOOL), '--format', 'json', *scope, *arguments],
                            dimensions=(30, 32000))
    proc.fileobj.settimeout(0.25)
    output = ''
    pending = ''
    login = arguments[:2] == ['auth', 'login']
    download = arguments[:1] == ['download']
    prepare = arguments[:1] == ['prepare']
    timeout_seconds = timeout_seconds if timeout_seconds is not None else (660 if prepare else 300 if login else 1800 if download else 90)
    idle_seconds = idle_seconds if idle_seconds is not None else (130 if prepare else 120 if login else timeout_seconds)
    started = time.monotonic()
    deadline = started + timeout_seconds
    last_output = started
    last_status = -1
    event_tail = ''
    challenge = None
    phase = 'Ожидание ответа загрузчика'
    if login:
        phase = 'Подготовка входа Apple'
    try:
        while True:
            if cancel.is_set():
                raise Cancelled('Операция отменена.')
            now = time.monotonic()
            if now > deadline or now - last_output > idle_seconds:
                raise RuntimeError(
                    'Вход Apple не завершён: загрузчик перестал сообщать о ходе операции. '
                    'Процесс остановлен.' if login else 'Превышено время ожидания ответа загрузчика. Процесс остановлен.'
                )
            elapsed = int(now - started)
            if (login or prepare) and elapsed != last_status:
                status(f'{phase} · {elapsed} с. Можно отменить.')
                last_status = elapsed
            try:
                chunk = proc.read(65536)
            except TimeoutError:
                continue
            except EOFError:
                break
            if not chunk:
                if not proc.isalive():
                    break
                continue
            output += chunk
            # Only interactive login needs prompt matching. Keeping and scanning
            # the full purchases/download transcript here was quadratic work.
            pending = (pending+chunk)[-16384:] if login else ''
            event_tail += chunk
            lines = clean_terminal(event_tail).split('\n')
            event_tail = lines.pop()
            for line in lines:
                for event in json_events(line):
                    stages = {
                        'apple_components': 'Получение и проверка компонентов Apple',
                        'native_runtime': 'Проверка нативного рантайма',
                        'components_ready': 'Компоненты готовы',
                        'verify_components': 'Проверка компонентов перед входом',
                        'apple_sign_in': 'Вход в Apple Account',
                        'apple_2fa': 'Проверка кода 2FA',
                        'verification_session': 'Подготовка сессии отправки кода Apple',
                        'verification_requested': 'Apple приняла запрос отправки кода',
                        'download': 'Скачивание IPA с серверов Apple',
                    }
                    name = event.get('stage')
                    if name == 'download_progress':
                        received, total = event.get('bytes'), event.get('total')
                        if type(received) is int and type(total) is int and 0 <= received <= 2**53 and 0 <= total <= 2**53 and (total == 0 or received <= total):
                            status({'stage':'download','bytes':received,'total':total})
                    if 'challenge' in event:
                        challenge = verification_challenge(event['challenge'])
                    if name in stages:
                        phase = stages[name]
                        received = event.get('bytes')
                        if name == 'apple_components' and isinstance(received, int) and 0 <= received < 2**53:
                            phase += f' · получено {received / 1024**2:.1f} МБ'
                        status(phase)
            last_output = time.monotonic()
            if len(output) > 8 * 1024 * 1024:
                raise RuntimeError('Ответ ipatool превышает допустимый размер.')
            visible = clean_terminal(pending)
            for kind, pattern in PROMPTS:
                if pattern.search(visible):
                    waiting = time.monotonic()
                    if kind == 'verification_action' and challenge is None:
                        raise RuntimeError('Загрузчик не передал параметры подтверждения.')
                    answer = ask(challenge if kind == 'verification_action' else kind)
                    if kind == 'verification_action':
                        challenge = None
                    if answer is None:
                        raise Cancelled('Ввод отменён.')
                    if '\r' in answer or '\n' in answer:
                        raise ValueError('Переносы строк недопустимы.')
                    proc.write(answer + '\r')
                    answer = None
                    # Time spent by the user in a credential dialog is not a
                    # stalled backend request and must not consume its timeout.
                    pause = time.monotonic() - waiting
                    started += pause
                    deadline += pause
                    last_output = time.monotonic()
                    pending = ''
                    phase = 'Ожидание продолжения входа Apple'
                    break
            if 'preparing authentication' in visible:
                phase = 'Подготовка компонентов и входа Apple'
        events = json_events(output)
        errors = [event for event in events if event.get('success') is False or event.get('level') in ('error', 'fatal')]
        if errors:
            event = errors[-1]
            raise StoreError(str(event.get('error') or event.get('message') or 'Ошибка App Store.'),
                             event.get('code', 'operation_failed'))
        if proc.exitstatus not in (0, None):
            raise RuntimeError('ipatool завершился с ошибкой. Проверьте сеть и повторите вход.')
        if not events:
            raise RuntimeError('ipatool не вернул структурированный ответ.')
        return events
    finally:
        proc.close(force=True)
