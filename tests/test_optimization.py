import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from ggapp.icons import IconLoader


class OptimizationTests(unittest.TestCase):
    def test_reordering_apps_keeps_the_existing_icon_lookup_queue(self):
        app=QApplication.instance() or QApplication([])
        loader=IconLoader()
        records=[{'id':1,'bundleID':'a'},{'id':2,'bundleID':'b'}]
        with patch.object(loader,'lookup_next') as request:
            loader.load(records,'US')
            generation=loader.generation
            loader.load(list(reversed(records)),'us')
            self.assertEqual(loader.generation,generation)
            self.assertEqual(request.call_count,1)
            loader.load([{'id':3,'bundleID':'c'}],'us')
            self.assertGreater(loader.generation,generation)
        loader.clear()

    def test_icon_lookup_queues_us_fallback_for_missing_ru_ids(self):
        app=QApplication.instance() or QApplication([])
        loader=IconLoader()
        urls=[]
        def fake_request(url,callback,limit):
            urls.append(url)
            if 'country=ru' in url:
                callback(b'{"results": []}')
        with patch.object(loader,'request',side_effect=fake_request):
            loader.load([{'id':6504287215,'bundleID':'su.ffg.happ'}],'ru')
            if loader.lookups:
                loader.lookup_next()
        self.assertTrue(any('country=ru' in u for u in urls))
        self.assertTrue(any('country=us' in u for u in urls))
        loader.clear()
