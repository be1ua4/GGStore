import asyncio
import plistlib
import threading
import unittest
from unittest.mock import AsyncMock, patch

from ggapp import usb, workflow
from ggapp.gui import Window
from PySide6.QtWidgets import QApplication


class InventoryTests(unittest.TestCase):
    def test_metadata_is_reduced_and_unknown_store_id_stays_unknown(self):
        entry = usb.inventory_entry('test.bank', {
            'CFBundleDisplayName': 'Online',
            'iTunesMetadata': plistlib.dumps({'itemId': 6742457200, 'appleId': 'private@example.invalid'})})
        self.assertEqual(entry['id'], '6742457200')
        self.assertEqual(set(entry), {'id', 'bundleID', 'name', 'version','deviceState'})
        self.assertNotIn('private', repr(entry))
        for metadata in (b'broken', b'x'*(1024*1024+1), [], {'itemId': 'https://invalid'}):
            self.assertIsNone(usb.inventory_entry('enterprise.app', {'iTunesMetadata':metadata})['id'])

    def test_merge_identity_provenance_and_no_purchase_mutation(self):
        purchases = [{'id':1, 'bundleID':'a', 'name':'Account name', 'version':'2'}]
        installed = [{'id':'1', 'bundleID':'a', 'name':'Phone name', 'version':'1'},
                     {'id':'2', 'bundleID':'b', 'name':'Online'},
                     {'id':None, 'bundleID':'enterprise', 'name':'Internal'}]
        result = workflow.merge_apps(purchases, installed)
        self.assertEqual(len(result),3)
        self.assertEqual(result[0]['name'],'Account name')
        self.assertTrue(result[0]['inPurchases'] and result[0]['onDevice'])
        self.assertFalse(result[1]['inPurchases'])
        self.assertIsNone(result[2]['id'])
        self.assertNotIn('onDevice', purchases[0])
        self.assertEqual(len(workflow.merge_apps([], installed)),3)

    def test_usb_snapshot_reuses_cache_and_failure_keeps_phone(self):
        phone = {'udid':'fixture', 'name':'Phone', 'version':'27'}
        async def run():
            with patch.object(workflow,'list_devices',AsyncMock(return_value=[dict(phone)])), \
                 patch.object(workflow,'list_device_apps',AsyncMock()) as inventory:
                result = await workflow.probe_devices(threading.Event(), {'fixture':[]})
                inventory.assert_not_awaited()
                self.assertEqual(result[0]['apps'],[])
            with patch.object(workflow,'list_devices',AsyncMock(return_value=[dict(phone)])), \
                 patch.object(workflow,'list_device_apps',AsyncMock(side_effect=OSError('private details'))):
                result = await workflow.probe_devices(threading.Event())
                self.assertTrue(result[0]['inventoryError'])
                self.assertNotIn('private',repr(result))
        asyncio.run(run())

    def test_ui_device_account_switch_disconnect_and_search(self):
        app = QApplication.instance() or QApplication([])
        window = Window(autostart=False)
        with patch.object(window.icons,'load'):
            window.set_account({'email':'fixture@example.invalid'})
            window.show_apps([{'apps':[{'id':1,'bundleID':'account.app','name':'Account app'}]}])
            window.show_devices([{'udid':'a','name':'Phone A','version':'27','apps':[
                {'id':'6742457200','bundleID':'bank.app','name':'Онлайн'},
                {'id':None,'bundleID':'internal','name':'Internal'}]}])
            self.assertEqual(len(window.apps),6)
            window.list_filter.setText('сбер')
            self.assertEqual(window.count.text(),'Найдено: 1 из 6')
            window.store_table.setCurrentCell(1,0)
            self.assertTrue(window.install_button.isEnabled())
            window.list_filter.clear()
            window.store_table.setCurrentCell(5,0)
            self.assertFalse(window.install_button.isEnabled())
            window.signed_out()
            self.assertTrue(all(x.get('_catalogOnly') for x in window.apps))
            window.set_account({'email':'another@example.invalid'})
            window.show_apps([{'apps':[]}])
            self.assertEqual(len(window.apps),5)
            self.assertTrue(all(not x['inPurchases'] for x in window.apps))
            window.show_devices([{'udid':'b','name':'Phone B','version':'27','apps':[]}])
            self.assertEqual(len(window.apps),4)
            window.show_devices([])
            self.assertEqual(len(window.apps),4)
        window.close()

    def test_inventory_probe_cancels_pending_usb_read(self):
        async def run():
            cancel, entered, stopped = threading.Event(), asyncio.Event(), asyncio.Event()
            async def waiting(*args):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()
            with patch.object(workflow,'list_devices',AsyncMock(return_value=[
                    {'udid':'fixture','name':'Phone','version':'27'}])), \
                 patch.object(workflow,'list_device_apps',waiting):
                task = asyncio.create_task(workflow.probe_devices(cancel))
                await entered.wait()
                cancel.set()
                with self.assertRaises(workflow.Cancelled):
                    await asyncio.wait_for(task,2)
                self.assertTrue(stopped.is_set())
        asyncio.run(run())
