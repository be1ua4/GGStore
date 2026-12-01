import hashlib
import json
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
integrity = json.loads((root / 'upstream/integrity.json').read_text('utf-8'))
archive = root / 'vendor/ipatool.tar.gz'
with archive.open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == integrity['archive_sha256'], 'Archive hash mismatch'
with tarfile.open(archive, 'r:gz') as package:
    member = package.getmember('bin/ipatool-2.8.1-windows-amd64.exe')
    assert member.isfile(), 'Expected an executable file'
    data = package.extractfile(member).read()
assert hashlib.sha256(data).hexdigest() == integrity['executable_sha256'], 'Executable hash mismatch'
target = root / 'vendor/bin/ipatool-2.8.1-windows-amd64.exe'
target.parent.mkdir(parents=True, exist_ok=True)
target.write_bytes(data)
