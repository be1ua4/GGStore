import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from ggapp.gui import Window,STYLE


class CompactLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setStyle('Fusion')
        cls.app.setStyleSheet(STYLE)

    def fixture(self):
        window=Window(autostart=False)
        records=[{'id':i+1,'name':f'Fixture app {i}','bundleID':f'fixture.{i}'} for i in range(500)]
        with patch.object(window.icons,'load'):
            window.show_devices([{'udid':'fixture','name':'Fixture iPhone','version':'27','apps':[]}])
            window.loaded({'account':{'email':'demo@example.invalid'},'events':[{'apps':records}]})
        return window

    def test_desktop_view_has_twenty_rows_and_compact_controls(self):
        window=self.fixture()
        window.resize(1536,790)
        window.show()
        self.app.processEvents()
        visible=window.store_table.viewport().height()//window.store_table.rowHeight(0)
        self.assertGreaterEqual(visible,20)
        self.assertGreater(window.store_table.height()/window.height(),.75)
        self.assertLessEqual(window.install_card.height(),46)
        self.assertLessEqual(window.catalog_bar.height(),32)
        self.assertFalse(window.status.isVisible())
        self.assertGreater(window.phone_title.width(),100)
        window.close()

    def test_small_view_long_selection_does_not_expand_footer(self):
        window=self.fixture()
        window.resize(910,485)
        window.show()
        self.app.processEvents()
        window.apps[0]['name']='A very long application name '*30
        window.store_table.setCurrentCell(0,0)
        self.app.processEvents()
        self.assertGreaterEqual(window.store_table.viewport().height()//window.store_table.rowHeight(0),10)
        self.assertLessEqual(window.install_card.height(),46)
        self.assertEqual(window.width(),910)
        self.assertFalse(window.selected_detail.isVisible())
        window.close()
