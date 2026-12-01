"""Offline, pinned-toolchain source build with byte-for-byte repeat check."""
import hashlib
import json
import os
import subprocess
import zipfile
from pathlib import Path

root=Path(__file__).resolve().parent.parent
source=root/'backend/ipatool'
go=root/'toolchains/go/bin/go.exe'
pin=json.loads((root/'upstream/go-toolchain.json').read_text('utf-8-sig'))
archive=root/'toolchains/go.zip'
with archive.open('rb') as stream:
    if hashlib.file_digest(stream,'sha256').hexdigest()!=pin['sha256']:
        raise SystemExit('Official Go archive checksum mismatch.')
with zipfile.ZipFile(archive) as package:
    expected=hashlib.sha256(package.read('go/bin/go.exe')).hexdigest()
if hashlib.sha256(go.read_bytes()).hexdigest()!=expected:
    raise SystemExit('Compiler does not match the pinned official archive.')
env=dict(os.environ,GOTOOLCHAIN='local',GOCACHE=str(root/'toolchains/gocache'),
         GOMODCACHE=str(root/'toolchains/gomodcache'),GOPROXY='off',GOSUMDB='off',CGO_ENABLED='0')
version=subprocess.check_output([str(go),'version'],env=env,text=True).strip()
if version!='go version go1.27.4 windows/amd64':
    raise SystemExit('Unexpected compiler. Expected pinned Go 1.27.4 Windows x64.')
# Verify Go module hashes against go.sum, even with network disabled.
subprocess.run([str(go),'-C',str(source),'mod','verify'],env=env,check=True)
files=sorted(p for p in source.rglob('*') if p.is_file() and
             (p.suffix=='.go' or p.name in ('go.mod','go.sum','LICENSE') or
              (p.suffix=='.json' and 'testdata' in p.parts)))
inventory={p.relative_to(source).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
source_digest=hashlib.sha256(json.dumps(inventory,sort_keys=True,separators=(',',':')).encode()).hexdigest()
target=root/'vendor/bin/gg-ipa-engine.exe'
repeat=root/'vendor/bin/gg-ipa-engine.repeat.exe'
args=['-C',str(source),'build','-mod=readonly','-tags=ggengine','-trimpath',
      '-buildvcs=false','-ldflags=-X main.version=0.6.0-dev']
for path in (target,repeat):
    subprocess.run([str(go),*args,'-o',str(path),'./cmd/gg'],env=env,check=True)
hash1=hashlib.sha256(target.read_bytes()).hexdigest()
hash2=hashlib.sha256(repeat.read_bytes()).hexdigest()
if hash1!=hash2:raise SystemExit('Repeat builds differ; distribution blocked.')
repeat.unlink()
manifest={'version':'0.6.0-dev','upstream_repository':'https://github.com/majd/ipatool',
          'upstream_commit':'3e84853e2e5d60540a5022b64895d496910144eb',
          'source_directory':'backend/ipatool','compiler':version,
          'compiler_exe_sha256':hashlib.sha256(go.read_bytes()).hexdigest(),
          'source_inventory_sha256':source_digest,'source_inventory':inventory,
          'build_arguments':args[2:]+['-o','<output>','./cmd/gg'],
          'network_during_build':'disabled','repeat_build_sha256_match':True,
          'executable_sha256':hash1,
          'limitations':['Repeat build used the same machine and toolchain cache.',
                         'Not an independent audit, signed attestation or guarantee of safety.']}
(root/'upstream/engine-integrity.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps({'compiler':version,'source_files':len(files),'repeat_build_match':True,
                  'executable_sha256':hash1},indent=2))
