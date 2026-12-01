import json
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QObject,Signal,QByteArray,QEventLoop,QTimer
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication,QDialog
from ggapp.search import PublicSearch,public_apps
from ggapp.catalog import archive_search
from ggapp.gui import Window,AppStoreDialog


class StalledReply(QObject):
    readyRead=Signal()
    finished=Signal()
    def __init__(self):
        super().__init__()
        self.aborted=False
    def setReadBufferSize(self,*args): pass
    def readAll(self): return QByteArray()
    def error(self): return QNetworkReply.NetworkError.OperationCanceledError
    def attribute(self,*args): return None
    def abort(self):
        self.aborted=True
        self.finished.emit()


class SearchCancelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_stalled_search_closes_immediately_without_terminal_or_thread(self):
        window=Window(autostart=False)
        dialog=AppStoreDialog(window)
        dialog.scope.setCurrentIndex(dialog.scope.findData('public'))
        reply=StalledReply()
        with patch.object(dialog.searcher.manager,'get',return_value=reply),patch('ggapp.gui.run_store') as terminal:
            dialog.query.setText('fixture')
            dialog.show()
            dialog.search()
            self.assertTrue(dialog.searching)
            before=time.monotonic()
            dialog.reject()
            self.assertLess(time.monotonic()-before,.2)
            self.assertFalse(dialog.isVisible())
            self.assertEqual(dialog.result(),QDialog.DialogCode.Rejected)
            self.assertTrue(reply.aborted)
            self.assertIsNone(dialog.searcher.reply)
            self.assertIsNone(dialog.worker)
            terminal.assert_not_called()
        window.close()

    def test_absolute_deadline_aborts_stalled_reply_and_ignores_late_results(self):
        client=PublicSearch(deadline_ms=25)
        reply=StalledReply()
        failures,results=[],[]
        client.failed.connect(failures.append)
        client.loaded.connect(results.append)
        with patch.object(client.manager,'get',return_value=reply):
            client.start('fixture','us')
            loop=QEventLoop()
            QTimer.singleShot(100,loop.quit)
            loop.exec()
        self.assertTrue(reply.aborted)
        self.assertIsNone(client.reply)
        self.assertEqual(len(failures),1)
        self.assertEqual(results,[])

    def test_archived_name_search_offline_does_not_claim_ownership(self):
        window=Window(autostart=False)
        dialog=AppStoreDialog(window)
        with patch.object(dialog.searcher,'start') as network,patch.object(dialog.icons,'load'):
            dialog.query.setText('happ')
            dialog.search()
            self.assertTrue(any(str(a['id'])=='6504287215' for a in dialog.apps))
            self.assertFalse(dialog.searching)
            self.assertFalse(dialog.search_progress.isVisible())
            self.assertEqual(window.purchases,[])
            dialog.table.setCurrentCell(0,0)
            self.assertEqual(dialog.action.text(),'Войти для загрузки')
            self.assertTrue(dialog.action.isEnabled())
            network.assert_not_called()
        self.assertTrue(all(a['_archive'] and not a['priceKnown'] for a in archive_search('хапп')))
        dialog.reject()
        window.close()

    def test_public_price_absence_is_not_free_and_bad_records_are_skipped(self):
        apps=public_apps(json.dumps({'results':[{'trackId':42,'trackName':'Fixture','bundleId':'fixture'},
            {'trackId':43,'price':True},{'trackId':0,'price':0}]}))
        self.assertEqual(len(apps),2)
        self.assertTrue(all(not app['priceKnown'] for app in apps))

    def test_direct_app_store_link_uses_lookup_endpoint(self):
        client=PublicSearch()
        url,is_lookup=client._build_url('https://apps.apple.com/ru/app/kids/id6443843135','ru')
        self.assertTrue(is_lookup)
        self.assertIn('/lookup?',url)
        self.assertIn('id=6443843135',url)
        url2,is_lookup2=client._build_url('Telegram','ru')
        self.assertFalse(is_lookup2)
        self.assertIn('/search?',url2)
