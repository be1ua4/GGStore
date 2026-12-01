"""Prepare public pinned components in an isolated profile, without credentials."""
import json
import os
import subprocess
import time
from pathlib import Path

root=Path(__file__).resolve().parent.parent
profile=root/'toolchains/native-audit-profile'
env=dict(os.environ,LOCALAPPDATA=str(profile))
process=subprocess.Popen([str(root/'vendor/bin/gg-ipa-engine.exe'),'--format','json','prepare'],
    cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',
    creationflags=subprocess.CREATE_NO_WINDOW)
last=0
for line in process.stdout:
    try:
        event=json.loads(line)
    except ValueError:
        continue
    stage=event.get('stage')
    if stage in ('apple_components','native_runtime','components_ready') and time.monotonic()-last>5:
        safe={'stage':stage}
        if type(event.get('bytes')) is int:
            safe['bytes']=event['bytes']
        print(json.dumps(safe),flush=True)
        last=time.monotonic()
code=process.wait()
report={'isolated_profile':True,'public_components_only':True,'apple_account_used':False,
        'status':'prepared' if code==0 else 'failed','exit_code':code}
(root/'upstream/runtime-preparation-audit-015.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
raise SystemExit(code)
