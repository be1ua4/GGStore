"""User-authorized Google Translate USB test. No raw account/device data in report."""
import asyncio
import json
import os
import re
import sys
import hashlib
from pathlib import Path
from threading import Event
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ggapp import usb
from ggapp.core import inspect_ipa
from ggapp.store import run_store,StoreError
from ggapp.workflow import account_from_events

root=Path(__file__).resolve().parent.parent
report={'app':'Google Translate','store_id':'414706506','real_usb_test':True,'status':'not_started'}
def progress(value):
    if isinstance(value,dict):
        safe={'stage':value.get('stage')}
        for key in ('bytes','total','percent'):
            if type(value.get(key)) in (int,float): safe[key]=value[key]
        print(json.dumps(safe),flush=True)
async def test():
    devices=await usb.list_devices()
    if len(devices)!=1: raise RuntimeError('one_device_required')
    device=devices[0]
    apps=await asyncio.wait_for(usb.list_device_apps(device['udid']),30)
    existing=next((app for app in apps if str(app.get('id'))=='414706506'),None)
    base=Path(os.environ['LOCALAPPDATA'])/'GG IPA'/'Library'/'Accounts'
    candidates=[]
    if base.exists():
        for folder in base.iterdir():
            target=folder/'414706506-iphone.ipa'
            if target.is_file() and not folder.is_symlink() and not folder.is_junction():
                candidate=inspect_ipa(target)
                if candidate.bundle=='com.google.Translate': candidates.append(candidate)
    def numeric(value):
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){0,7}',value): return ()
        return tuple(int(part) for part in value.split('.'))
    package=max(candidates,key=lambda item:numeric(item.version)) if candidates else None
    stale=package and existing and existing.get('version')!=package.version and (not numeric(existing.get('version','')) or numeric(package.version)<numeric(existing['version']))
    source='existing_local_ipa'
    if not package or stale:
        account=account_from_events(run_store(['auth','info'],lambda _:None,Event()))
        scope=hashlib.sha256(account['email'].strip().lower().encode()).hexdigest()
        directory=root/'toolchains/usb-test-016'
        directory.mkdir(parents=True,exist_ok=True)
        import uuid
        target=directory/(uuid.uuid4().hex+'.ipa')
        report['status']='downloading'
        run_store(['download','--app-id','414706506','--platform','iphone','--output',str(target.resolve())],lambda _:None,Event(),status=progress,account_scope=scope)
        package=inspect_ipa(target)
        if package.bundle!='com.google.Translate': raise RuntimeError('bundle_mismatch')
        source='fresh_apple_download'
    report.update(package_version=package.version,was_installed=existing is not None,source=source,status='installing')
    await usb.install_ipa(device['udid'],package,Event(),progress)
    report.update(status='installed_and_verified',launch_verified=False)
try:
    asyncio.run(test())
except Exception as error:
    known=str(error)
    report.update(status='failed',reason=error.code if isinstance(error,StoreError) else known if known in ('one_device_required','bundle_mismatch') else type(error).__name__)
finally:
    (root/'upstream/real-usb-install-016.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)
raise SystemExit(0 if report['status']=='installed_and_verified' else 1)
