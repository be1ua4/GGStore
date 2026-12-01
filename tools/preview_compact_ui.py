"""Synthetic 500-record library; measure the viewport at the requested size."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from PySide6.QtWidgets import QApplication
from ggapp.gui import Window,STYLE

parser=argparse.ArgumentParser()
parser.add_argument('--width',type=int,default=1536)
parser.add_argument('--height',type=int,default=790)
parser.add_argument('--name',default='compact-library-011')
parser.add_argument('--signed-out',action='store_true')
options=parser.parse_args()
app=QApplication([])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
window=Window(autostart=False)
window.icons.load=lambda *args:None
records=[{'id':i+1,'name':f'{["Переводчик","Почта","Музыка","Заметки","Карты"][i%5]} {i+1}',
          'bundleID':f'fixture.app{i}','version':'1.0'} for i in range(500)]
if not options.signed_out:
    window.set_account({'email':'demo@example.invalid'})
    window.show_devices([{'udid':'fixture','name':'iPhone','version':'27.2.1','apps':[
        dict(entry,deviceState=['installed','offloaded','pending'][i%3]) for i,entry in enumerate(records[:130])]}])
    window.loaded({'account':{'email':'demo@example.invalid'},'events':[{'apps':records}]})
window.resize(options.width,options.height)
window.show()
app.processEvents()
row_height=window.store_table.rowHeight(0)
report={'window_logical':[window.width(),window.height()],
        'pixel_ratio':window.devicePixelRatioF(),
        'viewport_height':window.store_table.viewport().height(),
        'row_height':row_height,
        'fully_visible_rows':window.store_table.viewport().height()//row_height,
        'list_fraction_of_window':round(window.store_table.height()/window.height(),3),
        'action_bar_height':window.install_card.height(),
        'toolbar_height':window.catalog_bar.height(),
        'idle_status_visible':window.status.isVisible()}
Path('screenshots').mkdir(exist_ok=True)
window.grab().save(f'screenshots/{options.name}.png')
Path(f'upstream/{options.name}.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
window.close()
