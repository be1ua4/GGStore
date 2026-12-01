"""Credential-free GitHub release checks; no automatic execution or replacement."""
import base64
import json
import re
from datetime import datetime,timezone,timedelta
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PySide6.QtCore import QObject,Signal,QTimer,QUrl
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkReply
from .release import VERSION,UPDATE_REPOSITORY,UPDATE_PUBLIC_KEY


def version_tuple(value):
    if not isinstance(value,str) or not re.fullmatch(r'(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})(?:\.(0|[1-9][0-9]{0,2}))?',value):
        raise ValueError('Некорректная версия обновления.')
    parts=[int(part) for part in value.split('.')]
    return tuple((parts+[0])[:3])


def no_duplicates(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError('Повторяющееся поле метаданных.')
        result[key]=value
    return result


def verify_manifest(body,key,*,current=VERSION,expected=None,now=None):
    """Verify exact signed bytes, repository, platform, age, version and package digest."""
    try:
        if len(body)>65536:
            raise ValueError()
        envelope=json.loads(body,object_pairs_hook=no_duplicates)
        if not isinstance(envelope,dict) or set(envelope)!={'payload','signature'}:
            raise ValueError()
        payload=base64.b64decode(envelope['payload'],validate=True)
        signature=base64.b64decode(envelope['signature'],validate=True)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(signature,payload)
        data=json.loads(payload,object_pairs_hook=no_duplicates)
        if not isinstance(data,dict) or type(data.get('schema')) is not int or data.get('schema')!=1 or data.get('app')!='gg-ipa' or data.get('repository')!=UPDATE_REPOSITORY or data.get('platform')!='windows-x64':
            raise ValueError()
        version=data['version']
        parsed=version_tuple(version)
        if parsed<version_tuple(current) or expected is not None and version!=expected:
            raise ValueError()
        now=now or datetime.now(timezone.utc)
        issued=datetime.fromisoformat(data['issued_at'])
        expires=datetime.fromisoformat(data['expires_at'])
        if issued.utcoffset()!=timedelta(0) or expires.utcoffset()!=timedelta(0) or not issued<=now+timedelta(minutes=5) or not now<expires or not timedelta(0)<expires-issued<=timedelta(days=31):
            raise ValueError()
        if type(data.get('size')) is not int or not 0<data['size']<=1024**3 or not isinstance(data.get('sha256'),str) or not re.fullmatch('[a-f0-9]{64}',data['sha256']):
            raise ValueError()
        if data.get('filename')!=f'GG-IPA-{version}-windows-x64.zip':
            raise ValueError()
        return {key:data[key] for key in ('version','filename','size','sha256','expires_at')}
    except Exception:
        raise ValueError('Не удалось подтвердить подпись, срок действия или версию обновления. Установка не выполнялась.') from None


def allowed_manifest_url(url,version):
    try:
        parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443) or parsed.fragment:
            return False
        if parsed.hostname=='github.com':
            return parsed.path==f'/{UPDATE_REPOSITORY}/releases/download/v{version}/gg-ipa-update.json'
        return parsed.hostname in ('release-assets.githubusercontent.com','objects.githubusercontent.com')
    except ValueError:
        return False


class UpdateChecker(QObject):
    result=Signal(object)
    failed=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.manager=QNetworkAccessManager(self)
        self.reply=None
        self.generation=0
        self.deadline=QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda:self.fail('Проверка обновлений заняла больше 25 секунд. Попробуйте позже.'))
    def cancel(self):
        self.generation+=1
        self.deadline.stop()
        reply,self.reply=self.reply,None
        if reply is not None:
            reply.abort()
    def fail(self,message):
        self.cancel()
        self.failed.emit(message)
    def check(self):
        self.cancel()
        self.deadline.start(25000)
        self.request(f'https://api.github.com/repos/{UPDATE_REPOSITORY}/releases/latest',self.release_loaded)
    def request(self,url,callback,*,version=None,redirects=0):
        generation=self.generation
        request=QNetworkRequest(QUrl(url))
        request.setTransferTimeout(10000)
        request.setRawHeader(b'User-Agent',b'GG-IPA-update-check')
        request.setRawHeader(b'Accept',b'application/json')
        for attribute,value in ((QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.ManualRedirectPolicy),
                                (QNetworkRequest.Attribute.CookieLoadControlAttribute,QNetworkRequest.LoadControl.Manual),
                                (QNetworkRequest.Attribute.CookieSaveControlAttribute,QNetworkRequest.LoadControl.Manual)):
            request.setAttribute(attribute,value)
        reply=self.manager.get(request)
        self.reply=reply
        limit=65536 if version else 512*1024
        reply.setReadBufferSize(limit+1)
        body=bytearray()
        def consume():
            if generation!=self.generation:
                reply.readAll()
                return
            body.extend(bytes(reply.readAll()))
            if len(body)>limit:
                self.fail('Ответ сервера обновлений слишком большой. Обновление остановлено.')
        def finish():
            consume()
            if generation==self.generation:
                self.reply=None
                status=reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                redirect=reply.attribute(QNetworkRequest.Attribute.RedirectionTargetAttribute)
                if status in (301,302,303,307,308) and version and redirect and redirects<3:
                    target=reply.url().resolved(redirect).toString()
                    if allowed_manifest_url(target,version):
                        self.request(target,callback,version=version,redirects=redirects+1)
                    else:
                        self.fail('Сервер направил запрос за пределы разрешённых адресов обновления.')
                elif status==404:
                    self.fail('Подготовленный публичный релиз пока недоступен. Сайт GitHub может требовать публикацию релиза или открытый репозиторий.')
                elif reply.error()!=QNetworkReply.NetworkError.NoError or status!=200:
                    self.fail('GitHub не завершил проверку. Проверьте сеть или повторите позже.')
                else:
                    callback(bytes(body))
            reply.deleteLater()
        reply.readyRead.connect(consume)
        reply.finished.connect(finish)
    def release_loaded(self,body):
        try:
            data=json.loads(body,object_pairs_hook=no_duplicates)
            if data.get('draft') is not False or data.get('prerelease') is not False:
                raise ValueError()
            tag=data['tag_name']
            if not isinstance(tag,str) or not tag.startswith('v'):
                raise ValueError()
            version=tag[1:]
            version_tuple(version)
            expected=f'https://github.com/{UPDATE_REPOSITORY}/releases/download/v{version}/gg-ipa-update.json'
            assets=data['assets']
            if not isinstance(assets,list) or len(assets)>100 or not any(isinstance(asset,dict) and asset.get('name')=='gg-ipa-update.json' and asset.get('browser_download_url')==expected for asset in assets):
                raise ValueError()
            if not UPDATE_PUBLIC_KEY:
                self.fail('Ключ проверки обновлений ещё не настроен в этой сборке.')
                return
        except (ValueError,TypeError,KeyError,AttributeError):
            self.fail('Релиз ещё не подготовлен для проверяемого обновления: нужны подписанные метаданные gg-ipa-update.json.')
            return
        def verified(body):
            try:
                result=verify_manifest(body,UPDATE_PUBLIC_KEY,expected=version)
            except ValueError as error:
                self.fail(str(error))
            else:
                self.deadline.stop()
                self.result.emit(dict(result,newer=version_tuple(version)>version_tuple(VERSION),
                    release_url=f'https://github.com/{UPDATE_REPOSITORY}/releases/tag/v{version}'))
        self.request(expected,verified,version=version)
