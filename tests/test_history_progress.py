import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from ggapp.history import DeviceHistory, remembered_apps
from ggapp.usb import inventory_entry
from ggapp.workflow import merge_apps
from ggapp.gui import Window


class HistoryProgressTests(unittest.TestCase):
    def test_device_history_encrypted_isolated_and_minimal(self):
        with tempfile.TemporaryDirectory() as folder:
            history=DeviceHistory(folder)
            current=[{'id':'42','bundleID':'fixture.private.app','name':'Private fixture',
                      'version':'1','deviceState':'installed','iconPNG':b'not saved'}]
            history.observe('phone-a',current)
            encrypted=history.path('phone-a').read_bytes()
            self.assertNotIn(b'fixture.private.app',encrypted)
            self.assertEqual(history.load('phone-b'),[])
            records=history.observe('phone-a',[])
            self.assertEqual(records[0]['deviceState'],'previous')
            self.assertNotIn('iconPNG',records[0])
            self.assertFalse(merge_apps([],records)[0]['inPurchases'])
            self.assertFalse(merge_apps([],records)[0]['onDevice'])
            history.path('phone-a').write_bytes(b'corrupted')
            with self.assertRaises(Exception):
                history.load('phone-a')

    def test_offloaded_id_recovered_from_previous_observation(self):
        current=[{'id':None,'bundleID':'fixture','deviceState':'offloaded'}]
        records=remembered_apps(current,[{'id':'42','bundleID':'fixture'}])
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['id'],'42')
        self.assertIsNone(current[0]['id'])
        self.assertEqual(inventory_entry('fixture',{'IsDemotedApp':True,'IsPlaceholder':True})['deviceState'],'offloaded')
        self.assertEqual(inventory_entry('fixture',{'IsPlaceholder':True})['deviceState'],'pending')

    def test_ui_real_progress_and_contextual_actions(self):
        app=QApplication.instance() or QApplication([])
        window=Window(autostart=False)
        window.set_phase('download')
        window.backend_status({'stage':'download','bytes':25,'total':100})
        self.assertEqual(window.progress.value(),25)
        self.assertIn('25%',window.status.text())
        window.backend_status({'stage':'download','bytes':100,'total':100})
        self.assertIn('Подготавливаем',window.status.text())
        window.set_phase('install')
        self.assertEqual(window.progress.maximum(),0)
        window.backend_status({'stage':'upload','bytes':25,'total':100})
        self.assertEqual(window.progress.value(),25)
        self.assertIn('Передача на iPhone: 25%',window.status.text())
        window.backend_status({'stage':'upload','bytes':200,'total':100})
        self.assertEqual(window.progress.value(),25)
        window.backend_status({'stage':'install','percent':35})
        self.assertEqual(window.progress.value(),35)
        window.backend_status({'stage':'verify_install'})
        self.assertEqual(window.progress.maximum(),0)
        with patch.object(window.icons,'load'):
            window.set_account({'email':'fixture@example.invalid'})
            window.show_apps([{'apps':[]}])
            window.show_devices([{'udid':'fixture','name':'Phone','version':'27','apps':[
                {'id':'1','bundleID':'a','name':'A','deviceState':'offloaded'},
                {'id':'2','bundleID':'b','name':'B','deviceState':'installed'}]}])
            window.store_table.setCurrentCell(4,0)
            self.assertEqual(window.install_button.text(),'Загрузить снова')
            self.assertIn('Выгружено',window.store_table.item(4,1).text())
            window.store_table.setCurrentCell(5,0)
            self.assertEqual(window.install_button.text(),'Обновить приложение')
        window.installing=False
        window.elapsed_timer.stop()
        window.close()
