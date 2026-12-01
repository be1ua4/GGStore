import threading
import unittest
from unittest.mock import Mock, patch
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from PySide6.QtCore import QBuffer, QIODevice
from ggapp.catalog import complete_catalog, known_app_id
from ggapp.store import StoreError, Cancelled
from ggapp.workflow import merge_apps
from ggapp.icons import IconLoader


class RecoveryTests(unittest.TestCase):
    def test_exact_identity_aliases(self):
        self.assertEqual(known_app_id(' VK Почта '),'1563419339')
        self.assertEqual(known_app_id('Сбер'),'6742457200')
        with self.assertRaises(ValueError):
            known_app_id('неизвестная почта')

    def test_only_verified_missing_records_added_without_acquisition(self):
        original=[{'apps':[{'id':6742457200,'name':'Online'}], 'country':'ru'}]
        store=Mock(return_value=[{'apps':[{'id':1563419339,'name':'VK Почта'}]}])
        result=complete_catalog(original,store,threading.Event())
        self.assertEqual(len(result[0]['apps']),2)
        store.assert_called_once_with('resolve-owned','--app-id','1563419339')
        self.assertEqual(len(original[0]['apps']),1)
        self.assertEqual(result[0]['country'],'ru')

    def test_unavailable_is_reported_without_fabricated_ownership(self):
        store=Mock(side_effect=StoreError('fixed','license_required'))
        result=complete_catalog([{'apps':[]}],store,threading.Event())[0]
        self.assertEqual(result['apps'],[])
        self.assertEqual(result['recoveryChecks']['1563419339'],'license_required')

    def test_expired_session_and_cancel_stop_checks(self):
        with self.assertRaises(StoreError):
            complete_catalog([{'apps':[]}],Mock(side_effect=StoreError('fixed','sign_in_required')),threading.Event())
        cancel=threading.Event()
        cancel.set()
        store=Mock()
        with self.assertRaises(Cancelled):
            complete_catalog([{'apps':[]}],store,cancel)
        store.assert_not_called()

    def test_device_icon_preferred_without_network_and_survives_merge(self):
        app=QApplication.instance() or QApplication([])
        image=QImage(64,64,QImage.Format.Format_RGB32)
        image.fill(0x00aa00)
        buffer=QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer,'PNG')
        data=bytes(buffer.data())
        merged=merge_apps([{'id':1,'bundleID':'fixture'}],[{'id':'1','bundleID':'fixture','iconPNG':data}])
        loader=IconLoader()
        received=[]
        loader.ready.connect(lambda key,icon:received.append((key,not icon.isNull())))
        with patch.object(loader,'request') as request:
            loader.load(merged)
            self.assertEqual(received,[('1',True)])
            request.assert_not_called()
        loader.clear()
