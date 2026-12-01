"""Credential-free GitHub release checks and verified staged updates."""
import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PySide6.QtCore import QObject, Signal, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from .release import VERSION, UPDATE_REPOSITORY, UPDATE_PUBLIC_KEY


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})(?:\.(0|[1-9][0-9]{0,2}))?', value):
        raise ValueError('Некорректная версия обновления.')
    parts = [int(part) for part in value.split('.')]
    return tuple((parts + [0])[:3])


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Повторяющееся поле метаданных.')
        result[key] = value
    return result


def verify_manifest(body, key, *, current=VERSION, expected=None, now=None):
    """Verify exact signed bytes, repository, platform, age, version and package digest."""
    try:
        if len(body) > 65536:
            raise ValueError()
        envelope = json.loads(body, object_pairs_hook=no_duplicates)
        if not isinstance(envelope, dict) or set(envelope) != {'payload', 'signature'}:
            raise ValueError()
        payload = base64.b64decode(envelope['payload'], validate=True)
        signature = base64.b64decode(envelope['signature'], validate=True)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(signature, payload)
        data = json.loads(payload, object_pairs_hook=no_duplicates)
        if not isinstance(data, dict) or type(data.get('schema')) is not int or data.get('schema') != 1 or data.get('app') != 'ggstore' or data.get('repository') != UPDATE_REPOSITORY or data.get('platform') != 'windows-x64':
            raise ValueError()
        version = data['version']
        parsed = version_tuple(version)
        if parsed < version_tuple(current) or expected is not None and version != expected:
            raise ValueError()
        now = now or datetime.now(timezone.utc)
        issued = datetime.fromisoformat(data['issued_at'])
        expires = datetime.fromisoformat(data['expires_at'])
        if issued.utcoffset() != timedelta(0) or expires.utcoffset() != timedelta(0) or not issued <= now + timedelta(minutes=5) or not now < expires or not timedelta(0) < expires - issued <= timedelta(days=31):
            raise ValueError()
        if type(data.get('size')) is not int or not 0 < data['size'] <= 1024**3 or not isinstance(data.get('sha256'), str) or not re.fullmatch('[a-f0-9]{64}', data['sha256']):
            raise ValueError()
        if data.get('filename') != f'GGStore-{version}-windows-x64.zip':
            raise ValueError()
        return {key: data[key] for key in ('version', 'filename', 'size', 'sha256', 'expires_at')}
    except Exception:
        raise ValueError('Не удалось подтвердить подпись, срок действия или версию обновления. Установка не выполнялась.') from None


def _valid_github_https(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443) or parsed.fragment:
            return None
        return parsed
    except ValueError:
        return None


def allowed_manifest_url(url, version):
    parsed = _valid_github_https(url)
    if parsed is None:
        return False
    if parsed.hostname == 'github.com':
        return parsed.path == f'/{UPDATE_REPOSITORY}/releases/download/v{version}/ggstore-update.json'
    return parsed.hostname in ('release-assets.githubusercontent.com', 'objects.githubusercontent.com')


def allowed_archive_url(url, version, filename):
    parsed = _valid_github_https(url)
    if parsed is None:
        return False
    if parsed.hostname == 'github.com':
        return parsed.path == f'/{UPDATE_REPOSITORY}/releases/download/v{version}/{filename}'
    return parsed.hostname in ('release-assets.githubusercontent.com', 'objects.githubusercontent.com')


def updates_root() -> Path:
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'GG IPA' / 'Updates'


