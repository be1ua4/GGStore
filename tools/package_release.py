"""Package only the explicit distribution folder; never include private state."""
import json
import hashlib
import sys
import zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from ggapp.release import VERSION

root=Path(__file__).resolve().parent.parent
source=root/'dist'/'GGStore'
if not (source/'GGStore.exe').is_file():
    source=root/'dist'/'GG-IPA'
if not (source/'GG-IPA.exe').is_file() and not (source/'GGStore.exe').is_file():
    source=root/'dist'/f'GG-IPA-{VERSION}'
report=json.loads((root/f'upstream/frozen-check-{VERSION.replace(".","")}.json').read_text('utf-8'))
if report.get('update_check_cancellation')!='ok' or report.get('ipatool_integrity')!='ok':
    raise SystemExit('Missing packaged checks.')
target=root/'dist'/f'GGStore-{VERSION}-windows-x64.zip'
temporary=target.with_suffix('.partial')
files=sorted(path for path in source.rglob('*') if path.is_file())
provenance=json.loads((source/'BUILD-PROVENANCE.json').read_text('utf-8'))
expected=provenance['files']
if {path.relative_to(source).as_posix() for path in files}!=set(expected)|{'BUILD-PROVENANCE.json'}:
    raise SystemExit('Distribution inventory changed after packaging.')
for name,digest in provenance['wrapper_sources'].items():
    with (root/name).open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
            raise SystemExit('Application sources changed after packaging.')
for path in files:
    if path.is_symlink() or path.suffix.lower() in ('.dpapi','.key','.pfx') or not path.resolve().is_relative_to(source.resolve()):
        raise SystemExit('Private or linked file rejected from release.')
    # certifi's public CA bundle is a required PEM; reject private PEM keys.
    if path.suffix.lower()=='.pem' and (path.stat().st_size>4*1024*1024 or b'PRIVATE KEY' in path.read_bytes()):
        raise SystemExit('Private or oversized PEM rejected from release.')
    if path.name!='BUILD-PROVENANCE.json':
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=expected[path.relative_to(source).as_posix()]:
                raise SystemExit('Packaged file changed; rebuild before release.')
with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as archive:
    for path in files:
        archive.write(path,path.relative_to(source.parent))
temporary.replace(target)
print('Release ZIP prepared locally; no publication performed.')
