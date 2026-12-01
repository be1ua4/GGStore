"""Credential-free packaged startup/GUI/engine check with an isolated profile."""
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
env = dict(os.environ, LOCALAPPDATA=str(root/'toolchains/test-profile'))
startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = subprocess.SW_HIDE
version = sys.argv[1] if len(sys.argv)>1 else '0.7'
if not (version in ('0.7','0.8','0.9','0.10','0.11','0.12','0.13','0.14','0.15','0.16','0.17') or version.startswith('1.')):
    raise SystemExit('Unsupported version')
exe = root/('dist/GGStore/GGStore.exe' if version.startswith('1.') else 'dist/GG-IPA/GG-IPA.exe' if version in ('0.16','0.17') else f'dist/GG-IPA-{version}/GG-IPA-{version}.exe')
report = root/f'upstream/frozen-check-{version.replace(".","")}.json'
for args in (['--self-check',str(report)], ['--smoke-test']):
    result = subprocess.run([str(exe),*args],cwd=root,env=env,
                            capture_output=True,timeout=45,startupinfo=startup)
    if result.returncode:
        raise SystemExit('Packaged check failed; exit code '+str(result.returncode))
print(json.dumps({'self_check':json.loads(report.read_text('utf-8')),
                  'isolated_startup_shutdown':'passed'}))
