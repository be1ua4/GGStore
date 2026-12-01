from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import stat
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
IPATOOL = ROOT / 'vendor' / 'bin' / 'gg-ipa-engine.exe'
RELEASE = ROOT / 'upstream' / 'ipatool-release.json'
ANSI = re.compile(r'\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]')
PROMPTS = (
    ('verification_action', re.compile(r'^enter verification action: *$', re.I | re.M)),
    ('password', re.compile(r'^enter password: *$', re.I | re.M)),
    ('code', re.compile(r'^enter 2FA code: *$', re.I | re.M)),
    ('email', re.compile(r'^enter Apple ID \(email address or phone number\): *$', re.I | re.M)),
)


def verification_challenge(value: object) -> dict:
    """Only public, bounded challenge fields may reach a Qt dialog."""
    if not isinstance(value, dict) or value.get('state') not in ('method', 'phones', 'code'):
        raise ValueError('Некорректный запрос подтверждения от загрузчика.')
    channel = value.get('channel', '')
    if channel not in ('', 'device', 'sms'):
        raise ValueError('Неизвестный способ подтверждения.')
    retry = value.get('retry_after', 0)
    if type(retry) is not int or not 0 <= retry <= 60:
        raise ValueError('Некорректный интервал повторной отправки.')
    phones = value.get('phones') or []
    if not isinstance(phones, list) or len(phones) > 20:
        raise ValueError('Некорректный список телефонов.')
    safe_phones = []
    for phone in phones:
        if not isinstance(phone, dict) or type(phone.get('id')) is not int or not 0 < phone['id'] < 2**63:
            raise ValueError('Некорректный идентификатор телефона.')
        text = phone.get('label', '')
        if not isinstance(text, str) or not re.fullmatch(r'Телефон ••••[0-9]{0,2}', text):
            raise ValueError('Некорректная маска телефона.')
        safe_phones.append({'id': phone['id'], 'label': text})
    error = value.get('error', '')
    if error not in ('', 'cooldown', 'delivery_not_confirmed', 'no_phone_numbers', 'store_not_verified'):
        error = 'delivery_not_confirmed'
    return {'state': value['state'], 'channel': channel, 'sent': value.get('sent') is True,
            'phones': safe_phones, 'retry_after': retry, 'error': error}


def clean_terminal(value: str) -> str:
    return ANSI.sub('', value).replace('\r', '')


def json_events(value: str) -> list[dict]:
    """Extract structured log records without displaying terminal input/echo."""
    value = clean_terminal(value)
    decoder = json.JSONDecoder()
    events = []
    pos = 0
    while pos < len(value):
        pos = value.find('{', pos)
        if pos < 0:
            break
        try:
            item, count = decoder.raw_decode(value[pos:])
            if isinstance(item, dict):
                events.append(item)
            pos += count
        except ValueError:
            pos += 1
    return events


def verify_ipatool() -> None:
    if not IPATOOL.is_file():
        raise RuntimeError('Не найден GG IPA Engine. Соберите загрузчик из исходников.')
    # Pin the executable itself, not just its download archive.
    expected = json.loads((ROOT / 'upstream' / 'engine-integrity.json').read_text('utf-8'))
    with IPATOOL.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != expected['executable_sha256']:
        raise RuntimeError('Контрольная сумма GG IPA Engine изменилась. Нужна повторная проверяемая сборка.')


def app_id(text: str) -> str:
    text = text.strip()
    match = re.fullmatch(r'[1-9][0-9]{0,18}', text)
    if match:
        return text
    match = re.fullmatch(r'https://apps\.apple\.com/(?:[^/?#]+/)*id([1-9][0-9]{0,18})(?:[?#].*)?', text)
    if match:
        return match.group(1)
    raise ValueError('Укажите числовой App Store ID или ссылку https://apps.apple.com/…/id123456.')


@dataclass
class Ipa:
    path: Path
    name: str
    bundle: str
    version: str
    minimum_ios: str
    size: int


def inspect_ipa(path: Path) -> Ipa:
    if path.is_symlink() or not path.is_file():
        raise ValueError('IPA должен быть обычным файлом.')
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist())>100000:
            raise ValueError('В IPA слишком много файлов.')
        names = [name for name in archive.namelist()
                 if re.fullmatch(r'Payload/[^/]+\.app/Info\.plist', name)]
        if len(names) != 1:
            raise ValueError('В IPA должен быть один основной Payload/*.app/Info.plist.')
        info = archive.getinfo(names[0])
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ValueError('Info.plist не может быть ссылкой.')
        if info.file_size > 8 * 1024 * 1024:
            raise ValueError('Info.plist слишком большой.')
        with archive.open(info) as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError('Info.plist слишком большой.')
        data = plistlib.loads(raw)
    if not isinstance(data,dict) or not isinstance(data.get('CFBundleIdentifier'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.\-]{0,254}',data['CFBundleIdentifier']):
        raise ValueError('В IPA отсутствует корректный CFBundleIdentifier.')
    return Ipa(path.resolve(), str(data.get('CFBundleDisplayName') or data.get('CFBundleName') or path.stem),
               str(data['CFBundleIdentifier']), str(data.get('CFBundleShortVersionString', '—')),
               str(data.get('MinimumOSVersion', '—')), path.stat().st_size)


def library_folder() -> Path:
    # Keep writable state outside the executable's installation directory.
    base = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'GG IPA'
    base.mkdir(parents=True, exist_ok=True)
    folder = base / 'Library'
    folder.mkdir(exist_ok=True)
    return folder
