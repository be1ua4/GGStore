"""Build a standalone self-extracting Windows EXE installer (dist/GG-IPA-Setup.exe)."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from ggapp.release import VERSION

archive = root / 'dist' / f'GGStore-{VERSION}-windows-x64.zip'
if not archive.is_file():
    raise SystemExit(f'Missing release archive: {archive}')
archive_size = archive.stat().st_size
with archive.open('rb') as stream:
    archive_sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()

go = root / 'toolchains/go/bin/go.exe'
source = root / 'backend/ipatool'
stub = root / 'dist' / 'GGStore-Setup.stub.exe'
target = root / 'dist' / 'GGStore-Setup.exe'
partial = target.with_suffix('.partial')

env = dict(
    os.environ,
    GOTOOLCHAIN='local',
    GOCACHE=str(root / 'toolchains/gocache'),
    GOMODCACHE=str(root / 'toolchains/gomodcache'),
    GOPROXY='off',
    GOSUMDB='off',
    CGO_ENABLED='0',
)
ldflags = f'-H=windowsgui -X main.appVersion={VERSION} -X main.payloadSize={archive_size} -X main.payloadSHA256={archive_sha256}'
subprocess.run(
    [str(go), '-C', str(source), 'build', '-mod=readonly', '-tags=ggengine', '-trimpath', '-buildvcs=false', '-ldflags=' + ldflags, '-o', str(stub), './cmd/gg-setup'],
    env=env,
    check=True,
)
try:
    with partial.open('wb') as out:
        with stub.open('rb') as s:
            while chunk := s.read(1024 * 1024):
                out.write(chunk)
        with archive.open('rb') as z:
            while chunk := z.read(1024 * 1024):
                out.write(chunk)
    partial.replace(target)
finally:
    stub.unlink(missing_ok=True)
    partial.unlink(missing_ok=True)

with target.open('rb') as stream:
    setup_sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()
print(json.dumps({
    'installer_path': str(target.relative_to(root)),
    'installer_bytes': target.stat().st_size,
    'installer_sha256': setup_sha256,
    'payload_bytes': archive_size,
    'payload_sha256': archive_sha256,
}, indent=2))
