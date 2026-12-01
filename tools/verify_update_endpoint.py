"""Public update endpoint only; no Apple account or persistent user profile."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from PySide6.QtCore import QCoreApplication,QTimer
from ggapp.updates import UpdateChecker

app=QCoreApplication([])
checker=UpdateChecker()
result={}
def failure(message):
    result.update(status='release_unavailable' if 'пока недоступен' in message else 'check_failed')
    app.quit()
def success(value):
    result.update(status='verified',version=value['version'])
    app.quit()
checker.failed.connect(failure)
checker.result.connect(success)
checker.check()
QTimer.singleShot(28000,app.quit)
app.exec()
checker.cancel()
print(json.dumps(result or {'status':'timeout'}))
