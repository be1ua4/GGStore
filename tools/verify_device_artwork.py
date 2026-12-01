"""Read and decode only the requested bank's icon; no account or app data."""
import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from pymobiledevice3 import usbmux
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services.springboard import SpringBoardServicesService
from PySide6.QtWidgets import QApplication
from ggapp.icons import IconLoader

async def read():
    devices=[d for d in await usbmux.list_devices() if d.connection_type=='USB']
    if len(devices)!=1:
        raise RuntimeError('Expected one connected phone')
    client=await create_using_usbmux(serial=devices[0].serial,connection_type='USB',autopair=False)
    async with client:
        async with SpringBoardServicesService(client) as service:
            return await service.get_icon_pngdata('com.assetsonline.ios')

data=asyncio.run(asyncio.wait_for(read(),20))
if not isinstance(data,bytes) or len(data)>512*1024:
    raise SystemExit('Icon data unavailable')
app=QApplication([])
loader=IconLoader()
icons=[]
loader.ready.connect(lambda _,icon:icons.append(icon))
loader.load([{'id':6742457200,'bundleID':'com.assetsonline.ios','iconPNG':data}])
if not icons or icons[0].isNull():
    raise SystemExit('Icon decode failed')
Path('screenshots').mkdir(exist_ok=True)
icons[0].pixmap(80,80).save('screenshots/bank-device-icon-08.png')
loader.clear()
print(json.dumps({'requested_bank_device_icon_decoded':True,'public_network_required':False}))
