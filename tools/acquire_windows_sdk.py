"""Fetch Microsoft Windows SDK BuildTools into the ignored local toolchain."""
import base64
import hashlib
import json
import stat
import zipfile
from pathlib import Path,PurePosixPath
from urllib.parse import urlsplit
import requests

root=Path(__file__).resolve().parent.parent
version='10.0.28000.2957'
base='https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.buildtools/'+version+'/'
name='microsoft.windows.sdk.buildtools.'+version+'.nupkg'
directory=root/'toolchains/windows-sdk'/version
directory.mkdir(parents=True,exist_ok=True)
package=directory/name
reg_url='https://api.nuget.org/v3/registration5-gz-semver2/microsoft.windows.sdk.buildtools/'+version+'.json'
reg=requests.get(reg_url,timeout=(10,30))
reg.raise_for_status()
catalog_url=reg.json()['catalogEntry']
parsed_cat=urlsplit(catalog_url)
if parsed_cat.scheme!='https' or parsed_cat.hostname!='api.nuget.org':
    raise SystemExit('Untrusted NuGet catalog URL.')
cat_resp=requests.get(catalog_url,timeout=(10,30))
cat_resp.raise_for_status()
cat=cat_resp.json()
if cat.get('id','').lower()!='microsoft.windows.sdk.buildtools' or cat.get('version')!=version or cat.get('packageHashAlgorithm')!='SHA512':
    raise SystemExit('Invalid NuGet catalog metadata.')
expected=base64.b64decode(cat['packageHash'].strip(),validate=True)
if len(expected)!=64: raise SystemExit('Invalid package digest metadata.')
if not package.exists():
    partial=package.with_suffix('.partial')
    with requests.get(base+name,stream=True,timeout=(10,45)) as response:
        response.raise_for_status()
        received=0
        with partial.open('wb') as stream:
            for block in response.iter_content(1024*1024):
                received+=len(block)
                if received>512*1024**2: raise SystemExit('SDK package exceeds limit.')
                stream.write(block)
    partial.replace(package)
with package.open('rb') as stream:
    if hashlib.file_digest(stream,'sha512').digest()!=expected: raise SystemExit('SDK digest mismatch.')
output=directory/'package'
output.mkdir(exist_ok=True)
total=0
with zipfile.ZipFile(package) as archive:
    if len(archive.infolist())>30000: raise SystemExit('Too many SDK package entries.')
    for info in archive.infolist():
        name=info.filename
        path=PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name or stat.S_ISLNK(info.external_attr>>16):
            raise SystemExit('Unsafe SDK package entry.')
        if not name.startswith('bin/') or info.is_dir(): continue
        total+=info.file_size
        if info.file_size>256*1024**2 or total>2*1024**3: raise SystemExit('SDK unpacked size exceeds limit.')
        target=(output/name).resolve()
        if not target.is_relative_to(output.resolve()): raise SystemExit('SDK path outside toolchain.')
        target.parent.mkdir(parents=True,exist_ok=True)
        with archive.open(info) as source,target.open('wb') as dest:
            while block:=source.read(1024*1024): dest.write(block)
tools={}
for name in ('makeappx.exe','signtool.exe'):
    matches=[p for p in output.rglob(name) if p.parent.name=='x64']
    if len(matches)!=1: raise SystemExit('Expected one x64 SDK tool: '+name)
    path=matches[0]
    with path.open('rb') as stream: digest=hashlib.file_digest(stream,'sha256').hexdigest()
    tools[name]={'path':path.relative_to(root).as_posix(),'sha256':digest}
report={'source':'Microsoft.Windows.SDK.BuildTools / api.nuget.org','version':version,
        'package_sha512':expected.hex(),'unpacked_bytes':total,'tools':tools}
(root/'upstream/windows-sdk-buildtools.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps({'version':version,'tools':tools}))
