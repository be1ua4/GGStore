"""Device PNGs or public Apple artwork; no account cookies or disk cache."""
import json
import re
from collections import deque
from urllib.parse import urlsplit, urlencode

from PySide6.QtCore import QObject, Signal, QTimer, QUrl, QByteArray, QBuffer, QIODevice, QSize, Qt, QRectF
from PySide6.QtGui import QImageReader, QPixmap, QIcon, QPainter, QColor, QPainterPath, QFont
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply


def artwork_url(value):
    if not isinstance(value, str) or len(value) > 4096:
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == 'https' and parsed.hostname is not None
                and parsed.hostname.endswith('.mzstatic.com') and not parsed.username
                and not parsed.password and parsed.port in (None, 443) and not parsed.fragment)
    except ValueError:
        return False


def placeholder(name):
    pixmap = QPixmap(80, 80)
    pixmap.setDevicePixelRatio(2.0)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor('#2c2c34'))
    painter.drawRoundedRect(QRectF(0, 0, 40, 40), 9, 9)
    painter.setPen(QColor('#b7c8e5'))
    font = QFont('Segoe UI')
    font.setPixelSize(20)
    font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(font)
    painter.drawText(QRectF(0, 0, 40, 40), Qt.AlignmentFlag.AlignCenter, (str(name).strip() or '?')[0].upper())
    painter.end()
    return QIcon(pixmap)


