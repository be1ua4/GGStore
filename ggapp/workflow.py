"""One owned app -> validated download -> exact selected iPhone.

No purchase acquisition, app deletion, automatic reinstall retries or new login.
Only account-scoped, validated packages can be reused from our private cache.
"""
import asyncio
import hashlib
import os
import re
import tempfile
from pathlib import Path

from .core import inspect_ipa
from .store import Cancelled, StoreError
from .usb import install_ipa, list_devices, list_device_apps
from .history import DeviceHistory


def merge_apps(purchases, installed):
    """Phone presence is provenance, never proof of current-account ownership."""
    result = [dict(app, inPurchases=True, onDevice=False) for app in purchases]
    by_id = {str(app['id']): app for app in result if app.get('id')}
    by_bundle = {app['bundleID']: app for app in result if app.get('bundleID')}
    for entry in installed:
        identifier, bundle = entry.get('id'), entry.get('bundleID')
        match = by_id.get(str(identifier)) if identifier else None
        candidate = by_bundle.get(bundle)
        if match is None and candidate and (not identifier or str(candidate['id']) == str(identifier)):
            match = candidate
        if match is not None:
            match['onDevice'] = entry.get('deviceState') != 'previous'
            match['installedVersion'] = entry.get('version', '')
            match['deviceState'] = entry.get('deviceState','installed')
            if entry.get('iconPNG'):
                match['iconPNG'] = entry['iconPNG']
        else:
            match = dict(entry, inPurchases=False, onDevice=entry.get('deviceState') != 'previous')
            result.append(match)
            if identifier:
                by_id[str(identifier)] = match
            if bundle:
                by_bundle[bundle] = match
    return result


def account_from_events(events):
    account = next((event for event in reversed(events) if event.get('success') and event.get('email')), None)
    if not account:
        raise StoreError('Войдите в Apple Account ещё раз.', 'sign_in_required')
    return {'email': str(account['email']), 'name': str(account.get('name', ''))}


def app_events(events):
    event = next((event for event in reversed(events) if 'apps' in event), None)
    if event is None:
        raise RuntimeError('Не удалось получить список приложений. Повторите попытку.')
    return event


def cache_file(folder, email, identifier):
    identifier = str(identifier)
    if not re.fullmatch('[1-9][0-9]{0,18}', identifier):
        raise ValueError('Не удалось определить приложение. Обновите список.')
    key = hashlib.sha256(email.strip().casefold().encode('utf-8')).hexdigest()[:32]
    directory = Path(folder) / 'Accounts' / key
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f'{identifier}-iphone.ipa'
    if target.is_symlink():
        raise ValueError('Не удалось проверить сохранённый пакет.')
    return target


def validate_owned_package(path, app):
    package = inspect_ipa(path)
    expected = app.get('bundleID')
    if expected and package.bundle != expected:
        raise ValueError('Загруженный пакет не соответствует выбранному приложению. Установка остановлена.')
    return package


def install_owned_app(app, device, email, folder, store, cancel, status, phase,
                      *, fresh=False, installer=None):
    installer = installer or install_ipa
    if cancel.is_set():
        raise Cancelled('Операция отменена.')
    phase('checking')
    current = account_from_events(store('auth', 'info'))
    if current['email'].strip().casefold() != email.strip().casefold():
        raise StoreError('Аккаунт изменился. Обновите список приложений.', 'account_changed')
    target = cache_file(folder, email, app['id'])
    package = None
    if target.is_file() and not fresh:
        try:
            package = validate_owned_package(target, app)
        except Exception:
            # An invalid private cache entry is replaced only after a new
            # complete download has passed verification.
            package = None
    if package is None:
        phase('download')
        with tempfile.TemporaryDirectory(prefix='.download-', dir=target.parent) as temp:
            staged = Path(temp) / target.name
            store('download', '--app-id', str(app['id']), '--platform', 'iphone', '--output', str(staged))
            if cancel.is_set():
                raise Cancelled('Операция отменена.')
            phase('validating')
            validate_owned_package(staged, app)
            os.replace(staged, target)
        package = validate_owned_package(target, app)
    if cancel.is_set():
        raise Cancelled('Операция отменена.')
    phase('install')
    asyncio.run(installer(device['udid'], package, cancel, status))
    return {'app': str(app.get('name') or package.name), 'device': device['name'],
            'version': package.version}


async def probe_devices(cancel, inventories=None):
    async def snapshot():
        devices = await list_devices()
        for device in devices:
            if device['version'] == '—':
                continue
            if device['udid'] in (inventories or {}):
                device['apps'] = inventories[device['udid']]
                continue
            try:
                current = await asyncio.wait_for(list_device_apps(device['udid']), 25)
                try:
                    device['apps'] = DeviceHistory().observe(device['udid'],current)
                except Exception:
                    device['apps'] = current
                    device['historyError'] = True
                device['inventoryFresh'] = True
            except Exception:
                device['inventoryError'] = True
        return devices
    task = asyncio.create_task(snapshot())
    try:
        while not task.done():
            if cancel.is_set():
                raise Cancelled('Поиск устройства остановлен.')
            await asyncio.sleep(.1)
        return await task
    finally:
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
