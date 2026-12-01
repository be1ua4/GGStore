import json
import plistlib
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock

from ggapp import workflow
from ggapp.store import Cancelled, StoreError


def package(path, bundle='fixture.app'):
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('Payload/App.app/Info.plist', plistlib.dumps({
            'CFBundleIdentifier': bundle, 'CFBundleDisplayName': 'Fixture app',
            'CFBundleShortVersionString': '1.2', 'MinimumOSVersion': '16.0'}))


class WorkflowTests(unittest.TestCase):
    def run_flow(self, folder, *, account='fixture@example.com', actual=None, bundle='fixture.app', cancel_after=False, installer=None):
        cancel = threading.Event()
        calls, stages = [], []
        def store(*args):
            calls.append(args)
            if args == ('auth', 'info'):
                return [{'success': True, 'email': actual or account}]
            self.assertEqual(args[0], 'download')
            package(Path(args[args.index('--output')+1]), bundle)
            if cancel_after:
                cancel.set()
            return [{'success': True}]
        install = installer or AsyncMock(return_value='Fixture app')
        result = workflow.install_owned_app({'id': 42, 'name': 'Fixture app', 'bundleID': 'fixture.app'},
            {'udid': 'selected-phone', 'name': 'Test phone'}, account, folder, store,
            cancel, lambda _: None, stages.append, installer=install)
        return result, calls, stages, install

    def test_one_action_downloads_verifies_and_installs_exact_phone(self):
        with tempfile.TemporaryDirectory() as folder:
            result, calls, stages, install = self.run_flow(folder)
            self.assertEqual([call[0] for call in calls], ['auth', 'download'])
            self.assertEqual(stages, ['checking', 'download', 'validating', 'install'])
            self.assertEqual(install.await_args.args[0], 'selected-phone')
            self.assertEqual(install.await_args.args[1].bundle, 'fixture.app')
            self.assertEqual(result['version'], '1.2')

    def test_valid_cache_reused_only_for_same_account(self):
        with tempfile.TemporaryDirectory() as folder:
            self.run_flow(folder)
            _, calls, _, _ = self.run_flow(folder)
            self.assertEqual(len(calls), 1)
            _, other_calls, _, _ = self.run_flow(folder, account='other@example.com')
            self.assertEqual(len(other_calls), 2)
            self.assertNotEqual(workflow.cache_file(folder, 'fixture@example.com', 42),
                                workflow.cache_file(folder, 'other@example.com', 42))

    def test_changed_account_never_downloads_or_installs(self):
        with tempfile.TemporaryDirectory() as folder:
            install = AsyncMock()
            with self.assertRaises(StoreError) as result:
                self.run_flow(folder, actual='other@example.com', installer=install)
            self.assertEqual(result.exception.code, 'account_changed')
            install.assert_not_awaited()

    def test_cancel_after_download_never_installs_or_publishes_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            install = AsyncMock()
            with self.assertRaises(Cancelled):
                self.run_flow(folder, cancel_after=True, installer=install)
            install.assert_not_awaited()
            self.assertFalse(workflow.cache_file(folder, 'fixture@example.com', 42).exists())

    def test_different_bundle_never_reaches_phone(self):
        with tempfile.TemporaryDirectory() as folder:
            install = AsyncMock()
            with self.assertRaisesRegex(ValueError, 'не соответствует'):
                self.run_flow(folder, bundle='wrong.app', installer=install)
            install.assert_not_awaited()

    def test_device_failure_does_not_retry_or_claim_success(self):
        with tempfile.TemporaryDirectory() as folder:
            install = AsyncMock(side_effect=RuntimeError('iOS rejected fixture'))
            with self.assertRaises(RuntimeError):
                self.run_flow(folder, installer=install)
            install.assert_awaited_once()
