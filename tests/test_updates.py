import base64
import json
import unittest
from datetime import datetime,timezone,timedelta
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
        data={'schema':1,'app':'gg-ipa','repository':updates.UPDATE_REPOSITORY,'platform':'windows-x64',
              'version':'0.16','filename':'GG-IPA-0.16-windows-x64.zip','size':20,'sha256':'a'*64,
              'issued_at':now.isoformat(),'expires_at':(now+timedelta(days=30)).isoformat()}
        data.update(changes)
        payload=json.dumps(data).encode()
        body=json.dumps({'payload':base64.b64encode(payload).decode(),'signature':base64.b64encode(private.sign(payload)).decode()}).encode()
        return body,public,now
    def test_signed_metadata_matches_repo_platform_tag_and_version(self):
        body,key,now=self.fixture()
        result=updates.verify_manifest(body,key,current='0.15',expected='0.16',now=now)
        self.assertEqual(result['version'],'0.16')
        with self.assertRaises(ValueError):
            updates.verify_manifest(body,key,current='0.17',now=now)
        with self.assertRaises(ValueError):
            updates.verify_manifest(body,key,expected='0.18',now=now)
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
        self.assertTrue(updates.allowed_manifest_url('https://release-assets.githubusercontent.com/a?signature=synthetic','0.16'))
        for value in ('http://release-assets.githubusercontent.com/a','https://github.com.evil.invalid/a',
                      'https://user:pass@github.com/be1ua4/ggapp/releases/download/v0.16/gg-ipa-update.json',
                      'https://github.com/attacker/ggapp/releases/download/v0.16/gg-ipa-update.json'):
            self.assertFalse(updates.allowed_manifest_url(value,'0.16'))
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
            checker.release_loaded(json.dumps({'draft':False,'prerelease':False,'tag_name':'v0.16','assets':[]}).encode())
            request.assert_not_called()
        self.assertTrue(errors)
