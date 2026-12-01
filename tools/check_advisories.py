"""Inventory known advisories. This does not detect malware or prove safety.

Only public dependency names/versions are submitted to OSV, never account data.
"""
import importlib.metadata
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import requests
from go_build_info import read_build_info

root = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser()
parser.add_argument('--binary', default='vendor/bin/gg-ipa-engine.exe')
parser.add_argument('--output', default='upstream/engine-advisory-report.json')
options=parser.parse_args()
queries = []
for dist in importlib.metadata.distributions():
    queries.append({'package': {'name': dist.metadata['Name'], 'ecosystem': 'PyPI'},
                    'version': dist.version})
build_info = read_build_info(root / options.binary)
for dependency in build_info['dependencies']:
    queries.append({'package': {'name': dependency['name'], 'ecosystem': 'Go'},
                    'version': dependency['version']})
queries.append({'package': {'name': 'stdlib', 'ecosystem': 'Go'},
                'version': build_info['compiler'].removeprefix('go')})
results = []
for start in range(0, len(queries), 100):
    batch = queries[start:start + 100]
    response = requests.post('https://api.osv.dev/v1/querybatch',
                             json={'queries': batch}, timeout=(10, 30))
    response.raise_for_status()
    entries = response.json()['results']
    if len(entries) != len(batch):
        raise RuntimeError('Incomplete OSV response')
    for query, answer in zip(batch, entries):
        results.append({'query': query, 'response': answer})
findings = [entry for entry in results if entry['response'].get('vulns')]
report = {'checked_at_utc': datetime.now(timezone.utc).isoformat(),
          'binary_sha256':hashlib.sha256((root/options.binary).read_bytes()).hexdigest(),
          'scope': 'Installed Python environment and build metadata of the pinned Windows binary; no reachability or malware assessment',
          'go_build': build_info,
          'limitations': ['Build metadata is a claim embedded by the binary builder, not independent source attestation.',
                          'Unicorn, Qt native components and runtime downloads need separate review.',
                          'No known advisory match is not a security guarantee.'],
          'package_count': len(results), 'packages_with_matches': len(findings),
          'results': results}
target = root / options.output
target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'packages_checked': len(results), 'packages_with_matches': len(findings),
                  'findings': [{'package': f['query']['package'], 'version': f['query']['version'],
                                'ids': [v['id'] for v in f['response']['vulns']]} for f in findings]}, indent=2))
