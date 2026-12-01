from __future__ import annotations

import asyncio
import plistlib
import re
import uuid
from contextlib import suppress
from threading import Event
from pymobiledevice3 import usbmux
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services.installation_proxy import InstallationProxyService
from pymobiledevice3.services.springboard import SpringBoardServicesService
from pymobiledevice3.services.afc import AfcService

from .core import Ipa, inspect_ipa
from .store import Cancelled


class InstallationError(RuntimeError):
    """An explicitly constructed public error, never a dependency payload."""


def version_tuple(text):
    try:
        parts = [int(x) for x in text.split('.')]
        return tuple((parts + [0, 0, 0])[:3])
    except ValueError:
        return None


async def list_devices():
    try:
        devices = await asyncio.wait_for(usbmux.list_devices(), timeout=12)
    except Exception as error:
        raise RuntimeError('Служба подключения Apple USB недоступна. Одного USB-драйвера недостаточно. '
                           'Откройте Apple Devices или iTunes и проверьте, виден ли там iPhone. '
                           'Если нет — установите или восстановите Apple Devices из Microsoft Store, '
                           'затем переподключите разблокированный телефон и подтвердите доверие.') from error
    result = []
    for device in devices:
        if device.connection_type != 'USB':
            continue
        try:
            client = await asyncio.wait_for(create_using_usbmux(
                serial=device.serial, connection_type='USB', autopair=False), 12)
            async with client:
                result.append({'udid': device.serial,
                               'name': client.all_values.get('DeviceName', 'iPhone'),
                               'version': client.all_values.get('ProductVersion', '—')})
        except Exception:
            # Keep unpaired devices selectable so the installation flow can request trust.
            result.append({'udid': device.serial, 'name': 'iPhone · требуется доверие', 'version': '—'})
    return result


def inventory_entry(bundle, entry):
    """Retain display fields only; iTunesMetadata can contain account data."""
    metadata = entry.get('iTunesMetadata', {})
    if isinstance(metadata, bytes):
        try:
            metadata = plistlib.loads(metadata) if len(metadata) <= 1024*1024 else {}
        except Exception:
            metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    identifier = str(metadata.get('itemId') or entry.get('iTunesStoreID') or '')
    if not re.fullmatch('[1-9][0-9]{0,18}', identifier):
        identifier = None
    return {'id': identifier, 'bundleID': str(bundle)[:255],
            'name': str(entry.get('CFBundleDisplayName') or entry.get('CFBundleName') or bundle)[:300],
            'version': str(entry.get('CFBundleShortVersionString') or '')[:80],
            'deviceState': 'offloaded' if entry.get('IsDemotedApp') is True else
                           'pending' if entry.get('IsPlaceholder') is True else 'installed'}


async def list_device_apps(udid):
    client = await create_using_usbmux(serial=udid, connection_type='USB', autopair=False)
    async with client:
        async with InstallationProxyService(client) as proxy:
            entries = await proxy.lookup({'ApplicationType': 'User', 'ShowPlaceholders': True, 'ReturnAttributes': [
                'CFBundleIdentifier', 'CFBundleDisplayName', 'CFBundleName',
                'CFBundleShortVersionString', 'iTunesMetadata', 'iTunesStoreID',
                'IsDemotedApp', 'IsPlaceholder']})
        apps = [inventory_entry(bundle, entry) for bundle, entry in entries.items()
                if isinstance(entry, dict)]
        async def read_icons():
            total = 0
            async with SpringBoardServicesService(client) as springboard:
                for app in sorted(apps, key=lambda a: str(a.get('id')) != '6742457200'):
                    try:
                        data = await springboard.get_icon_pngdata(app['bundleID'])
                    except Exception:
                        continue
                    if isinstance(data, bytes) and 0 < len(data) <= 512*1024:
                        total += len(data)
                        if total > 16*1024*1024:
                            break
                        app['iconPNG'] = data
        try:
            await asyncio.wait_for(read_icons(), 10)
        except Exception:
            pass  # Keep the inventory and any icons already read; public artwork remains a fallback.
    return apps


