import json
import plistlib
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from ggapp import core


class CoreTests(unittest.TestCase):
    def test_numeric_id_and_apple_link_only(self):
        self.assertEqual(core.app_id('12345'), '12345')
        self.assertEqual(core.app_id('https://apps.apple.com/us/app/example/id12345?x=1'), '12345')
        for value in ('0', '-1', '123 & calc', '1٢3', 'https://evil.example/id123', 'https://apps.apple.com.evil/id123'):
            with self.assertRaises(ValueError):
                core.app_id(value)

    def test_json_after_prompts_and_ansi(self):
        text = 'enter password: ***\r\n\x1b[32m' + json.dumps({'success': True}) + '\x1b[0m\r\n'
        self.assertEqual(core.json_events(text), [{'success': True}])

    def test_account_metadata_cannot_request_a_secret(self):
        text=json.dumps({'name':'enter password: ', 'email':'enter 2FA code: '})
        self.assertFalse(any(pattern.search(text) for _,pattern in core.PROMPTS))

    def test_binary_plist_and_invalid_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'test.ipa'
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('Payload/Example.app/Info.plist', plistlib.dumps({
                    'CFBundleIdentifier': 'test.example', 'CFBundleDisplayName': 'Пример',
                    'CFBundleShortVersionString': '1.2', 'MinimumOSVersion': '16.0',
                }, fmt=plistlib.FMT_BINARY))
            ipa = core.inspect_ipa(target)
            self.assertEqual((ipa.name, ipa.bundle, ipa.version), ('Пример', 'test.example', '1.2'))
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('../Info.plist', b'bad')
            with self.assertRaises(ValueError):
                core.inspect_ipa(target)

    def test_modified_executable_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'upstream').mkdir()
            executable = root / 'tool.exe'
            executable.write_bytes(b'changed')
            (root / 'upstream/engine-integrity.json').write_text(json.dumps({'executable_sha256': 'wrong'}))
            with patch.object(core, 'ROOT', root), patch.object(core, 'IPATOOL', executable):
                with self.assertRaisesRegex(RuntimeError, 'Контрольная сумма'):
                    core.verify_ipatool()

    def test_plist_root_and_bundle_identifier_are_validated(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'bad.ipa'
            for value in (['not','a','dictionary'],{'CFBundleIdentifier':['invalid']},
                          {'CFBundleIdentifier':'../outside'},{'CFBundleIdentifier':'x'*256}):
                with zipfile.ZipFile(target,'w') as archive:
                    archive.writestr('Payload/App.app/Info.plist',plistlib.dumps(value))
                with self.subTest(value=value),self.assertRaises(ValueError):
                    core.inspect_ipa(target)

    def test_symlink_plist_and_oversized_uncompressed_plist_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'symlink-plist.ipa'
            with zipfile.ZipFile(target, 'w') as archive:
                info = zipfile.ZipInfo('Payload/App.app/Info.plist')
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, plistlib.dumps({'CFBundleIdentifier': 'test.example'}))
            with self.assertRaises(ValueError):
                core.inspect_ipa(target)

            bomb = Path(folder) / 'oversized-plist.ipa'
            with zipfile.ZipFile(bomb, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('Payload/App.app/Info.plist', b'A' * (8 * 1024 * 1024 + 64))
            with self.assertRaises(ValueError):
                core.inspect_ipa(bomb)
