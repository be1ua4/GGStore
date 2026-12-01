import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from ggapp.icons import artwork_url
from ggapp.gui import Window


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_artwork_is_apple_https_only(self):
        self.assertTrue(artwork_url('https://is1-ssl.mzstatic.com/image/thumb/test.png'))
        for value in ('http://is1-ssl.mzstatic.com/image.png', 'https://mzstatic.com.attacker.invalid/a',
                      'https://u:p@is1-ssl.mzstatic.com/a', 'https://is1-ssl.mzstatic.com:80/a',
                      'file:///C:/test.png', 'https://itunes.apple.com/a', None):
            self.assertFalse(artwork_url(value))

    def test_full_list_filter_preserves_selected_app_identity(self):
        window = Window(autostart=False)
        apps = [{'id': index + 1, 'name': f'App {index}', 'bundleID': f'fixture.app{index}'} for index in range(468)]
        with patch.object(window.icons, 'load'):
            window.show_apps([{'apps': apps, 'totalCount': 468}], source='purchases')
        self.assertEqual(window.store_table.rowCount(), 472)
        window.list_filter.setText('fixture.app467')
        self.assertFalse(window.store_table.isRowHidden(471))
        self.assertTrue(window.store_table.isRowHidden(0))
        window.store_table.selectRow(471)
        self.assertEqual(window.apps[window.store_table.currentRow()]['id'], 468)
        self.assertEqual(window.count.text(), 'Найдено: 1 из 472')
        window.list_filter.setText('no-such-app')
        self.assertEqual(window.store_table.currentRow(), -1)
        window.clear_apps()
        self.assertEqual(window.store_table.rowCount(), 4)
        self.assertTrue(all(app.get('_catalogOnly') for app in window.apps))
        window.close()

    def test_sberkids_and_sberbank_archived_entries_found(self):
        from ggapp.catalog import archive_search
        kids = archive_search('сбер кидс')
        self.assertTrue(any(str(app['id']) == '6443843135' for app in kids))
        bank = archive_search('сбербанк')
        self.assertTrue(any(str(app['id']) == '492224193' for app in bank))
