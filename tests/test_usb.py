import asyncio
import threading
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from ggapp import usb
from ggapp.core import Ipa


class Client:
    all_values = {'ProductVersion': '18.0', 'DeviceName': 'Test phone'}
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        pass


class UsbTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_usb_devices_are_listed(self):
        devices = [SimpleNamespace(serial='usb-id', connection_type='USB'),
                   SimpleNamespace(serial='wifi-id', connection_type='Network')]
        with patch.object(usb.usbmux, 'list_devices', AsyncMock(return_value=devices)), \
             patch.object(usb, 'create_using_usbmux', AsyncMock(return_value=Client())) as connect:
            result = await usb.list_devices()
            self.assertEqual([x['udid'] for x in result], ['usb-id'])
            connect.assert_awaited_once_with(serial='usb-id', connection_type='USB', autopair=False)

    async def test_no_driver_error_has_actionable_message(self):
        with patch.object(usb.usbmux, 'list_devices', AsyncMock(side_effect=OSError('no service'))):
            with self.assertRaisesRegex(RuntimeError, 'Apple Devices'):
                await usb.list_devices()

    async def test_install_targets_exact_udid_and_checks_result(self):
        ipa = Ipa(Path('test.ipa'), 'Test', 'test.app', '1.0', '16.0', 100)
        proxy = AsyncMock()
        proxy.get_apps.return_value = {'test.app': {'CFBundleShortVersionString': '1.0'}}
        proxy.__aenter__.return_value = proxy
        with patch.object(usb, 'inspect_ipa', return_value=ipa), \
             patch.object(usb, 'create_using_usbmux', AsyncMock(return_value=Client())) as connect, \
             patch.object(usb,'upload_and_install',AsyncMock()) as upload, \
             patch.object(usb, 'InstallationProxyService', return_value=proxy):
            result = await usb.install_ipa('selected-id', ipa, threading.Event(), lambda _: None)
            self.assertEqual(result, 'Test')
            connect.assert_awaited_once_with(serial='selected-id', connection_type='USB', pair_timeout=60)
            upload.assert_awaited_once()
            proxy.get_apps.assert_awaited_once_with(bundle_identifiers=['test.app'])

    async def test_ios_rejection_does_not_report_success(self):
        ipa = Ipa(Path('test.ipa'), 'Test', 'test.app', '1.0', '16.0', 100)
        proxy = AsyncMock()
        proxy.__aenter__.return_value = proxy
        with patch.object(usb, 'inspect_ipa', return_value=ipa), \
             patch.object(usb, 'create_using_usbmux', AsyncMock(return_value=Client())), \
             patch.object(usb,'upload_and_install',AsyncMock(side_effect=ValueError('ApplicationVerificationFailed synthetic-private-payload'))), \
             patch.object(usb, 'InstallationProxyService', return_value=proxy):
            with self.assertRaisesRegex(RuntimeError, 'ApplicationVerificationFailed'):
                await usb.install_ipa('id', ipa, threading.Event(), lambda _: None)
            proxy.get_apps.assert_not_awaited()

    async def test_streaming_transfer_bounds_memory_reports_bytes_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'large.ipa'
            with target.open('wb') as stream:
                stream.truncate(10*1024*1024+1)
            ipa=Ipa(target,'Fixture','fixture','1','16',target.stat().st_size)
            afc=AsyncMock()
            afc.__aenter__.return_value=afc
            afc.fopen.return_value=7
            sizes=[]
            async def write(handle,chunk):
                self.assertEqual(handle,7)
                sizes.append(len(chunk))
            afc.fwrite.side_effect=write
            proxy=AsyncMock()
            progress=[]
            with patch.object(usb,'AfcService',return_value=afc),patch.object(Path,'read_bytes',side_effect=AssertionError('Whole-file read forbidden')):
                await usb.upload_and_install(Client(),proxy,ipa,progress.append)
            self.assertEqual(sum(sizes),ipa.size)
            self.assertLessEqual(max(sizes),4*1024*1024)
            self.assertEqual(progress[-1],{'stage':'upload','bytes':ipa.size,'total':ipa.size})
            remote=proxy.send_package.await_args.args[3]
            self.assertTrue(remote.startswith('/PublicStaging/GGIPA/') and remote.endswith('.ipa'))
            afc.rm_single.assert_awaited_once_with(remote,force=True)
            afc.fclose.assert_awaited_once_with(7)

    async def test_failed_transfer_never_dispatches_install_and_removes_partial(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'test.ipa'
            target.write_bytes(b'fixture')
            afc=AsyncMock()
            afc.__aenter__.return_value=afc
            afc.fwrite.side_effect=OSError('synthetic-private-payload')
            proxy=AsyncMock()
            with patch.object(usb,'AfcService',return_value=afc),self.assertRaises(OSError):
                await usb.upload_and_install(Client(),proxy,Ipa(target,'Fixture','fixture','1','16',7),lambda _:None)
            proxy.send_package.assert_not_awaited()
            afc.rm_single.assert_awaited_once()

    async def test_arbitrary_usb_exception_is_not_shown_to_user(self):
        ipa=Ipa(Path('test.ipa'),'Fixture','fixture','1','16',7)
        with patch.object(usb,'inspect_ipa',return_value=ipa),patch.object(usb,'create_using_usbmux',AsyncMock(side_effect=RuntimeError('synthetic-secret-url?token=private'))):
            with self.assertRaises(RuntimeError) as error:
                await usb.install_ipa('fixture',ipa,threading.Event(),lambda _:None)
            self.assertNotIn('private',str(error.exception))

    def test_ios_version_padding(self):
        self.assertEqual(usb.version_tuple('16.0'), usb.version_tuple('16'))
        self.assertLess(usb.version_tuple('16.9'), usb.version_tuple('17'))

    async def test_cancel_during_pairing_stops_before_upload(self):
        ipa = Ipa(Path('test.ipa'), 'Test', 'test.app', '1.0', '16.0', 100)
        cancel = threading.Event()
        async def connect_then_cancel(*args, **kwargs):
            cancel.set()
            return Client()
        with patch.object(usb, 'inspect_ipa', return_value=ipa), \
             patch.object(usb, 'create_using_usbmux', side_effect=connect_then_cancel), \
             patch.object(usb, 'upload_and_install', AsyncMock()) as upload:
            with self.assertRaises(usb.Cancelled):
                await usb.install_ipa('selected-id', ipa, cancel, lambda _: None)
            upload.assert_not_awaited()

    async def test_upload_rejects_symlink_ipa_before_open(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'test.ipa'
            target.write_bytes(b'fixture')
            afc = AsyncMock()
            afc.__aenter__.return_value = afc
            afc.fopen.return_value = 7
            proxy = AsyncMock()
            with patch.object(usb, 'AfcService', return_value=afc), \
                 patch.object(Path, 'is_symlink', return_value=True), \
                 self.assertRaises(usb.InstallationError):
                await usb.upload_and_install(Client(), proxy, Ipa(target, 'Fixture', 'fixture', '1', '16', 7), lambda _: None)
            proxy.send_package.assert_not_awaited()
            afc.rm_single.assert_awaited_once()
