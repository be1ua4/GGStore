import base64
import hashlib
import json
import os
import stat
import tempfile
import unittest
import zipfile
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from PySide6.QtCore import QObject,Signal,QByteArray
from PySide6.QtWidgets import QApplication
from ggapp import updates
from ggapp.gui import UpdateDialog


class StalledReply(QObject):
    readyRead=Signal()
    finished=Signal()
    aborted=False
    def setReadBufferSize(self,*args): pass
    def readAll(self): return QByteArray()
    def abort(self):
        self.aborted=True
        self.finished.emit()


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def fixture(self,**changes):
        private=Ed25519PrivateKey.generate() # Ephemeral test key, never the release key.
        public=private.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw).hex()
        now=datetime(2026,12,1,tzinfo=timezone.utc)
        data={'schema':1,'app':'ggstore','repository':updates.UPDATE_REPOSITORY,'platform':'windows-x64',
              'version':'1.1.0','filename':'GGStore-1.1.0-windows-x64.zip','size':20,'sha256':'a'*64,
              'issued_at':now.isoformat(),'expires_at':(now+timedelta(days=30)).isoformat()}
        data.update(changes)
        payload=json.dumps(data).encode()
        body=json.dumps({'payload':base64.b64encode(payload).decode(),'signature':base64.b64encode(private.sign(payload)).decode()}).encode()
        return body,public,now
    def test_signed_metadata_matches_repo_platform_tag_and_version(self):
        body,key,now=self.fixture()
        result=updates.verify_manifest(body,key,current='1.0.0',expected='1.1.0',now=now)
        self.assertEqual(result['version'],'1.1.0')
        with self.assertRaises(ValueError):
            updates.verify_manifest(body,key,current='1.2.0',now=now)
        with self.assertRaises(ValueError):
            updates.verify_manifest(body,key,expected='1.3.0',now=now)
    def test_tampering_wrong_key_expiry_and_foreign_payload_rejected(self):
        body,key,now=self.fixture()
        envelope=json.loads(body)
        envelope['payload']=base64.b64encode(base64.b64decode(envelope['payload'])+b' ').decode()
        with self.assertRaises(ValueError):
            updates.verify_manifest(json.dumps(envelope).encode(),key,now=now)
        for changes in ({'repository':'attacker/other'},{'platform':'linux'},
                        {'expires_at':now.isoformat()},{'size':True},{'size':2**40},
                        {'sha256':'wrong'},{'filename':'../../evil.exe'},
                        {'issued_at':(now+timedelta(days=2)).isoformat()},
                        {'expires_at':(now+timedelta(days=365)).isoformat()}):
            body,key,now=self.fixture(**changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                updates.verify_manifest(body,key,now=now)
        body,key,now=self.fixture()
        with self.assertRaises(ValueError):
            updates.verify_manifest(body,'00'*32,now=now)
    def test_version_and_manifest_redirect_allowlist(self):
        for value in ('0.15-beta','01.1','1.-2','1.2.exe','1.٢'):
            with self.assertRaises(ValueError): updates.version_tuple(value)
        self.assertTrue(updates.allowed_manifest_url('https://release-assets.githubusercontent.com/a?signature=synthetic','1.1.0'))
        for value in ('http://release-assets.githubusercontent.com/a','https://github.com.evil.invalid/a',
                      'https://user:pass@github.com/be1ua4/GGStore/releases/download/v1.1.0/ggstore-update.json',
                      'https://github.com/attacker/GGStore/releases/download/v1.1.0/ggstore-update.json'):
            self.assertFalse(updates.allowed_manifest_url(value,'1.1.0'))
    def test_close_cancels_stalled_request_without_waiting(self):
        dialog=UpdateDialog(None)
        reply=StalledReply()
        requests=[]
        def capture(request):
            requests.append(request)
            return reply
        with patch.object(dialog.checker.manager,'get',capture):
            dialog.checker.check()
            dialog.reject()
        self.assertTrue(reply.aborted)
        self.assertFalse(dialog.checker.deadline.isActive())
        self.assertFalse(requests[0].hasRawHeader('Authorization'))
        self.assertFalse(requests[0].hasRawHeader('Cookie'))
    def test_unprepared_release_does_not_claim_latest_or_open_browser(self):
        checker=updates.UpdateChecker()
        errors=[]
        checker.failed.connect(errors.append)
        with patch.object(checker,'request') as request:
            checker.release_loaded(json.dumps({'draft':False,'prerelease':False,'tag_name':'v1.1.0','assets':[]}).encode())
            request.assert_not_called()
        self.assertTrue(errors)

    def test_archive_url_allowlist(self):
        name='GGStore-1.1.0-windows-x64.zip'
        self.assertTrue(updates.allowed_archive_url(f'https://github.com/be1ua4/GGStore/releases/download/v1.1.0/{name}','1.1.0',name))
        self.assertTrue(updates.allowed_archive_url('https://objects.githubusercontent.com/pkg?sig=1','1.1.0',name))
        for bad in (f'http://github.com/be1ua4/GGStore/releases/download/v1.1.0/{name}',
                    f'https://github.com/attacker/GGStore/releases/download/v1.1.0/{name}',
                    'https://github.com/be1ua4/GGStore/releases/download/v1.1.0/other.zip',
                    'https://user:pass@objects.githubusercontent.com/pkg'):
            self.assertFalse(updates.allowed_archive_url(bad,'1.1.0',name))

    def test_safe_extract_update_verifies_hash_provenance_and_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            exe_bytes=b'MZ-synthetic-exe'
            prov={'files':{'GGStore.exe':hashlib.sha256(exe_bytes).hexdigest()}}
            prov_bytes=json.dumps(prov).encode()
            archive=root/'update.zip'
            with zipfile.ZipFile(archive,'w') as zf:
                zf.writestr('GGStore/GGStore.exe',exe_bytes)
                zf.writestr('GGStore/BUILD-PROVENANCE.json',prov_bytes)
            digest=hashlib.sha256(archive.read_bytes()).hexdigest()
            size=archive.stat().st_size
            extracted=updates.safe_extract_update(archive,root/'ok',digest,size)
            self.assertEqual((extracted/'GGStore.exe').read_bytes(),exe_bytes)
            with self.assertRaises(ValueError):
                updates.safe_extract_update(archive,root/'bad-hash','0'*64,size)
            bad_zip=root/'evil.zip'
            with zipfile.ZipFile(bad_zip,'w') as zf:
                info=zipfile.ZipInfo('GGStore/../evil.exe')
                zf.writestr(info,b'bad')
            with self.assertRaises(ValueError):
                updates.safe_extract_update(bad_zip,root/'bad-zip',hashlib.sha256(bad_zip.read_bytes()).hexdigest(),bad_zip.stat().st_size)
            sym_zip=root/'sym.zip'
            with zipfile.ZipFile(sym_zip,'w') as zf:
                info=zipfile.ZipInfo('GGStore/GGStore.exe')
                info.external_attr=(stat.S_IFLNK|0o777)<<16
                zf.writestr(info,b'target')
            with self.assertRaises(ValueError):
                updates.safe_extract_update(sym_zip,root/'bad-sym',hashlib.sha256(sym_zip.read_bytes()).hexdigest(),sym_zip.stat().st_size)
            tamper_zip=root/'tamper.zip'
            with zipfile.ZipFile(tamper_zip,'w') as zf:
                zf.writestr('GGStore/GGStore.exe',b'tampered')
                zf.writestr('GGStore/BUILD-PROVENANCE.json',prov_bytes)
            with self.assertRaises(ValueError):
                updates.safe_extract_update(tamper_zip,root/'bad-prov',hashlib.sha256(tamper_zip.read_bytes()).hexdigest(),tamper_zip.stat().st_size)

    def test_apply_staged_update_swaps_preserves_session_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.dict(os.environ,{'LOCALAPPDATA':str(root)}):
                app_dir=root/'GGStore'/'App'
                session_dir=root/'GG IPA'/'Session'
                staging=root/'GG IPA'/'Updates'/'staging-test'/'payload'
                app_dir.mkdir(parents=True)
                session_dir.mkdir(parents=True)
                staging.mkdir(parents=True)
                (app_dir/'GGStore.exe').write_bytes(b'old-exe')
                (session_dir/'session.dpapi').write_bytes(b'dpapi-data')
                (staging/'GGStore.exe').write_bytes(b'new-exe')
                updates.apply_staged_update(0,app_dir,staging,launch=False)
                self.assertEqual((app_dir/'GGStore.exe').read_bytes(),b'new-exe')
                self.assertEqual((session_dir/'session.dpapi').read_bytes(),b'dpapi-data')
                with patch.object(updates.shutil,'copytree',side_effect=OSError('disk full')):
                    with self.assertRaises(OSError):
                        updates.apply_staged_update(0,app_dir,staging,launch=False)
                self.assertEqual((app_dir/'GGStore.exe').read_bytes(),b'new-exe')

    def test_background_update_banner_and_prefetched_dialog(self):
        from ggapp.gui import Window
        app=QApplication.instance() or QApplication([])
        win=Window(autostart=False)
        self.assertFalse(win.update_banner.isVisible())
        self.assertFalse(win.update_pill.isVisible())
        sample={
            'newer':True,
            'version':'1.2.0',
            'release_url':'https://github.com/be1ua4/GGStore/releases/tag/v1.2.0',
            'download_url':'https://github.com/be1ua4/GGStore/releases/download/v1.2.0/GGStore-1.2.0-windows-x64.zip',
            'filename':'GGStore-1.2.0-windows-x64.zip',
            'size':1234,
            'sha256':'a'*64,
        }
        win._on_bg_update_found(sample)
        app.processEvents()
        self.assertTrue(win.update_banner.isVisibleTo(win))
        self.assertTrue(win.update_pill.isVisibleTo(win))
        self.assertIn('1.2.0',win.update_banner_label.text())
        win._dismiss_update_banner()
        self.assertFalse(win.update_banner.isVisibleTo(win))
        self.assertTrue(win.update_pill.isVisibleTo(win))
        dlg=UpdateDialog(win,prefetched=sample)
        self.assertEqual(dlg.update_info['version'],'1.2.0')
        self.assertIn('1.2.0',dlg.note.text())
        dlg.deleteLater()
        win.close()
