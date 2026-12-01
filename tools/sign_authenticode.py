"""Sign or verify Windows PE binaries with the pinned SDK signtool.exe."""
import argparse
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = [
    root / 'vendor/bin/gg-ipa-engine.exe',
    root / 'dist/GGStore/GGStore.exe',
    root / 'dist/GGStore-Setup.exe',
]


def load_signtool() -> Path:
    meta_path = root / 'upstream/windows-sdk-buildtools.json'
    if not meta_path.is_file():
        raise SystemExit('Missing upstream/windows-sdk-buildtools.json. Run tools/acquire_windows_sdk.py first.')
    meta = json.loads(meta_path.read_text('utf-8'))
    entry = meta['tools']['signtool.exe']
    signtool = (root / entry['path']).resolve()
    if not signtool.is_file() or not signtool.is_relative_to(root.resolve()):
        raise SystemExit('Pinned signtool.exe is missing.')
    with signtool.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != entry['sha256']:
            raise SystemExit('signtool.exe SHA-256 mismatch against upstream/windows-sdk-buildtools.json.')
    return signtool


def verify_file(signtool: Path, path: Path) -> dict:
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    proc = subprocess.run(
        [str(signtool), 'verify', '/pa', str(path)],
        capture_output=True,
        text=True,
    )
    return {
        'path': path.relative_to(root).as_posix() if path.resolve().is_relative_to(root.resolve()) else str(path),
        'sha256': digest,
        'signed': proc.returncode == 0,
        'returncode': proc.returncode,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--allow-unsigned', action='store_true')
    parser.add_argument('--pfx', type=Path)
    parser.add_argument('--thumbprint')
    parser.add_argument('--timestamp-url', default='http://timestamp.digicert.com')
    parser.add_argument('--files', nargs='*', type=Path)
    args = parser.parse_args()

    signtool = load_signtool()
    targets = [p if p.is_absolute() else (root / p) for p in args.files] if args.files else list(DEFAULT_TARGETS)
    targets = [p for p in targets if p.is_file()]
    if not targets:
        raise SystemExit('No target binaries found to sign or verify.')

    if args.verify_only:
        results = [verify_file(signtool, path) for path in targets]
        print(json.dumps({'signtool': str(signtool.relative_to(root)), 'results': results}, indent=2))
        if not args.allow_unsigned and not all(item['signed'] for item in results):
            raise SystemExit(1)
        return

    if bool(args.pfx) == bool(args.thumbprint):
        raise SystemExit('Specify either --pfx <path> or --thumbprint <40-hex-sha1>, or use --verify-only.')

    if args.pfx:
        if not args.pfx.is_file():
            raise SystemExit(f'PFX file not found: {args.pfx}')
        password = os.environ.get('GG_SIGN_PFX_PASSWORD')
        if password is None:
            password = getpass.getpass('PFX password: ')
        sign_flags = ['/f', str(args.pfx), '/p', password]
    else:
        thumb = args.thumbprint.strip().replace(' ', '').upper()
        if not re.fullmatch(r'[0-9A-F]{40}', thumb):
            raise SystemExit('Expected a 40-hex SHA-1 certificate thumbprint.')
        sign_flags = ['/sha1', thumb]

    results = []
    for path in targets:
        cmd = [str(signtool), 'sign', *sign_flags, '/fd', 'sha256', '/tr', args.timestamp_url, '/td', 'sha256', str(path)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f'Signing failed for {path.name} (exit {proc.returncode}).')
        verified = verify_file(signtool, path)
        if not verified['signed']:
            raise SystemExit(f'Post-sign verification failed for {path.name}.')
        results.append(verified)
    print(json.dumps({'signtool': str(signtool.relative_to(root)), 'signed_and_verified': results}, indent=2))


if __name__ == '__main__':
    main()
