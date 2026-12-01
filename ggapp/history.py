"""Observed device inventory, encrypted for this Windows user; never ownership."""
import hashlib
import json
import os
import tempfile
from pathlib import Path
import win32crypt

FIELDS = ('id','bundleID','name','version')


def remembered_apps(current, previous):
    result = [dict(app) for app in current]
    prior = {app.get('bundleID'):app for app in previous}
    for app in result:
        old = prior.get(app.get('bundleID'),{})
        if not app.get('id') and old.get('id'):
            app['id'] = old['id']
    bundles = {app.get('bundleID') for app in current}
    result.extend(dict(app,deviceState='previous') for app in previous
                  if app.get('bundleID') not in bundles)
    return result


class DeviceHistory:
    def __init__(self, folder=None):
        self.folder = Path(folder or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'GG IPA'/'DeviceHistory')
    def path(self, udid):
        return self.folder/(hashlib.sha256(udid.encode()).hexdigest()+'.dpapi')
    def load(self, udid):
        path=self.path(udid)
        if not path.exists():
            return []
        if path.is_symlink() or path.stat().st_size>8*1024*1024:
            raise ValueError('Историю устройства не удалось проверить.')
        _, plain=win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,1)
        data=json.loads(plain)
        if not isinstance(data,list) or len(data)>10000:
            raise ValueError('Некорректная история устройства.')
        return [{key:entry.get(key) for key in FIELDS} for entry in data
                if isinstance(entry,dict) and isinstance(entry.get('bundleID'),str)]
    def observe(self, udid, current):
        combined=remembered_apps(current,self.load(udid))
        safe=[{key:app.get(key) for key in FIELDS} for app in combined][:10000]
        plain=json.dumps(safe,ensure_ascii=False).encode('utf-8')
        encrypted=win32crypt.CryptProtectData(plain,'GG IPA device app history',None,None,None,1)
        self.folder.mkdir(parents=True,exist_ok=True)
        target=self.path(udid)
        if target.is_symlink():
            raise ValueError('Историю устройства не удалось сохранить.')
        with tempfile.NamedTemporaryFile(dir=self.folder,delete=False) as stream:
            temporary=Path(stream.name)
            stream.write(encrypted)
        try:
            os.replace(temporary,target)
        finally:
            temporary.unlink(missing_ok=True)
        return combined
