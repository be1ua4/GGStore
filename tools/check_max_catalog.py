"""Read-only catalog query; no license acquisition, IPA download or install."""
import json
import sys
from pathlib import Path
from threading import Event
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ggapp.store import run_store,StoreError
from ggapp.workflow import app_events

try:
    events=run_store(['search','MAX','--limit','50','--platform','iphone'],lambda _:None,Event())
    apps=app_events(events).get('apps') or []
    exact=[{key:app.get(key) for key in ('id','name','seller','price','priceKnown')} for app in apps
           if str(app.get('name','')).strip().casefold() in ('max','макс','max: общение и звонки','max — общение и звонки')]
    report={'read_only_search':'passed','returned_count':len(apps),'exact_title_matches':exact,
            'confirmed_free_results':sum(a.get('priceKnown') is True and a.get('price')==0 for a in apps),
            'results_with_publisher':sum(bool(a.get('seller')) for a in apps),
            'license_acquisition_attempted':False}
except StoreError as error:
    report={'read_only_search':'not_completed','error_code':error.code,'license_acquisition_attempted':False}
Path('upstream/max-catalog-check-010.json').write_text(json.dumps(report,indent=2,ensure_ascii=True),encoding='utf-8')
print(json.dumps(report,ensure_ascii=True))
