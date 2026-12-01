"""Targeted read-only checks; never print account details or raw backend output."""
import asyncio
import json
import sys
from pathlib import Path
from threading import Event
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ggapp.workflow import probe_devices, app_events
from ggapp.store import run_store, StoreError

cancel=Event()
devices=asyncio.run(probe_devices(cancel))
apps=devices[0].get('apps',[]) if len(devices)==1 else []
report={'inventory_count':len(apps), 'phone_icons_read':sum('iconPNG' in a for a in apps),
        'bank_icon_read':any(str(a.get('id'))=='6742457200' and bool(a.get('iconPNG')) for a in apps),
        'vk_mail_on_phone':any(str(a.get('id'))=='1563419339' for a in apps)}
def store(*args):
    return run_store(list(args),lambda _:None,cancel)
try:
    events=store('list-purchases','--all','--platform','all')
    owned=app_events(events).get('apps') or []
    report['history_count']=len(owned)
    report['vk_mail_in_history']=any(str(a.get('id'))=='1563419339' for a in owned)
    events=store('resolve-owned','--app-id','1563419339')
    report['vk_mail_redownload']='verified' if app_events(events).get('apps') else 'empty'
except StoreError as error:
    report['store_error_code']=error.code
except Exception as error:
    report['check_error_type']=type(error).__name__
Path('upstream/missing-apps-check-08.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
