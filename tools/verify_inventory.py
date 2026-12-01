"""Read-only integration check; emit counts/booleans, never account or device IDs."""
import asyncio
import json
import sys
from pathlib import Path
from threading import Event

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ggapp.workflow import probe_devices, merge_apps

devices = asyncio.run(probe_devices(Event()))
apps = devices[0].get('apps', []) if len(devices) == 1 else []
report = {'usb_device_count': len(devices),
          'inventory_read': len(devices) == 1 and 'apps' in devices[0],
          'user_app_count': len(apps),
          'with_store_id': sum(bool(app.get('id')) for app in apps),
          'requested_bank_found': any(str(app.get('id')) == '6742457200' for app in apps),
          'no_account_fields_retained': all(set(app) <= {'id','bundleID','name','version','iconPNG','deviceState'} for app in apps),
          'merge_without_account_does_not_claim_ownership': all(not app['inPurchases'] for app in merge_apps([],apps))}
print(json.dumps(report))
Path('upstream/inventory-check-07.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