def safe_extract_update(archive_path: Path, destination: Path, expected_sha256: str, expected_size: int) -> Path:
    """Verify ZIP size, SHA-256, entries and BUILD-PROVENANCE.json before staging."""
    if archive_path.is_symlink() or not archive_path.is_file():
        raise ValueError('Архив обновления должен быть обычным файлом.')
    if archive_path.stat().st_size != expected_size:
        raise ValueError('Размер скачанного обновления не совпадает с подписанными метаданными.')
    with archive_path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected_sha256:
            raise ValueError('Контрольная сумма скачанного обновления не совпадает.')
    destination.mkdir(parents=True, exist_ok=True)
    dest_root = destination.resolve()
    total_unpacked = 0
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > 20000:
            raise ValueError('В архиве обновления слишком много файлов.')
        for info in entries:
            name = info.filename
            if '\\' in name or ':' in name or name.startswith('/') or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError('Небезопасная запись в архиве обновления.')
            posix = PurePosixPath(name)
            if posix.is_absolute() or '..' in posix.parts or not posix.parts or posix.parts[0] != 'GGStore':
                raise ValueError('Архив обновления содержит недопустимый путь.')
            if info.is_dir() or name.endswith('/'):
                continue
            rel = PurePosixPath(*posix.parts[1:])
            if not rel.parts:
                continue
            if info.file_size > 256 * 1024 * 1024:
                raise ValueError('Файл в обновлении превышает допустимый размер.')
            target = (dest_root / Path(*rel.parts)).resolve()
            if not target.is_relative_to(dest_root):
                raise ValueError('Путь файла выходит за пределы каталога обновления.')
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with archive.open(info) as src, target.open('wb') as dst:
                while chunk := src.read(1024 * 1024):
                    written += len(chunk)
                    total_unpacked += len(chunk)
                    if written > 256 * 1024 * 1024 or total_unpacked > 1024 * 1024 * 1024:
                        raise ValueError('Распакованный размер обновления превышает допустимый предел.')
                    dst.write(chunk)
    exe = dest_root / 'GGStore.exe'
    prov_path = dest_root / 'BUILD-PROVENANCE.json'
    if not exe.is_file() or not prov_path.is_file():
        raise ValueError('В обновлении отсутствуют обязательные файлы приложения.')
    provenance = json.loads(prov_path.read_text('utf-8'))
    expected_files = provenance.get('files')
    if not isinstance(expected_files, dict):
        raise ValueError('Некорректный BUILD-PROVENANCE.json в обновлении.')
    actual_files = {p.relative_to(dest_root).as_posix(): p for p in dest_root.rglob('*') if p.is_file()}
    if set(actual_files) != set(expected_files) | {'BUILD-PROVENANCE.json'}:
        raise ValueError('Состав файлов обновления не соответствует BUILD-PROVENANCE.json.')
    for rel_path, expected_digest in expected_files.items():
        with actual_files[rel_path].open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected_digest:
                raise ValueError('Контрольная сумма файла в обновлении не совпадает: ' + rel_path)
    return dest_root


def _wait_for_pid(pid: int, timeout_ms: int = 30000) -> None:
    if os.name != 'nt' or pid <= 0:
        return
    kernel = ctypes.WinDLL('kernel32.dll', use_last_error=True, winmode=0x800)
    handle = kernel.OpenProcess(0x00100000, False, int(pid))
    if not handle:
        return
    try:
        kernel.WaitForSingleObject(handle, int(timeout_ms))
    finally:
        kernel.CloseHandle(handle)


def _spawn_detached(args: list[str], cwd: Path | None = None) -> None:
    flags = 0x00000008 | 0x00000200 if os.name == 'nt' else 0
    subprocess.Popen(args, cwd=str(cwd) if cwd else None, close_fds=True, creationflags=flags)


def apply_staged_update(old_pid: int, target_dir: Path, source_dir: Path, launch: bool = True) -> None:
    """Atomically swap target_dir with verified staged source_dir, rolling back on failure."""
    import time
    target = Path(target_dir)
    source = Path(source_dir)
    if not target.is_absolute() or not source.is_absolute() or target.is_symlink() or source.is_symlink():
        raise ValueError('Некорректные пути обновления.')
    if not source.resolve().is_relative_to(updates_root().resolve()):
        raise ValueError('Источник обновления находится вне доверенного каталога.')
    if not (source / 'GGStore.exe').is_file() or not (target / 'GGStore.exe').is_file():
        raise ValueError('Исполняемый файл приложения не найден.')
    _wait_for_pid(old_pid, 30000)
    backup = target.parent / f'{target.name}.backup-{uuid.uuid4().hex[:12]}'
    last_error = None
    for _ in range(15):
        try:
            os.replace(target, backup)
            last_error = None
            break
        except OSError as error:
            last_error = error
            time.sleep(0.5)
    if last_error is not None:
        if launch:
            _spawn_detached([str(target / 'GGStore.exe')], cwd=target)
        raise RuntimeError('Не удалось заменить файлы приложения. Закройте все копии GGStore и повторите.') from last_error
    try:
        shutil.copytree(source, target, symlinks=False)
        if not (target / 'GGStore.exe').is_file():
            raise RuntimeError('Отсутствует GGStore.exe после копирования.')
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        os.replace(backup, target)
        if launch:
            _spawn_detached([str(target / 'GGStore.exe')], cwd=target)
        raise
    if launch:
        _spawn_detached([str(target / 'GGStore.exe'), '--cleanup-update', str(source.parent), str(backup), str(os.getpid())], cwd=target)


