"""Cancellable public catalog request. No terminal, account cookies or QThread."""
import json
import math
import re
from urllib.parse import urlencode
from PySide6.QtCore import QObject, Signal, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from .core import app_id


def public_apps(body):
    data = json.loads(body)
    entries = data.get('results', [])
    if not isinstance(entries, list) or len(entries) > 200:
        raise ValueError('Некорректный ответ каталога Apple.')
    result = []
    for entry in entries:
        identifier = entry.get('trackId')
        if type(identifier) is not int or not 0 < identifier < 2**63:
            continue
        price = entry.get('price')
        known = type(price) in (int, float) and math.isfinite(price) and price >= 0
        result.append({
            'id': identifier,
            'name': str(entry.get('trackName') or 'Приложение')[:300],
            'bundleID': str(entry.get('bundleId') or '')[:255],
            'seller': str(entry.get('sellerName') or '')[:300],
            'price': price if known else None,
            'priceKnown': known,
            'currency': str(entry.get('currency') or '')[:8],
            'artwork': str(entry.get('artworkUrl100') or entry.get('artworkUrl512') or '')[:4096],
        })
    return result


class PublicSearch(QObject):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, parent=None, deadline_ms=15000):
        super().__init__(parent)
        self.manager = QNetworkAccessManager(self)
        self.reply = None
        self.generation = 0
        self.deadline_ms = deadline_ms
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self.timed_out)

    def cancel(self):
        self.generation += 1
        self.deadline.stop()
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()

    def timed_out(self):
        self.cancel()
        self.failed.emit('Apple не ответила за 15 секунд. Проверьте сеть или используйте локальный каталог.')

    def _build_url(self, query: str, country: str) -> tuple[str, bool]:
        try:
            direct_id = app_id(query)
            return 'https://itunes.apple.com/lookup?' + urlencode({'id': direct_id, 'entity': 'software', 'country': country}), True
        except ValueError:
            return 'https://itunes.apple.com/search?' + urlencode({'term': query[:120], 'country': country, 'entity': 'software', 'limit': 50}), False

    def start(self, query, country):
        self.cancel()
        if not isinstance(country, str) or not re.fullmatch('[a-zA-Z]{2}', country):
            self.failed.emit('Не определён регион магазина. Выберите регион или войдите в аккаунт.')
            return
        self.deadline.start(self.deadline_ms)
        self._start_request(query, country.lower(), allow_us_fallback=(country.lower() != 'us'))

    def _start_request(self, query: str, country: str, *, allow_us_fallback: bool):
        generation = self.generation
        url, _ = self._build_url(query, country)
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(10000)
        request.setRawHeader(b'User-Agent', b'GGStore/1.0 public-catalog')
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual)
        request.setAttribute(QNetworkRequest.Attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)
        reply = self.manager.get(request)
        self.reply = reply
        reply.setReadBufferSize(4 * 1024 * 1024 + 1)
        body = bytearray()

        def consume():
            if generation != self.generation:
                reply.readAll()
                return
            body.extend(bytes(reply.readAll()))
            if len(body) > 4 * 1024 * 1024:
                self.cancel()
                self.failed.emit('Ответ Apple слишком большой. Уточните название.')

        def finish():
            consume()
            if generation == self.generation:
                self.reply = None
                if reply.error() != QNetworkReply.NetworkError.NoError or reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) != 200:
                    self.deadline.stop()
                    self.failed.emit('Поиск Apple не завершён. Попробуйте позже; локальный каталог работает без сети.')
                else:
                    try:
                        apps = public_apps(body)
                    except (ValueError, TypeError, AttributeError):
                        self.deadline.stop()
                        self.failed.emit('Apple вернула неподдерживаемый ответ каталога.')
                    else:
                        if not apps and allow_us_fallback:
                            reply.deleteLater()
                            self._start_request(query, 'us', allow_us_fallback=False)
                            return
                        self.deadline.stop()
                        self.loaded.emit([{'apps': apps}])
            reply.deleteLater()

        reply.readyRead.connect(consume)
        reply.finished.connect(finish)
