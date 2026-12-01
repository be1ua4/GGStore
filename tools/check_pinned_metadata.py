"""Authenticated metadata check only: never acquire licenses or transfer IPAs."""
import json
import sys
from pathlib import Path
from threading import Event
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ggapp.store import run_store,StoreError
from ggapp.workflow import app_events

report=[]
for identifier in ('6739530834','6755534634'):
    try:
        events=run_store(['resolve-owned','--app-id',identifier],lambda _:None,Event(),
                         timeout_seconds=35,idle_seconds=20)
        records=app_events(events).get('apps') or []
        matched=next((a for a in records if str(a.get('id'))==identifier),None)
        report.append({'id':identifier,'status':'verified' if matched else 'unconfirmed',
                       'name':matched.get('name') if matched else None})
    except StoreError as error:
        report.append({'id':identifier,'status':error.code})
    except Exception as error:
        report.append({'id':identifier,'status':'not_completed','error_type':type(error).__name__})
Path('upstream/pinned-metadata-013.json').write_text(json.dumps(report,indent=2,ensure_ascii=True),encoding='utf-8')
print(json.dumps(report,ensure_ascii=True))
