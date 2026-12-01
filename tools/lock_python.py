"""Pin compatible Windows wheels by SHA-256; no source builds are permitted."""
import importlib.metadata as md
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests
from packaging.requirements import Requirement
from packaging.tags import sys_tags
from packaging.utils import parse_wheel_filename

root=Path(__file__).resolve().parent.parent
normalize=lambda name:re.sub(r'[-_.]+','-',name).lower()
pending=[('PySide6-Essentials',frozenset()),('pywinpty',frozenset()),
         ('pymobiledevice3',frozenset()),('pyinstaller',frozenset())]
selected={};seen=set()
while pending:
    name,extras=pending.pop();key=(normalize(name),extras)
    if key in seen:continue
    seen.add(key);dist=md.distribution(name);selected[normalize(name)]=(dist.metadata['Name'],dist.version)
    for spec in dist.requires or []:
        req=Requirement(spec)
        if req.marker and not any(req.marker.evaluate({'extra':extra}) for extra in ({''}|set(extras))):continue
        pending.append((req.name,frozenset(req.extras)))
tag_order={tag:i for i,tag in enumerate(sys_tags())}
def resolve(item):
    name,version=item
    response=requests.get(f'https://pypi.org/pypi/{name}/{version}/json',timeout=30)
    response.raise_for_status();compatible=[]
    for file in response.json()['urls']:
        if file.get('yanked') or not file['filename'].endswith('.whl'):continue
        _,_,_,tags=parse_wheel_filename(file['filename'])
        ranks=[tag_order[t] for t in tags if t in tag_order]
        if ranks:compatible.append((min(ranks),file))
    if not compatible:raise RuntimeError('No compatible wheel for '+name)
    _,file=min(compatible,key=lambda pair:pair[0])
    return {'name':name,'version':version,'filename':file['filename'],
            'url':file['url'],'sha256':file['digests']['sha256']}
with ThreadPoolExecutor(max_workers=8) as pool:
    wheels=sorted(pool.map(resolve,selected.values()),key=lambda item:item['name'].lower())
lines=['# Windows x64, CPython 3.14; generated from PyPI wheel metadata.',
       '# Installer must use --require-hashes --only-binary=:all:.']
lines += [f"{w['name']}=={w['version']} --hash=sha256:{w['sha256']}" for w in wheels]
(root/'requirements-hashed.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
(root/'upstream/python-wheel-lock.json').write_text(json.dumps(wheels,indent=2),encoding='utf-8')
print('Pinned compatible wheels:',len(wheels))
