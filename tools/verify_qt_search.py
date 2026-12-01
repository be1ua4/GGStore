"""Public, credential-free search check with an outer event-loop deadline."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from PySide6.QtCore import QCoreApplication,QTimer
from ggapp.search import PublicSearch
from ggapp.catalog import archive_search

app=QCoreApplication([])
client=PublicSearch()
report={'archive_happ_found':any(str(a['id'])=='6504287215' for a in archive_search('happ')),
        'account_used':False,'ipa_downloaded':False}
def loaded(events):
    report.update(public_qt_search='passed',public_result_count=len(events[0]['apps']))
    app.quit()
def failed(message):
    report.update(public_qt_search='failed_with_user_message',message=message)
    app.quit()
client.loaded.connect(loaded)
client.failed.connect(failed)
QTimer.singleShot(20000,lambda:(client.cancel(),report.update(public_qt_search='outer_deadline'),app.quit()))
client.start('happ','ru')
app.exec()
client.cancel()
Path('upstream/qt-search-check-012.json').write_text(json.dumps(report,indent=2,ensure_ascii=True),encoding='utf-8')
print(json.dumps(report,ensure_ascii=True))