def cleanup_update_artifacts(staging_root: Path, backup_dir: Path, helper_pid: int) -> None:
    """Best-effort post-restart removal of staging folder and backup directory."""
    _wait_for_pid(helper_pid, 15000)
    root_updates = updates_root().resolve()
    try:
        resolved_stage = staging_root.resolve()
        if not staging_root.is_symlink() and resolved_stage.is_relative_to(root_updates) and resolved_stage != root_updates and staging_root.name.startswith('staging-'):
            shutil.rmtree(resolved_stage, ignore_errors=True)
    except Exception:
        pass
    try:
        if not backup_dir.is_symlink() and '.backup-' in backup_dir.name:
            if getattr(sys, 'frozen', False):
                expected_parent = Path(sys.executable).resolve().parent.parent
                if backup_dir.resolve().parent != expected_parent:
                    return
            shutil.rmtree(backup_dir, ignore_errors=True)
    except Exception:
        pass


def launch_staged_updater(payload_dir: Path, target_dir: Path) -> None:
    exe = payload_dir / 'GGStore.exe'
    _spawn_detached([str(exe), '--apply-update', '--pid', str(os.getpid()), '--target', str(target_dir), '--source', str(payload_dir)], cwd=payload_dir)


class UpdateChecker(QObject):
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.manager = QNetworkAccessManager(self)
        self.reply = None
        self.generation = 0
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self.fail('Проверка обновлений заняла больше 25 секунд. Попробуйте позже.'))

    def cancel(self):
        self.generation += 1
        self.deadline.stop()
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()

    def fail(self, message):
        self.cancel()
        self.failed.emit(message)

    def check(self):
        self.cancel()
        self.deadline.start(25000)
        self.request(f'https://api.github.com/repos/{UPDATE_REPOSITORY}/releases/latest', self.release_loaded)

    def request(self, url, callback, *, version=None, redirects=0):
        generation = self.generation
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(10000)
        request.setRawHeader(b'User-Agent', b'GGStore-update-check')
        request.setRawHeader(b'Accept', b'application/json')
        for attribute, value in ((QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy),
                                 (QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual),
                                 (QNetworkRequest.Attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)):
            request.setAttribute(attribute, value)
        reply = self.manager.get(request)
        self.reply = reply
        limit = 65536 if version else 512 * 1024
        reply.setReadBufferSize(limit + 1)
        body = bytearray()

        def consume():
            if generation != self.generation:
                reply.readAll()
                return
            body.extend(bytes(reply.readAll()))
            if len(body) > limit:
                self.fail('Ответ сервера обновлений слишком большой. Обновление остановлено.')

        def finish():
            consume()
            if generation == self.generation:
                self.reply = None
                status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                redirect = reply.attribute(QNetworkRequest.Attribute.RedirectionTargetAttribute)
                if status in (301, 302, 303, 307, 308) and version and redirect and redirects < 3:
                    target = reply.url().resolved(redirect).toString()
                    if allowed_manifest_url(target, version):
                        self.request(target, callback, version=version, redirects=redirects + 1)
                    else:
                        self.fail('Сервер направил запрос за пределы разрешённых адресов обновления.')
                elif status == 404:
                    self.fail('Подготовленный публичный релиз пока недоступен. Репозиторий на GitHub может быть приватным или релиз ещё не опубликован.')
                elif reply.error() != QNetworkReply.NetworkError.NoError or status != 200:
                    self.fail('GitHub не завершил проверку. Проверьте сеть или повторите позже.')
                else:
                    callback(bytes(body))
            reply.deleteLater()

        reply.readyRead.connect(consume)
        reply.finished.connect(finish)

    def release_loaded(self, body):
        try:
            data = json.loads(body, object_pairs_hook=no_duplicates)
            if data.get('draft') is not False or data.get('prerelease') is not False:
                raise ValueError()
            tag = data['tag_name']
            if not isinstance(tag, str) or not tag.startswith('v'):
                raise ValueError()
            version = tag[1:]
            version_tuple(version)
            expected = f'https://github.com/{UPDATE_REPOSITORY}/releases/download/v{version}/ggstore-update.json'
            assets = data['assets']
            if not isinstance(assets, list) or len(assets) > 100 or not any(isinstance(asset, dict) and asset.get('name') == 'ggstore-update.json' and asset.get('browser_download_url') == expected for asset in assets):
                raise ValueError()
            asset_urls = {asset['name']: asset.get('browser_download_url') for asset in assets if isinstance(asset, dict) and isinstance(asset.get('name'), str)}
            if not UPDATE_PUBLIC_KEY:
                self.fail('Ключ проверки обновлений ещё не настроен в этой сборке.')
                return
        except (ValueError, TypeError, KeyError, AttributeError):
            self.fail('Релиз ещё не подготовлен для проверяемого обновления: нужны подписанные метаданные ggstore-update.json.')
            return

        def verified(body):
            try:
                result = verify_manifest(body, UPDATE_PUBLIC_KEY, expected=version)
            except ValueError as error:
                self.fail(str(error))
            else:
                self.deadline.stop()
                expected_archive = f'https://github.com/{UPDATE_REPOSITORY}/releases/download/v{version}/{result["filename"]}'
                download_url = expected_archive if asset_urls.get(result['filename']) == expected_archive else None
                self.result.emit(dict(
                    result,
                    newer=version_tuple(version) > version_tuple(VERSION),
                    release_url=f'https://github.com/{UPDATE_REPOSITORY}/releases/tag/v{version}',
                    download_url=download_url,
                ))

        self.request(expected, verified, version=version)


