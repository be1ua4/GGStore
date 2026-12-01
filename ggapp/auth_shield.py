"""Local cooldown shield to protect Apple Accounts from rapid retry lockouts.

Stores only SHA-256 digests of normalized emails plus timestamps — never plaintext
emails, passwords, 2FA codes, or session tokens.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path


def _shield_path() -> Path:
    if sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        return base / 'GG IPA' / 'Session' / 'auth-shield.json'
    return Path.home() / '.local' / 'state' / 'GG IPA' / 'Session' / 'auth-shield.json'


def account_key(email: str) -> str:
    normalized = (email or '').strip().lower()
    if not normalized:
        return 'default'
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def _load_state() -> dict:
    path = _shield_path()
    try:
        if not path.is_file():
            return {'accounts': {}}
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict) and isinstance(data.get('accounts'), dict):
            return data
    except Exception:
        pass
    return {'accounts': {}}


def _save_state(state: dict) -> None:
    path = _shield_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(state, ensure_ascii=True, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, path)
    except Exception:
        pass


SHIELD_WINDOW_SECONDS = 900

IMMEDIATE_COOLDOWN_CODES = {
    'apple_account_locked': (900, 'locked'),
    'verification_rate_limited': (300, 'rate_limit'),
}

ESCALATING_AUTH_CODES = {
    'apple_credentials_rejected',
    'verification_http_error',
}


def remaining_cooldown(email: str, *, now: float | None = None) -> tuple[int, str]:
    now = time.time() if now is None else float(now)
    state = _load_state()
    entry = state['accounts'].get(account_key(email))
    if not isinstance(entry, dict):
        return 0, ''
    until = float(entry.get('until') or 0)
    left = int(until - now + 0.999)
    if left <= 0:
        return 0, ''
    return left, str(entry.get('reason') or 'repeated_auth')


def record_failure(email: str, code: str, *, now: float | None = None) -> tuple[int, str]:
    now = time.time() if now is None else float(now)
    if code in IMMEDIATE_COOLDOWN_CODES:
        duration, reason = IMMEDIATE_COOLDOWN_CODES[code]
        state = _load_state()
        key = account_key(email)
        prev = state['accounts'].get(key)
        failures = int(prev.get('failures') or 0) + 1 if isinstance(prev, dict) else 1
        state['accounts'][key] = {
            'failures': failures,
            'until': now + duration,
            'last_failure': now,
            'reason': reason,
        }
        _save_state(state)
        return duration, reason

    if code not in ESCALATING_AUTH_CODES:
        return 0, ''

    state = _load_state()
    key = account_key(email)
    prev = state['accounts'].get(key)
    prev_failures = 0
    if isinstance(prev, dict) and now - float(prev.get('last_failure') or 0) <= SHIELD_WINDOW_SECONDS:
        prev_failures = int(prev.get('failures') or 0)
    failures = prev_failures + 1

    if failures <= 1:
        duration = 0
        reason = ''
    elif failures == 2:
        duration = 60
        reason = 'repeated_auth'
    elif failures == 3:
        duration = 300
        reason = 'repeated_auth'
    else:
        duration = 900
        reason = 'repeated_auth'

    state['accounts'][key] = {
        'failures': failures,
        'until': (now + duration) if duration > 0 else 0,
        'last_failure': now,
        'reason': reason,
    }
    _save_state(state)
    return duration, reason


def record_success(email: str) -> None:
    state = _load_state()
    key = account_key(email)
    if key in state['accounts']:
        del state['accounts'][key]
        _save_state(state)


def clear_cooldown(email: str) -> None:
    record_success(email)
