"""Read-only comparison; report only counts, never names, IDs or metadata."""
import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from pymobiledevice3 import usbmux
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services.installation_proxy import InstallationProxyService

async def check():
    devices=[d for d in await usbmux.list_devices() if d.connection_type=='USB']
    if len(devices)!=1:
        return {'device_count':len(devices),'checked':False}
    client=await create_using_usbmux(serial=devices[0].serial,connection_type='USB',autopair=False)
    async with client:
        async with InstallationProxyService(client) as proxy:
            opts={'ApplicationType':'User','ReturnAttributes':['CFBundleIdentifier','IsDemotedApp','IsPlaceholder']}
            standard=await proxy.lookup(opts)
            extended=await proxy.lookup(dict(opts,ShowPlaceholders=True))
    return {'checked':True,'standard_count':len(standard),'including_placeholders_count':len(extended),
            'extra_records':len(set(extended)-set(standard)),
            'offloaded_count':sum(e.get('IsDemotedApp') is True for e in extended.values()),
            'placeholder_count':sum(e.get('IsPlaceholder') is True for e in extended.values())}

result=asyncio.run(asyncio.wait_for(check(),30))
Path('upstream/offloaded-check-09.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result))