class UpdateDownloader(QObject):
    progress = Signal(int, int)
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.manager = QNetworkAccessManager(self)
        self.reply = None
        self.generation = 0
        self.stream = None
        self.staging = None
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self.fail('Скачивание обновления заняло слишком много времени.'))

    def _cleanup_staging(self):
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        if self.staging is not None:
            shutil.rmtree(self.staging, ignore_errors=True)
            self.staging = None

    def cancel(self):
        self.generation += 1
        self.deadline.stop()
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()
        self._cleanup_staging()

    def fail(self, message):
        self.cancel()
        self.failed.emit(message)

    def download(self, info):
        self.cancel()
        url = info.get('download_url') or ''
        version = info.get('version') or ''
        filename = info.get('filename') or ''
        expected_size = info.get('size') or 0
        expected_sha = info.get('sha256') or ''
        if not allowed_archive_url(url, version, filename) or type(expected_size) is not int or expected_size <= 0:
            self.failed.emit('Некорректная ссылка или размер архива обновления.')
            return
        self.staging = updates_root() / f'staging-{uuid.uuid4().hex[:12]}'
        self.staging.mkdir(parents=True, exist_ok=True)
        self.deadline.start(10 * 60 * 1000)
        self._request(url, version, filename, expected_size, expected_sha, redirects=0)

    def _request(self, url, version, filename, expected_size, expected_sha, *, redirects):
        generation = self.generation
        partial = self.staging / 'package.zip.partial'
        partial.unlink(missing_ok=True)
        self.stream = partial.open('wb')
        hasher = hashlib.sha256()
        received = 0
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(30000)
        request.setRawHeader(b'User-Agent', b'GGStore-update-download')
        for attribute, value in ((QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy),
                                 (QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual),
                                 (QNetworkRequest.Attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)):
            request.setAttribute(attribute, value)
        reply = self.manager.get(request)
        self.reply = reply
        reply.setReadBufferSize(1024 * 1024)

        def consume():
            nonlocal received
            if generation != self.generation or self.stream is None:
                reply.readAll()
                return
            chunk = bytes(reply.readAll())
            if not chunk:
                return
            received += len(chunk)
            if received > expected_size:
                self.fail('Размер скачиваемого обновления превышает заявленный.')
                return
            self.stream.write(chunk)
            hasher.update(chunk)
            self.progress.emit(received, expected_size)

        def finish():
            consume()
            if generation != self.generation:
                reply.deleteLater()
                return
            self.reply = None
            if self.stream is not None:
                self.stream.close()
                self.stream = None
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            redirect = reply.attribute(QNetworkRequest.Attribute.RedirectionTargetAttribute)
            reply.deleteLater()
            if status in (301, 302, 303, 307, 308) and redirect and redirects < 3:
                target = reply.url().resolved(redirect).toString()
                if allowed_archive_url(target, version, filename):
                    self._request(target, version, filename, expected_size, expected_sha, redirects=redirects + 1)
                else:
                    self.fail('Сервер направил скачивание за пределы разрешённых адресов.')
                return
            if reply.error() != QNetworkReply.NetworkError.NoError or status != 200:
                self.fail('Не удалось скачать архив обновления с GitHub.')
                return
            if received != expected_size or hasher.hexdigest() != expected_sha:
                self.fail('Скачанный архив обновления повреждён или не прошёл проверку подлинности.')
                return
            archive = self.staging / 'package.zip'
            os.replace(partial, archive)
            try:
                payload = safe_extract_update(archive, self.staging / 'payload', expected_sha, expected_size)
                archive.unlink(missing_ok=True)
            except ValueError as error:
                self.fail(str(error))
                return
            self.deadline.stop()
            self.staging = None  # Ownership passes to the staged updater & cleanup helper.
            self.ready.emit(payload)

        reply.readyRead.connect(consume)
        reply.finished.connect(finish)
