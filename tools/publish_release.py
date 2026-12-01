"""Publish GG IPA release assets to GitHub Releases using git credential manager."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from ggapp.release import UPDATE_REPOSITORY, VERSION


def _github_token() -> str:
    proc = subprocess.run(
        ['git', 'credential', 'fill'],
        input='protocol=https\nhost=github.com\n\n',
        capture_output=True,
        text=True,
        check=True,
    )
    for line in proc.stdout.splitlines():
        if line.startswith('password='):
            token = line.split('=', 1)[1].strip()
            if token:
                return token
    raise SystemExit('GitHub token not available from git credential fill.')


def main():
    tag = f'v{VERSION}'
    assets = [
        root / 'dist' / 'GGStore-Setup.exe',
        root / 'dist' / f'GGStore-{VERSION}-windows-x64.zip',
        root / 'dist' / 'ggstore-update.json',
    ]
    for path in assets:
        if not path.is_file():
            raise SystemExit(f'Missing release asset: {path}')

    token = _github_token()
    session = requests.Session()
    retries = Retry(total=3, connect=3, read=2, backoff_factor=1.5,
                    status_forcelist=[500, 502, 503, 504],
                    allowed_methods=['GET', 'DELETE', 'POST'])
    session.mount('https://', HTTPAdapter(max_retries=retries))
    session.headers.update({
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'GG-IPA-release-publisher',
    })
    api = f'https://api.github.com/repos/{UPDATE_REPOSITORY}'
    repo_resp = session.get(api, timeout=(30, 60))
    repo_resp.raise_for_status()
    repo_info = repo_resp.json()

    rel_resp = session.get(f'{api}/releases/tags/{tag}', timeout=(30, 60))
    if rel_resp.status_code == 404:
        rel_resp = session.post(
            f'{api}/releases',
            json={
                'tag_name': tag,
                'target_commitish': 'main',
                'name': f'GGStore {VERSION}',
                'body': (
                    f'### Установка GGStore {VERSION} (Windows 10/11 x64)\n\n'
                    f'- **Установщик (рекомендуется):** `GGStore-Setup.exe` — выбор папки, автообновление существующей установки, ярлыки и чистый деинсталлятор.\n'
                    f'- **Портативная версия:** `GGStore-{VERSION}-windows-x64.zip`.\n'
                    f'- Подписанные метаданные обновления: `ggstore-update.json` (Ed25519).\n'
                ),
                'draft': False,
                'prerelease': False,
            },
            timeout=(30, 60),
        )
    rel_resp.raise_for_status()
    release = rel_resp.json()
    upload_base = release['upload_url'].split('{', 1)[0]
    existing = {a['name']: a['id'] for a in release.get('assets', [])}

    uploaded = []
    for path in assets:
        if path.name in existing:
            del_resp = session.delete(f'{api}/releases/assets/{existing[path.name]}', timeout=(30, 60))
            del_resp.raise_for_status()
        ctype = 'application/json' if path.suffix == '.json' else 'application/zip' if path.suffix == '.zip' else 'application/octet-stream'
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            stream.seek(0)
            up_resp = session.post(
                f'{upload_base}?name={path.name}',
                data=stream,
                headers={'Content-Type': ctype},
                timeout=(30, 300),
            )
            up_resp.raise_for_status()
            item = up_resp.json()
        uploaded.append({
            'name': item['name'],
            'size': item['size'],
            'sha256': digest,
            'download_url': item['browser_download_url'],
        })

    print(json.dumps({
        'repository': UPDATE_REPOSITORY,
        'private': repo_info.get('private'),
        'tag': tag,
        'release_url': release['html_url'],
        'assets': uploaded,
    }, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