class IconLoader(QObject):
    ready = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.manager = QNetworkAccessManager(self)
        self.replies = set()
        self.generation = 0
        self.cache = {}
        self.images = deque()
        self.lookups = deque()
        self.bundles = {}
        self.retried_us = set()
        self.country = 'us'
        self.source_signature = None
        self.lookup_timer = QTimer(self)
        self.lookup_timer.setInterval(450)
        self.lookup_timer.timeout.connect(self.lookup_next)

    def clear(self):
        self.source_signature = None
        self.generation += 1
        self.lookup_timer.stop()
        self.images.clear()
        self.lookups.clear()
        self.retried_us.clear()
        for reply in list(self.replies):
            reply.abort()

    def _cached_icon(self, country, identifier, bundle):
        for key in ((country, identifier, bundle), (country, identifier, ''), ('us', identifier, bundle), ('us', identifier, '')):
            icon = self.cache.get(key)
            if icon is not None:
                return icon
        return None

    def load(self, apps, country='us'):
        country = country.lower() if isinstance(country, str) and re.fullmatch('[A-Za-z]{2}', country) else 'us'
        signature = (country, tuple(sorted((str(app.get('id', '')), str(app.get('bundleID', '')),
                     str(app.get('artwork', '')), app.get('iconPNG') if isinstance(app.get('iconPNG'), bytes) else b'') for app in apps)))
        if signature == self.source_signature:
            # Sorting/repainting does not restart queued network work. Re-emit
            # already decoded icons to the newly ordered rows by identity.
            for app in apps:
                identifier = str(app.get('id', ''))
                icon = self._cached_icon(country, identifier, str(app.get('bundleID', '')))
                if icon is not None:
                    self.ready.emit(identifier, icon)
            return
        self.clear()
        self.source_signature = signature
        self.country = country
        missing = []
        self.bundles = {str(app['id']): str(app.get('bundleID', '')) for app in apps if app.get('id')}
        for app in apps:
            identifier = str(app.get('id', ''))
            if not re.fullmatch('[1-9][0-9]{0,18}', identifier):
                continue
            bundle = self.bundles.get(identifier, '')
            local = app.get('iconPNG')
            if isinstance(local, bytes) and len(local) <= 512 * 1024 and self.decode(identifier, local):
                continue
            cached = self._cached_icon(self.country, identifier, bundle)
            if cached is not None:
                self.ready.emit(identifier, cached)
            elif artwork_url(app.get('artwork')):
                self.images.append((identifier, app['artwork']))
            else:
                missing.append(identifier)
        for i in range(0, len(missing), 50):
            self.lookups.append((self.country, missing[i:i + 50]))
        self.pump_images()
        if self.lookups:
            self.lookup_next()
            self.lookup_timer.start()

    def load_local(self, apps):
        self.clear()
        self.bundles = {str(app['id']): str(app.get('bundleID', '')) for app in apps if app.get('id')}
        for app in apps:
            data = app.get('iconPNG')
            if app.get('id') and isinstance(data, bytes) and len(data) <= 512 * 1024:
                self.decode(str(app['id']), data)

    def request(self, url, callback, limit):
        generation = self.generation
        req = QNetworkRequest(QUrl(url))
        req.setTransferTimeout(12000)
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        req.setAttribute(QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual)
        req.setAttribute(QNetworkRequest.Attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)
        req.setRawHeader(b'User-Agent', b'GGStore/1.0 artwork')
        reply = self.manager.get(req)
        reply.setReadBufferSize(limit + 1)
        self.replies.add(reply)
        body = bytearray()

        def consume():
            body.extend(bytes(reply.readAll()))
            if len(body) > limit:
                reply.abort()

        def finish():
            consume()
            self.replies.discard(reply)
            if (generation == self.generation and len(body) <= limit
                    and reply.error() == QNetworkReply.NetworkError.NoError
                    and reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200):
                callback(bytes(body))
            reply.deleteLater()
            self.pump_images()

        reply.readyRead.connect(consume)
        reply.finished.connect(finish)

    def lookup_next(self):
        if not self.lookups:
            self.lookup_timer.stop()
            return
        if len(self.replies) >= 8:
            return
        item = self.lookups.popleft()
        country, ids = item if isinstance(item, tuple) else (self.country, item)
        url = 'https://itunes.apple.com/lookup?' + urlencode({'id': ','.join(ids), 'entity': 'software', 'country': country})

        def metadata(data):
            found = set()
            try:
                results = json.loads(data).get('results', [])
                if not isinstance(results, list) or len(results) > 200:
                    return
                for entry in results:
                    identifier = str(entry.get('trackId', ''))
                    expected = self.bundles.get(identifier)
                    # Preserve purchase names and reject a different bundle's icon.
                    if identifier not in ids or (expected and entry.get('bundleId') != expected):
                        continue
                    found.add(identifier)
                    art = entry.get('artworkUrl100') or entry.get('artworkUrl512') or entry.get('artworkUrl60')
                    if artwork_url(art):
                        self.images.append((identifier, art))
            except (ValueError, TypeError, AttributeError):
                return
            if country != 'us':
                missing_us = [i for i in ids if i not in found and i not in self.retried_us]
                if missing_us:
                    self.retried_us.update(missing_us)
                    self.lookups.append(('us', missing_us))
                    if not self.lookup_timer.isActive():
                        self.lookup_timer.start()
            self.pump_images()

        self.request(url, metadata, 1024 * 1024)

    def pump_images(self):
        while self.images and len(self.replies) < 8:
            identifier, url = self.images.popleft()
            self.request(url, lambda data, identifier=identifier: self.decode(identifier, data), 2 * 1024 * 1024)

    def decode(self, identifier, data):
        buffer = QBuffer()
        buffer.setData(QByteArray(data))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buffer)
        if bytes(reader.format()).lower() not in (b'png', b'jpeg', b'jpg', b'webp'):
            return
        size = reader.size()
        if not size.isValid() or size.width() > 2048 or size.height() > 2048:
            return
        reader.setScaledSize(QSize(80, 80))
        decoded = reader.read()
        if decoded.isNull():
            return
        decoded.setDevicePixelRatio(2.0)
        pixmap = QPixmap(80, 80)
        pixmap.setDevicePixelRatio(2.0)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, 40, 40), 9, 9)
        painter.setClipPath(clip)
        painter.drawImage(QRectF(0, 0, 40, 40), decoded)
        painter.end()
        icon = QIcon(pixmap)
        if len(self.cache) >= 1000:
            self.cache.pop(next(iter(self.cache)))
        bundle = self.bundles.get(identifier, '')
        self.cache[(self.country, identifier, bundle)] = icon
        self.cache[(self.country, identifier, '')] = icon
        self.ready.emit(identifier, icon)
        return True