async def upload_and_install(client,proxy,ipa,status):
    """Stream a bounded chunk to AFC instead of holding the entire IPA in RAM."""
    remote='/PublicStaging/GGIPA/'+uuid.uuid4().hex+'.ipa'
    async with AfcService(client) as afc:
        try:
            await asyncio.wait_for(afc.makedirs('/PublicStaging/GGIPA'),30)
            handle=await asyncio.wait_for(afc.fopen(remote,'w'),30)
            try:
                sent=0
                if ipa.path.is_symlink():
                    raise InstallationError('IPA изменился во время передачи. Установка остановлена.')
                with ipa.path.open('rb') as stream:
                    while chunk:=stream.read(4*1024*1024):
                        if sent+len(chunk)>ipa.size:
                            raise InstallationError('IPA изменился во время передачи. Установка остановлена.')
                        await asyncio.wait_for(afc.fwrite(handle,chunk),60)
                        sent+=len(chunk)
                        status({'stage':'upload','bytes':sent,'total':ipa.size})
                if sent!=ipa.size:
                    raise InstallationError('IPA изменился во время передачи. Установка остановлена.')
            finally:
                with suppress(Exception):
                    await asyncio.wait_for(afc.fclose(handle),5)
            await asyncio.wait_for(proxy.send_package('Install',{},lambda percent:
                status({'stage':'install','percent':percent}),remote),600)
        finally:
            with suppress(Exception):
                await asyncio.wait_for(afc.rm_single(remote,force=True),5)


async def install_ipa(udid: str, ipa: Ipa, cancel: Event, status):
    current = inspect_ipa(ipa.path)
    if current.bundle != ipa.bundle or current.version != ipa.version or current.size != ipa.size:
        raise InstallationError('IPA изменился после выбора. Обновите библиотеку и выберите файл заново.')
    if cancel.is_set():
        raise Cancelled('Установка отменена до передачи файла.')
    status('Подключение к выбранному iPhone. Подтвердите доверие на экране телефона…')
    try:
        client = await asyncio.wait_for(create_using_usbmux(
            serial=udid, connection_type='USB', pair_timeout=60), timeout=80)
        async with client:
            if cancel.is_set():
                raise Cancelled('Установка отменена до передачи файла.')
            minimum = version_tuple(current.minimum_ios)
            actual = version_tuple(client.all_values.get('ProductVersion', ''))
            if minimum and actual and actual < minimum:
                raise InstallationError('Версия iOS не соответствует минимальным требованиям приложения.')
            status({'stage':'upload'})
            async with InstallationProxyService(client) as proxy:
                await upload_and_install(client,proxy,current,status)
            status({'stage':'verify_install'})
            async with InstallationProxyService(client) as proxy:
                installed = await asyncio.wait_for(proxy.get_apps(bundle_identifiers=[current.bundle]),30)
            entry = installed.get(current.bundle)
            if not entry:
                raise InstallationError('iOS завершила запрос, но приложение не найдено при проверке. Проверьте iPhone.')
            installed_version = entry.get('CFBundleShortVersionString')
            if installed_version and current.version != '—' and installed_version != current.version:
                raise InstallationError('После установки обнаружена другая версия. Проверьте iPhone.')
    except (InstallationError, Cancelled):
        raise
    except Exception as error:
        # Never copy arbitrary dependency exceptions (paths, device identifiers or
        # protocol payloads) into a user-visible error or diagnostic report.
        reason=next((code for code in ('ApplicationVerificationFailed','BundleVerificationFailed',
            'DeviceOutOfSpace','DeviceLocked','InstallProhibited') if code in str(error)),None)
        raise RuntimeError(('iOS отклонила установку: '+reason+'. ' if reason else 'Не удалось подтвердить установку. ')+
            'Проверьте iPhone, свободное место, доверие компьютеру и Apple Account. Автоматический повтор не выполнялся.') from None
    return current.name
