"""Synthetic UI timings, not end-to-end account/download performance."""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from PySide6.QtWidgets import QApplication
from ggapp.gui import Window,STYLE,dispose_application

app=QApplication([])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
window=Window(autostart=False)
window.icons.load=lambda *args:None
window.set_account({'email':'fixture@example.invalid'})
records=[{'id':i+1,'bundleID':f'fixture.{i}','name':f'Fixture app {i}'} for i in range(1000)]
start=time.perf_counter()
window.show_apps([{'apps':records}])
render=(time.perf_counter()-start)*1000
samples=[]
for query in ('fixture.999','nothing','fixture','99',''):
    start=time.perf_counter()
    window.list_filter.setText(query)
    samples.append((time.perf_counter()-start)*1000)
report={'records':1000,'initial_render_ms':round(render,2),
        'filter_max_ms':round(max(samples),2),'filter_mean_ms':round(sum(samples)/len(samples),2),
        'scope':'synthetic, icons/network excluded; no baseline speedup claim'}
Path('upstream/ui-benchmark-015.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
window.close()
dispose_application(app)
