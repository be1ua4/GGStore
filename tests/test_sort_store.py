import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from ggapp.gui import Window, AppStoreDialog


class SortStoreTests(unittest.TestCase):
    def test_state_filter_sort_search_and_identity_together(self):
        app=QApplication.instance() or QApplication([])
        window=Window(autostart=False)
        with patch.object(window.icons,'load'):
            window.set_account({'email':'fixture@example.invalid'})
            window.show_apps([{'apps':[{'id':'3','bundleID':'c','name':'Charlie'}]}])
            window.show_devices([{'udid':'fixture','name':'Phone','version':'27','apps':[
                {'id':'1','bundleID':'b','name':'Bravo','deviceState':'offloaded'},
                {'id':'2','bundleID':'a','name':'Alpha','deviceState':'installed'}]}])
            window.sort_order.setCurrentIndex(window.sort_order.findData('name'))
            self.assertEqual([a['name'] for a in window.apps[4:]],['Alpha','Bravo','Charlie'])
            window.store_table.setCurrentCell(5,0)
            window.state_filter.setCurrentIndex(window.state_filter.findData('installed'))
            self.assertEqual(window.store_table.currentRow(),-1)
            self.assertEqual(window.count.text(),'Найдено: 1 из 7')
            window.state_filter.setCurrentIndex(window.state_filter.findData('offloaded'))
            window.list_filter.setText('Bravo')
            self.assertEqual(window.count.text(),'Найдено: 1 из 7')
            window.store_table.setCurrentCell(5,0)
            self.assertEqual(window.apps[window.store_table.currentRow()]['id'],'1')
            window.sort_order.setCurrentIndex(window.sort_order.findData('state'))
            self.assertEqual(window.apps[window.store_table.currentRow()]['id'],'1')
        window.close()

    def test_store_search_is_not_ownership_and_free_requires_confirmed_price(self):
        app=QApplication.instance() or QApplication([])
        window=Window(autostart=False)
        dialog=AppStoreDialog(window)
        with patch.object(dialog.icons,'load'):
            dialog.loaded([{'apps':[{'id':42,'name':'Fixture','bundleID':'fixture','seller':'Fixture Developer','price':0,'priceKnown':True}]}])
        self.assertEqual(window.purchases,[])
        self.assertIn('Fixture Developer',dialog.table.item(0,0).text())
        dialog.table.setCurrentCell(0,0)
        self.assertFalse(dialog.action.isEnabled())
        window.devices=[{'name':'Phone','udid':'fixture','version':'27'}]
        dialog.selection_changed()
        self.assertTrue(dialog.action.isEnabled())
        for sample in ({'price':0,'bundleID':'x'},{'price':1,'priceKnown':True,'bundleID':'x'},
                       {'price':0,'priceKnown':True}):
            self.assertFalse(dialog.is_free(sample))
        dialog.choose()
        self.assertEqual(dialog.chosen['id'],42)
        self.assertEqual(window.purchases,[])
        dialog.close()
        window.close()
