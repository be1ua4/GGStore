"""Run Qt tests with explicit application teardown before Python finalization."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
_temp_profile = None
if os.environ.get('GGAPP_USE_REAL_LOCALAPPDATA') != '1':
    _temp_profile = tempfile.TemporaryDirectory(prefix='ggapp-test-profile-')
    os.environ['LOCALAPPDATA'] = _temp_profile.name

from PySide6.QtWidgets import QApplication
from ggapp.gui import dispose_application

app=QApplication([])
try:
    suite=(unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]) if len(sys.argv)>1
           else unittest.defaultTestLoader.discover('tests'))
    result=unittest.TextTestRunner().run(suite)
    app.closeAllWindows()
    dispose_application(app)
finally:
    if _temp_profile is not None:
        _temp_profile.cleanup()
raise SystemExit(0 if result.wasSuccessful() else 1)
