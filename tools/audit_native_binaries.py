"""Inspect PE hardening flags and Authenticode presence across bundled native binaries."""
import hashlib
import json
import sys
from pathlib import Path

import pefile

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from ggapp.release import VERSION

EXTENSIONS = {'.exe', '.dll', '.pyd'}


def inspect_binary(path: Path, scope: str) -> dict:
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    pe = pefile.PE(str(path), fast_load=True)
    try:
        dc = pe.OPTIONAL_HEADER.DllCharacteristics
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_SECURITY']])
        sec = next((d for d in pe.OPTIONAL_HEADER.DATA_DIRECTORY if d.name == 'IMAGE_DIRECTORY_ENTRY_SECURITY'), None)
        has_sig = bool(sec and sec.VirtualAddress != 0 and sec.Size != 0)
        return {
            'scope': scope,
            'path': path.relative_to(root).as_posix(),
            'bytes': path.stat().st_size,
            'sha256': digest,
            'aslr': bool(dc & 0x0040),
            'high_entropy_va': bool(dc & 0x0020),
            'dep': bool(dc & 0x0100),
            'cfg': bool(dc & 0x4000),
            'has_authenticode_table': has_sig,
        }
    finally:
        pe.close()


def main():
    targets = []
    dist_dir = root / 'dist' / 'GGStore'
    if dist_dir.is_dir():
        for p in sorted(dist_dir.rglob('*')):
            if p.is_file() and p.suffix.lower() in EXTENSIONS:
                targets.append((p, 'dist'))
    setup_exe = root / 'dist' / 'GGStore-Setup.exe'
    if setup_exe.is_file():
        targets.append((setup_exe, 'installer'))
    runtime_dir = root / 'toolchains' / 'native-audit-profile'
    if runtime_dir.is_dir():
        for p in sorted(runtime_dir.rglob('*')):
            if p.is_file() and p.suffix.lower() in EXTENSIONS:
                targets.append((p, 'unicorn_runtime'))

    entries = [inspect_binary(p, scope) for p, scope in targets]
    dist_entries = [e for e in entries if e['scope'] == 'dist']
    summary = {
        'version': VERSION,
        'total_binaries': len(entries),
        'dist_binary_count': len(dist_entries),
        'dist_binary_bytes': sum(e['bytes'] for e in dist_entries),
        'missing_aslr': [e['path'] for e in entries if not e['aslr']],
        'missing_dep': [e['path'] for e in entries if not e['dep']],
        'missing_high_entropy_va': [e['path'] for e in entries if not e['high_entropy_va']],
        'missing_cfg_count': sum(1 for e in entries if not e['cfg']),
        'missing_authenticode_table_count': sum(1 for e in entries if not e['has_authenticode_table']),
    }
    report = {'summary': summary, 'binaries': entries}
    out = root / f'upstream/native-binary-audit-{VERSION.replace(".", "")}.json'
    out.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
