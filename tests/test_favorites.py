import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QDialog
from PySide6.QtCore import Qt
from ggapp.catalog import favorite_apps,archive_search,with_favorites
from ggapp.gui import Window,AppStoreDialog


class FavoritesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_global_favorites_visible_without_account_and_not_owned(self):
        window=Window(autostart=False)
        window.show()
        self.app.processEvents()
        self.assertIsNone(window.account_data)
        self.assertTrue(window.store_table.isVisible())
        self.assertEqual([app['favoriteLabel'] for app in favorite_apps()],['Happ','Онлайн','Альфото','MAX'])
        self.assertEqual(window.store_table.rowCount(),4)
        self.assertTrue(all(window.store_table.item(row,0).data(Qt.ItemDataRole.UserRole) for row in range(4)))
        self.assertTrue(all(window.store_table.item(row,1).text()=='Доступ не проверен' for row in range(4)))
        self.assertEqual(window.purchases,[])
        self.assertTrue(all(app['_archive'] and not app['priceKnown'] for app in favorite_apps()))
        self.assertFalse(any('вместе' in app['name'].casefold() for app in favorite_apps()))
        window.store_table.setCurrentCell(3,0)
        self.assertEqual(window.install_button.text(),'Войти для установки')
        with patch.object(window,'login') as login:
            window.install_button.click()
            login.assert_called_once()
            self.assertEqual(str(window.pending_catalog_choice['id']),'6739530834')
        window.signed_out()
        self.assertEqual(len(window.apps),4)
        self.assertTrue(all(not app['inPurchases'] for app in window.apps))
        window.close()

    def test_existing_purchase_is_marked_once_without_losing_provenance(self):
        original={'id':'6755534634','name':'Actual account name','bundleID':'fixture',
                  'inPurchases':True,'onDevice':True,'deviceState':'offloaded','version':'8'}
        result=with_favorites([original])
        self.assertEqual(len(result),4)
        actual=next(app for app in result if app['id']==original['id'])
        self.assertTrue(actual['_favorite'] and actual['inPurchases'])
        self.assertEqual(actual['deviceState'],'offloaded')
        self.assertEqual(actual['name'],'Actual account name')
        self.assertNotIn('_catalogOnly',actual)
        self.assertNotIn('_favorite',original)

    def test_favorite_filter_alias_and_primary_action_use_exact_identity(self):
        window=Window(autostart=False)
        with patch.object(window.icons,'load'):
            window.set_account({'email':'fixture@example.invalid'})
            window.show_apps([{'apps':[{'id':'1','name':'Other'}]}])
            window.show_devices([{'udid':'fixture','name':'Phone','version':'27','apps':[]}])
            window.state_filter.setCurrentIndex(window.state_filter.findData('favorites'))
            window.list_filter.setText('альфа')
            visible=[i for i in range(len(window.apps)) if not window.store_table.isRowHidden(i)]
            self.assertEqual(len(visible),1)
            window.store_table.setCurrentCell(visible[0],0)
            with patch.object(window,'install_catalog_choice') as install,patch.object(window,'store') as backend:
                window.install_selected()
                self.assertEqual(install.call_args.args[0]['id'],'6755534634')
                backend.assert_not_called()
            self.assertEqual(len(window.purchases),1)
            window.list_filter.clear()
            window.sort_order.setCurrentIndex(window.sort_order.findData('name'))
            self.assertEqual([app['id'] for app in window.apps[:4]],[app['id'] for app in favorite_apps()])
        window.close()

    def test_catalog_cancel_does_not_install_and_name_lookup_still_works(self):
        window=Window(autostart=False)
        seen=[]
        def review(dialog):
            dialog.query.setText('альфото')
            dialog.search()
            seen.extend(dialog.apps)
            dialog.table.setCurrentCell(0,0)
            self.assertEqual(dialog.action.text(),'Войти для загрузки')
            dialog.reject()
            return QDialog.DialogCode.Rejected
        with patch.object(AppStoreDialog,'exec',review),patch.object(window,'store') as backend:
            window.open_app_store()
            self.assertEqual(str(seen[0]['id']),'6755534634')
            self.assertIn('Альфото',seen[0]['name'])
            backend.assert_not_called()
        self.assertTrue(any(str(app['id'])=='6739530834' for app in archive_search('макс')))
        window.close()

    def test_cancelled_signin_leaves_favorites_and_retry_accessible(self):
        window=Window(autostart=False)
        window.show()
        self.app.processEvents()
        window.set_phase('login')
        self.assertFalse(window.login_button.isVisible())
        window.operation_cancelled()
        self.assertTrue(window.login_button.isVisible())
        self.assertEqual(len(window.apps),4)
        window.store_table.setCurrentCell(0,0)
        self.assertTrue(window.install_button.isEnabled())
        self.assertEqual(window.install_button.text(),'Войти для установки')
        with patch.object(window.icons,'load'):
            window.set_account({'email':'fixture@example.invalid'})
            window.selection_changed()
            self.assertEqual(window.install_button.text(),'Подключите iPhone')
            with patch.object(window,'connection_help') as help_window:
                window.install_selected()
                help_window.assert_called_once()
        window.close()
