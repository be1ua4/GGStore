import subprocess
import sys
import shutil
import argparse
import hashlib
import json
import importlib.metadata as metadata
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser()
parser.add_argument('--name', default='GGStore')
options = parser.parse_args()
if options.name not in ('GGStore', 'GG-IPA', 'GG-IPA-Test', 'GG-IPA-Private', 'GG-IPA-2FA', 'GG-IPA-2FA-Fix', 'GG-IPA-0.4.2', 'GG-IPA-0.5', 'GG-IPA-0.6', 'GG-IPA-0.7', 'GG-IPA-0.8', 'GG-IPA-0.9', 'GG-IPA-0.10', 'GG-IPA-0.11', 'GG-IPA-0.12', 'GG-IPA-0.13', 'GG-IPA-0.14', 'GG-IPA-0.15', 'GG-IPA-0.16', 'GG-IPA-0.17'):
    parser.error('Unsupported build name')
engine=json.loads((root/'upstream/engine-integrity.json').read_text('utf-8'))
actual=hashlib.sha256((root/'vendor/bin/gg-ipa-engine.exe').read_bytes()).hexdigest()
if actual!=engine['executable_sha256']:
    raise SystemExit('Engine integrity check failed.')
report=json.loads((root/'upstream/engine-advisory-report.json').read_text('utf-8'))
if report.get('binary_sha256')!=actual or report.get('packages_with_matches')!=0:
    raise SystemExit('Missing, stale or non-zero engine advisory check. Run tools/check_advisories.py.')
normalize=lambda name:re.sub(r'[-_.]+','-',name).lower()
checked={normalize(entry['query']['package']['name']):entry['query']['version']
         for entry in report['results'] if entry['query']['package']['ecosystem']=='PyPI'}
for dist in metadata.distributions():
    if checked.get(normalize(dist.metadata['Name']))!=dist.version:
        raise SystemExit('Build environment differs from the advisory report: '+dist.metadata['Name'])
inputs=[root/'main.py',*sorted((root/'ggapp').glob('*.py')),root/'requirements-hashed.txt']
source_hashes={path.relative_to(root).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}
subprocess.run([
    sys.executable, '-m', 'PyInstaller', '--noconfirm',
    '--windowed', '--name', options.name,
    '--icon', str(root / 'ggapp/assets/ggstore.ico'),
    '--add-binary', f'{root / "vendor/bin/gg-ipa-engine.exe"};vendor/bin',
    '--add-data', f'{root / "upstream/engine-integrity.json"};upstream',
    '--add-data', f'{root / "ggapp/assets"};ggapp/assets',
    '--add-data', f'{root / "THIRD_PARTY_NOTICES.md"};.',
    '--add-data', f'{root / "SECURITY.md"};.',
    '--add-data', f'{root / "AUTHENTICATION_AUDIT.md"};.',
    '--add-data', f'{root / "SOURCE_AUDIT_015.md"};.',
    '--add-data', f'{root / "NATIVE_SECURITY_REVIEW.md"};.',
    '--add-data', f'{root / "UPDATE_DESIGN.md"};.',
    '--add-data', f'{root / "LICENSE"};.',
    '--add-data', f'{root / "licenses"};licenses',
    '--collect-data', 'pymobiledevice3',
    '--collect-data', 'winpty',
    '--exclude-module', 'PySide6.QtWebEngineCore',
    '--exclude-module', 'PySide6.QtWebEngineWidgets',
    '--exclude-module', 'PIL',
    '--exclude-module', 'IPython',
    '--exclude-module', 'jedi',
    '--exclude-module', 'parso',
    '--exclude-module', 'setuptools',
    '--exclude-module', 'pkg_resources',
    '--exclude-module', 'av',
    '--exclude-module', 'fastapi',
    '--exclude-module', 'uvicorn',
    '--exclude-module', 'starlette',
    '--exclude-module', 'typer',
    '--exclude-module', 'matplotlib',
    '--exclude-module', 'tkinter',
    str(root / 'main.py'),
], cwd=root, check=True)
if any(hashlib.sha256(path.read_bytes()).hexdigest()!=source_hashes[path.relative_to(root).as_posix()] for path in inputs):
    raise SystemExit('Application sources changed during packaging; rebuild required.')
if hashlib.sha256((root/'vendor/bin/gg-ipa-engine.exe').read_bytes()).hexdigest()!=actual:
    raise SystemExit('Engine changed during packaging; rebuild required.')
for name in ('README.md', 'THIRD_PARTY_NOTICES.md', 'SECURITY.md', 'AUTHENTICATION_AUDIT.md', 'SOURCE_AUDIT_015.md', 'NATIVE_SECURITY_REVIEW.md', 'UPDATE_DESIGN.md', 'LICENSE'):
    shutil.copy2(root / name, root / 'dist' / options.name / name)
distribution=root/'dist'/options.name
provenance={'engine_sha256':actual,'engine_manifest':engine,
            'python_version':sys.version,'wrapper_sources':source_hashes,
            'files':{path.relative_to(distribution).as_posix():hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in distribution.rglob('*') if path.is_file()},
            'signed':False,'release_status':'private alpha; not independently audited'}
(distribution/'BUILD-PROVENANCE.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
