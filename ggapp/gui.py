from __future__ import annotations

import asyncio
import os
import re
import sys
import time
import hashlib
from pathlib import Path
from queue import Queue, Empty
from threading import Event
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize, QUrl, QPointF
from PySide6.QtGui import QFont, QColor, QDesktopServices, QAction, QPainter, QPen, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QLineEdit, QComboBox, QFrame, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QProgressBar, QDialog,
    QMessageBox, QMenu, QInputDialog, QSizePolicy, QStyledItemDelegate,
    QStyleOptionViewItem, QStyle, QCheckBox)

from . import auth_shield
from .core import ROOT, library_folder, app_id
from .icons import IconLoader, placeholder
from .store import run_store, Cancelled, StoreError
from .theme import apply_dark_titlebar
from .verification import VerificationDialog
from .workflow import account_from_events, app_events, install_owned_app, probe_devices, merge_apps
from .catalog import complete_catalog, known_app_id, archive_search, favorite_apps, with_favorites
from .search import PublicSearch
from .updates import UpdateChecker, UpdateDownloader, launch_staged_updater
from .release import VERSION


def brand_pixmap(size=26):
    png = ROOT / 'ggapp' / 'assets' / 'ggstore.png'
    if png.is_file():
        pm = QPixmap(str(png))
        if not pm.isNull():
            scaled = pm.scaled(size * 2, size * 2, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(2.0)
            return scaled
    return None


def brand_icon():
    for path in (ROOT / 'ggapp' / 'assets' / 'ggstore.ico', ROOT / 'ggapp' / 'assets' / 'ggstore.png'):
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


STYLE = '''
QWidget { background: #121215; color: #f5f5f7; font-family: 'Segoe UI'; font-size: 13px; }
QLabel { background: transparent; }
QLabel#logo { background: #1b1b20; color: white; border: 1px solid #303038; border-radius: 7px; font-size: 12px; font-weight: 700; }
QLabel#brand { font-size: 17px; font-weight: 600; letter-spacing: -0.2px; }
QLabel#title { font-size: 25px; font-weight: 600; }
QLabel#cardTitle { font-size: 20px; font-weight: 600; }
QLabel#muted { color: #a1a1aa; }
QLabel#small { color: #8e8e98; font-size: 12px; }
QLabel#selected { font-size: 13px; font-weight: 500; }
QLabel#countPill { background: #1c1c22; color: #9a9aa6; border: 1px solid #2c2c34; border-radius: 10px; padding: 2px 9px; font-size: 12px; }
QFrame#card, QFrame#welcomeBanner { background: #1b1b1f; border: 1px solid #2c2c33; border-radius: 12px; }
QFrame#card QLabel, QFrame#welcomeBanner QLabel, QFrame#updateBanner QLabel, QWidget#credsRow { background: transparent; }
QFrame#updateBanner { background: #142234; border: 1px solid #264870; border-radius: 10px; }
QFrame#devicePill { background: #1b1b1f; border: 1px solid #2c2c33; border-radius: 10px; }
QFrame#actionBar { background: #1b1b1f; border: 1px solid #2c2c33; border-radius: 10px; }
QPushButton { background: #292930; border: 1px solid #3a3a43; border-radius: 8px; padding: 5px 12px; }
QPushButton:hover { background: #35353e; border-color: #4e4e5a; }
QPushButton:pressed { background: #202026; }
QPushButton:disabled { background: #1f1f24; border-color: #2a2a31; color: #6c6c76; }
QPushButton#primary { background: #0a84ff; color: white; border: none; padding: 6px 16px; font-weight: 600; border-radius: 8px; }
QPushButton#primary:hover { background: #2997ff; }
QPushButton#primary:pressed { background: #0070df; }
QPushButton#primary:disabled { background: #233345; color: #7a8a9c; }
QPushButton#danger { background: #ff453a; color: white; border: none; padding: 6px 16px; font-weight: 600; border-radius: 8px; }
QPushButton#danger:hover { background: #ff5d53; }
QPushButton#danger:pressed { background: #d9362c; }
QPushButton#link { background: transparent; border: none; color: #9ec0ea; padding: 4px 8px; border-radius: 6px; }
QPushButton#link:hover { background: #26262d; color: white; }
QPushButton#updatePill { background: #152b44; color: #66b2ff; border: 1px solid #285180; border-radius: 10px; padding: 4px 11px; font-size: 12px; font-weight: 600; }
QPushButton#updatePill:hover { background: #1c3a5c; color: #94cbff; border-color: #3a74b8; }
QPushButton#accountPill { background: #1b1b21; color: #e2e2ea; border: 1px solid #2e2e37; border-radius: 8px; padding: 4px 10px; }
QPushButton#accountPill:hover { background: #25252d; color: white; border-color: #42424d; }
QLineEdit, QComboBox { background: #16161a; border: 1px solid #32323a; border-radius: 8px; padding: 5px 10px; selection-background-color: #0a84ff; }
QLineEdit:focus, QComboBox:focus { border-color: #0a84ff; }
QComboBox { padding-right: 22px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 20px; border: none; background: transparent; }
QComboBox::down-arrow { image: none; width: 0px; height: 0px; }
QComboBox QAbstractItemView { background: #222228; border: 1px solid #3c3c46; padding: 4px; selection-background-color: #214467; }
QTableWidget { background: #17171b; border: 1px solid #2c2c33; border-radius: 10px; outline: none; selection-background-color: #1d3f63; selection-color: white; }
QTableWidget::item { border-bottom: 1px solid #222228; padding: 2px 8px; }
QTableWidget::item:hover { background: #202026; }
QTableWidget::item:selected { background: #1d3f63; }
QHeaderView::section { background: #1b1b1f; color: #9696a2; font-size: 12px; font-weight: 500; border: none; border-bottom: 1px solid #2e2e36; padding: 5px 8px; }
QScrollBar:vertical { width: 9px; background: transparent; margin: 2px; }
QScrollBar::handle:vertical { background: #4a4a52; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #6b6b76; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; border: none; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QProgressBar { background: #2c2c32; border: none; border-radius: 3px; max-height: 5px; }
QProgressBar::chunk { background: #0a84ff; border-radius: 3px; }
QMenu { background: #232328; border: 1px solid #3d3d45; border-radius: 9px; padding: 5px; }
QMenu::item { padding: 7px 20px; border-radius: 5px; }
QMenu::item:selected { background: #1f4266; }
QMenu::separator { height: 1px; background: #36363d; margin: 4px 7px; }
QToolTip { color: #f2f2f7; background: #2a2a30; border: 1px solid #44444c; }
QCheckBox { spacing: 8px; }
QDialog QLineEdit { padding: 8px 10px; }
QDialog QPushButton { padding: 7px 14px; }
'''

def label(text='', name=None):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    if name:
        item.setObjectName(name)
    return item

def button(text, fn, primary=False, link=False):
    item = QPushButton(text)
    item.clicked.connect(fn)
    item.setObjectName('primary' if primary else 'link' if link else '')
    return item


class ElidedLabel(QLabel):
    def __init__(self,text='',parent=None):
        super().__init__(text,parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setFixedHeight(22)
    def setText(self,text):
        super().setText(text)
        self.setToolTip(text)
    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setPen(self.palette().windowText().color())
        painter.drawText(self.contentsRect(),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,
                         self.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,self.contentsRect().width()))


class ChevronCombo(QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor('#a1a1aa' if self.isEnabled() else '#64646c'),1.3,
                            Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
        x,y=self.width()-13,self.height()/2
        painter.drawLine(QPointF(x-3,y-1.5),QPointF(x,y+1.5))
        painter.drawLine(QPointF(x,y+1.5),QPointF(x+3,y-1.5))


class AppNameDelegate(QStyledItemDelegate):
    """A quiet favorite mark in the list gutter, with aligned icons and names."""
    def paint(self,painter,option,index):
        opt=QStyleOptionViewItem(option)
        self.initStyleOption(opt,index)
        style=opt.widget.style() if opt.widget else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem,opt,painter,opt.widget)
        opt.rect.adjust(22,0,0,0)
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
        if index.data(Qt.ItemDataRole.UserRole):
            painter.save()
            painter.setPen(QColor('#e8b95a'))
            mark=option.rect.adjusted(6,0,0,0)
            mark.setWidth(16)
            painter.drawText(mark,Qt.AlignmentFlag.AlignCenter,'★')
            painter.restore()


class AppTable(QTableWidget):
    def paintEvent(self,event):
        super().paintEvent(event)
        if self.rowCount() and all(self.isRowHidden(row) for row in range(self.rowCount())):
            painter=QPainter(self.viewport())
            painter.setPen(QColor('#a7a7b0'))
            painter.drawText(self.viewport().rect(),Qt.AlignmentFlag.AlignCenter,
                             'Ничего не найдено\nИзмените запрос или выберите «Все приложения».')

class Worker(QThread):
    result = Signal(object)
    failed = Signal(object)
    cancelled = Signal()
    prompt = Signal(object)
    status = Signal(object)
    phase = Signal(str)
    account = Signal(object)
    def __init__(self, operation):
        super().__init__()
        self.operation, self.cancel, self.answers = operation, Event(), Queue()
    def ask(self, kind):
        self.prompt.emit(kind)
        while not self.cancel.is_set():
            try:
                return self.answers.get(timeout=.15)
            except Empty:
                pass
        return None
    def run(self):
        try:
            result = self.operation(self)
        except Cancelled:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(error)
        else:
            self.result.emit(result)

class AccountDialog(QDialog):
    def __init__(self, parent=None, email: str = ''):
        super().__init__(parent)
        self.setWindowTitle('Вход в Apple Account')
        self.setWindowIcon(brand_icon())
        self.setMinimumWidth(440)
        apply_dark_titlebar(self)
        self.credentials = None
        box = QVBoxLayout(self)
        box.setContentsMargins(28, 28, 28, 28)
        box.setSpacing(16)
        box.addWidget(label('Войдите в Apple Account', 'cardTitle'))
        box.addWidget(label('Используйте аккаунт, в котором вы раньше скачивали приложения.', 'muted'))
        self.email, self.password = QLineEdit(), QLineEdit()
        self.email.setPlaceholderText('Email или номер телефона')
        self.password.setPlaceholderText('Пароль')
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        box.addWidget(self.email)
        box.addWidget(self.password)
        box.addWidget(label('Пароль не сохраняется. Если потребуется, следующим шагом Apple запросит код подтверждения.', 'small'))
        row = QHBoxLayout()
        row.addWidget(button('Отмена', self.reject))
        self.submit_button = button('Продолжить', self.submit, primary=True)
        self.submit_button.setDefault(True)
        self.submit_button.setEnabled(False)
        row.addWidget(self.submit_button)
        box.addLayout(row)
        self.email.textChanged.connect(self.validate)
        self.password.textChanged.connect(self.validate)
        if email:
            self.email.setText(email)
            self.password.setFocus()
    def validate(self):
        text = self.email.text() + self.password.text()
        self.submit_button.setEnabled(bool(self.email.text().strip() and self.password.text()) and not any(c in text for c in '\r\n'))
    def submit(self):
        if self.submit_button.isEnabled():
            self.credentials = (self.email.text().strip(), self.password.text())
            self.password.clear()
            self.accept()
    def reject(self):
        self.password.clear()
        self.credentials = None
        super().reject()

class AppStoreDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.window=parent
        self.worker=None
        self.chosen=None
        self.closing=False
        self.searching=False
        self.search_started=0
        self.apps=[]
        self.setWindowTitle('Поиск в App Store')
        self.setWindowIcon(brand_icon())
        apply_dark_titlebar(self)
        self.resize(940,min(720,QApplication.primaryScreen().availableGeometry().height()-60))
        self.icons=IconLoader(self)
        self.icons.ready.connect(self.apply_icon)
        self.searcher=PublicSearch(self)
        self.searcher.loaded.connect(self.loaded)
        self.searcher.failed.connect(self.search_failed)
        box=QVBoxLayout(self)
        box.setContentsMargins(18,18,18,16)
        box.setSpacing(10)
        box.addWidget(label('Найти приложение в App Store','cardTitle'))
        box.addWidget(label('Ищите новые бесплатные приложения в App Store, удалённые (СберKids, СберБанк, Happ, MAX) или вставляйте ссылку App Store.','small'))
        row=QHBoxLayout()
        row.setSpacing(8)
        self.scope=ChevronCombo()
        self.scope.addItem('Каталог и моя библиотека','archive')
        self.scope.addItem('App Store (онлайн)','public')
        self.scope.currentIndexChanged.connect(self._scope_changed)
        row.addWidget(self.scope)
        self.region=ChevronCombo()
        for caption,code in [('Авто','auto'),('Россия (RU)','ru'),('США (US)','us'),('Казахстан (KZ)','kz'),('Турция (TR)','tr')]:
            self.region.addItem(caption,code)
        self.region.currentIndexChanged.connect(self.search)
        self.region.hide()
        row.addWidget(self.region)
        self.query=QLineEdit()
        self.query.setPlaceholderText('Название (например, Сбер Кидс, Happ, Telegram) или ссылка App Store')
        self.query.setMaxLength(200)
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query,1)
        self.search_button=button('Найти',self.search,primary=True)
        row.addWidget(self.search_button)
        box.addLayout(row)
        self.table=QTableWidget(0,2)
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(46)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setIconSize(QSize(32,32))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.currentCellChanged.connect(self.selection_changed)
        box.addWidget(self.table,1)
        self.search_progress=QProgressBar()
        self.search_progress.setRange(0,0)
        self.search_progress.setTextVisible(False)
        self.search_progress.hide()
        box.addWidget(self.search_progress)
        self.note=label('Введите название или ссылку App Store. Переключите источник на «App Store (онлайн)» для поиска новых бесплатных приложений.','muted')
        box.addWidget(self.note)
        self.action=button('Выберите приложение',self.choose,primary=True)
        self.action.setEnabled(False)
        box.addWidget(self.action)
        links=QHBoxLayout()
        self.store_page=button('Страница App Store',self.open_page,link=True)
        self.store_page.setEnabled(False)
        links.addWidget(self.store_page)
        links.addStretch()
        links.addWidget(button('Закрыть',self.reject,link=True))
        box.addLayout(links)
        self.device_timer=QTimer(self)
        self.device_timer.setInterval(1000)
        self.device_timer.timeout.connect(self.tick)
        self.device_timer.start()
    def _effective_country(self):
        code=self.region.currentData() if hasattr(self,'region') else 'auto'
        if code and code!='auto':
            return code
        return self.window.catalog_country if self.window.account_data else 'ru'
    def _scope_changed(self,*args):
        if hasattr(self,'region'):
            self.region.setVisible(self.scope.currentData()=='public')
        self.search()
    def search(self,*args):
        if not hasattr(self,'query') or not self.query.text().strip() or self.closing:
            return
        self.searcher.cancel()
        query=self.query.text().strip()
        self.apps=[]
        self.icons.clear()
        self.table.setRowCount(0)
        self.action.setEnabled(False)
        self.search_button.setEnabled(False)
        self.search_started=time.monotonic()
        self.searching=True
        self.search_progress.show()
        if self.scope.currentData()=='archive':
            records=list(self.window.purchases)
            for apps in self.window.inventories.values():
                records.extend(apps)
            matches=archive_search(query,records)
            if not matches:
                try:
                    direct_id=app_id(query)
                    matches=[{'id':direct_id,'name':f'Приложение App Store #{direct_id}',
                              '_archive':True,'priceKnown':False,'_origin':'Прямая ссылка App Store'}]
                except ValueError:
                    pass
            self.loaded([{'apps':matches}])
        else:
            country=self._effective_country()
            self.note.setText(f'Запрашиваем App Store ({country.upper()})… · не более 15 с')
            self.searcher.start(query,country)
    def tick(self):
        if self.searching:
            country=self._effective_country()
            self.note.setText(f'App Store ({country.upper()}) · {int(time.monotonic()-self.search_started)} из 15 с · окно можно закрыть')
        else:
            self.selection_changed()
    def search_failed(self,message):
        if self.closing:
            return
        self.searching=False
        self.search_progress.hide()
        self.search_button.setEnabled(True)
        self.note.setText(message)
    def loaded(self,events):
        if self.closing:
            return
        self.searching=False
        self.search_progress.hide()
        self.search_button.setEnabled(True)
        apps=list(app_events(events).get('apps') or [])
        query=self.query.text().strip()
        if self.scope.currentData()=='public':
            seen={str(a.get('id')) for a in apps if a.get('id')}
            extra=[a for a in archive_search(query) if str(a.get('id')) not in seen]
            if not apps and not extra:
                try:
                    direct_id=app_id(query)
                    extra=[{'id':direct_id,'name':f'Приложение App Store #{direct_id}',
                            '_archive':True,'priceKnown':False,'_origin':'Прямая ссылка App Store'}]
                except ValueError:
                    pass
            apps=extra+apps
        self.apps=apps
        self.table.setRowCount(len(self.apps))
        for row,app in enumerate(self.apps):
            item=QTableWidgetItem(str(app.get('name') or 'Приложение')+'\n'+str(app.get('seller') or app.get('publisherLabel') or app.get('_origin') or 'Разработчик не указан'))
            item.setIcon(placeholder(app.get('name','?')))
            self.table.setItem(row,0,item)
            free=self.is_free(app)
            self.table.setItem(row,1,QTableWidgetItem('Доступ не проверен' if app.get('_archive') else 'Бесплатно' if free else str(app.get('price'))+' '+str(app.get('currency') or '') if app.get('priceKnown') else 'Цена не подтверждена'))
        self.note.setText(f'Найдено: {len(self.apps)}. Выберите приложение ниже.' if self.apps else 'В локальных записях не найдено. Переключите на «App Store (онлайн)» или вставьте ссылку App Store.' if self.scope.currentData()=='archive' else 'Ничего не найдено в этой витрине. Попробуйте другой регион (например, США) или вставьте ссылку App Store.')
        if self.scope.currentData()=='archive':
            self.icons.load_local(self.apps)
        else:
            self.icons.load(self.apps,self._effective_country())
    def apply_icon(self,identifier,icon):
        for row,app in enumerate(self.apps):
            if str(app.get('id'))==str(identifier) and self.table.item(row,0):
                self.table.item(row,0).setIcon(icon)
    @staticmethod
    def is_free(app):
        return app.get('priceKnown') is True and type(app.get('price')) in (int,float) and app['price']==0 and bool(app.get('bundleID'))
    def selection_changed(self,*args):
        row=self.table.currentRow()
        app=self.apps[row] if 0<=row<len(self.apps) else None
        free=app and self.is_free(app)
        if app and app.get('_archive'):
            self.action.setText('Войти для загрузки' if not self.window.account_data else 'Проверить и установить' if self.window.devices else 'Проверить доступ')
            self.action.setEnabled(not self.searching)
            self.store_page.setEnabled(True)
            return
        self.action.setText('Получить и установить бесплатно' if free else 'Открыть в App Store' if app else 'Выберите приложение')
        self.action.setEnabled(bool(app and (not free or self.window.devices) and self.worker is None))
        self.store_page.setEnabled(bool(app))
        if free:
            self.note.setText('Добавим бесплатное приложение в текущий Apple Account и установим на выбранный iPhone.' if self.window.devices else 'Подключите iPhone, чтобы получить и установить приложение.')
    def choose(self):
        row=self.table.currentRow()
        if not self.action.isEnabled() or not 0<=row<len(self.apps):
            return
        app=self.apps[row]
        if self.is_free(app) or app.get('_archive'):
            self.chosen=dict(app)
            self.icons.clear()
            self.accept()
        else:
            self.open_page()
    def open_page(self):
        row=self.table.currentRow()
        if 0<=row<len(self.apps):
            identifier=str(self.apps[row].get('id',''))
            if re.fullmatch(r'[1-9][0-9]{0,18}',identifier):
                QDesktopServices.openUrl(QUrl('https://apps.apple.com/app/id'+identifier))
    def reject(self):
        self.closing=True
        self.searching=False
        self.searcher.cancel()
        self.device_timer.stop()
        self.icons.clear()
        super().reject()


def _install_dir_writable(folder: Path) -> bool:
    try:
        probe = folder / f'.write-check-{os.getpid()}'
        probe.write_bytes(b'')
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


class UpdateDialog(QDialog):
    def __init__(self,parent,*,prefetched=None):
        super().__init__(parent)
        self.setWindowTitle('Обновление GGStore')
        self.setWindowIcon(brand_icon())
        apply_dark_titlebar(self)
        self.resize(540,220)
        self.release_url=None
        self.update_info=None
        self.downloading=False
        self.checker=UpdateChecker(self)
        self.downloader=UpdateDownloader(self)
        box=QVBoxLayout(self)
        box.setContentsMargins(20,20,20,16)
        box.setSpacing(12)
        box.addWidget(label('Обновление GGStore','cardTitle'))
        box.addWidget(label('Установлена версия '+VERSION,'small'))
        self.note=label('Проверяем подписанные сведения о релизе на GitHub…','muted')
        box.addWidget(self.note)
        self.busy=QProgressBar()
        self.busy.setRange(0,0)
        self.busy.setTextVisible(False)
        box.addWidget(self.busy)
        buttons=QHBoxLayout()
        self.action=button('Проверить ещё раз',self.proceed,primary=True)
        self.action.setEnabled(False)
        buttons.addWidget(self.action)
        self.open_page_button=button('Страница релиза',self.open_release_page,link=True)
        self.open_page_button.hide()
        buttons.addWidget(self.open_page_button)
        buttons.addStretch()
        buttons.addWidget(button('Закрыть',self.reject,link=True))
        box.addLayout(buttons)
        self.checker.failed.connect(self.failed)
        self.checker.result.connect(self.loaded)
        self.downloader.progress.connect(self.download_progress)
        self.downloader.failed.connect(self.download_failed)
        self.downloader.ready.connect(self.download_ready)
        if prefetched is not None:
            self.loaded(prefetched)
    def open_release_page(self):
        if self.release_url:
            QDesktopServices.openUrl(QUrl(self.release_url))
    def proceed(self):
        if self.update_info and self.update_info.get('newer') and self._can_self_update():
            self.downloading=True
            self.action.setEnabled(False)
            self.busy.setRange(0,100)
            self.busy.setValue(0)
            self.busy.show()
            self.note.setText('Скачиваем обновление с GitHub…')
            self.downloader.download(self.update_info)
        elif self.release_url:
            self.open_release_page()
        else:
            self.action.setEnabled(False)
            self.busy.setRange(0,0)
            self.busy.show()
            self.note.setText('Проверяем подписанные сведения о релизе на GitHub…')
            self.checker.check()
    def _can_self_update(self):
        return (getattr(sys,'frozen',False)
                and bool(self.update_info and self.update_info.get('download_url'))
                and _install_dir_writable(Path(sys.executable).resolve().parent))
    def failed(self,message):
        self.note.setText(message)
        self.busy.hide()
        self.action.setEnabled(True)
    def loaded(self,result):
        self.busy.hide()
        self.action.setEnabled(True)
        if result['newer']:
            self.update_info=result
            self.release_url=result['release_url']
            self.open_page_button.show()
            if self._can_self_update():
                self.note.setText('Доступна версия '+result['version']+'. Подпись сведений о релизе подтверждена. Нажмите «Обновить и перезапустить», чтобы скачать и установить обновление.')
                self.action.setText('Обновить и перезапустить')
            else:
                self.note.setText('Доступна версия '+result['version']+'. Подпись сведений о релизе подтверждена. Откройте страницу релиза для установки.')
                self.action.setText('Открыть релиз')
        else:
            self.note.setText('У вас актуальная версия. Подпись сведений о релизе подтверждена.')
    def download_progress(self,received,total):
        if total>0:
            percent=min(100,received*100//total)
            self.busy.setRange(0,100)
            self.busy.setValue(percent)
            self.note.setText(f'Скачивание обновления: {percent}% · {received/1024**2:.1f} из {total/1024**2:.1f} МБ')
    def download_failed(self,message):
        self.downloading=False
        self.busy.hide()
        self.action.setEnabled(True)
        self.action.setText('Повторить обновление' if self._can_self_update() else 'Открыть релиз')
        self.note.setText(message)
    def download_ready(self,payload_dir):
        self.downloading=False
        self.note.setText('Обновление проверено. Перезапускаем приложение…')
        target_dir=Path(sys.executable).resolve().parent
        try:
            launch_staged_updater(Path(payload_dir),target_dir)
        except Exception:
            self.download_failed('Не удалось запустить установщик обновления.')
            return
        self.accept()
        if self.parent() is not None:
            self.parent().close()
        app=QApplication.instance()
        if app is not None:
            app.quit()
    def reject(self):
        self.checker.cancel()
        self.downloader.cancel()
        super().reject()


class UninstallDialog(QDialog):
    def __init__(self, install_dir: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Удаление GGStore')
        self.setWindowIcon(brand_icon())
        self.setFixedWidth(480)
        apply_dark_titlebar(self)
        self.remove_user_data = False
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 20)
        box.setSpacing(14)
        header = QHBoxLayout()
        header.setSpacing(12)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(40, 40)
        pm = brand_pixmap(40)
        if pm is not None:
            icon_lbl.setPixmap(pm)
        header.addWidget(icon_lbl)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(label('Удалить GGStore?', 'cardTitle'))
        title_col.addWidget(label(f'Папка: {install_dir}', 'small'))
        header.addLayout(title_col, 1)
        box.addLayout(header)
        box.addWidget(label('Программа и ярлыки будут удалены с этого компьютера.', 'muted'))
        self.wipe_data = QCheckBox('Также удалить сохранённый Apple Account, историю iPhone и кэш IPA')
        self.wipe_data.setChecked(False)
        box.addWidget(self.wipe_data)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button('Отмена', self.reject))
        confirm = button('Удалить GGStore', self._confirm)
        confirm.setObjectName('danger')
        row.addWidget(confirm)
        box.addLayout(row)

    def _confirm(self):
        self.remove_user_data = self.wipe_data.isChecked()
        self.accept()


class Window(QMainWindow):
    def __init__(self, *, autostart=True):
        super().__init__()
        self.autostart = autostart
        self.setWindowTitle('GGStore — ваши приложения на iPhone')
        self.setWindowIcon(brand_icon())
        apply_dark_titlebar(self)
        available=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1180,available.width()),min(780,max(400,available.height()-40)))
        self.setMinimumSize(760, 400)
        self.folder = library_folder()
        self.apps, self.devices, self.icon_rows = [], [], {}
        self.purchases, self.inventories = [], {}
        self.inventory_generation = 0
        self.inventory_retry = False
        self.inventory_updated = 0
        self.phase_started = time.monotonic()
        self.status_base = ''
        self.worker = self.device_worker = None
        self.account_data = self.pending_password = None
        self._login_email_hint = ''
        self._last_login_error = ''
        self.failed_app_id = self.install_app_id = None
        self.operation = self.phase_name = self.last_error = self.last_device_error = ''
        self.installing = self.close_requested = self.closing = False
        self.after_finished = None
        self.pending_catalog_choice=None
        self.catalog_country = 'us'
        self.available_update = None
        self.bg_update_checker = UpdateChecker(self)
        self.bg_update_checker.result.connect(self._on_bg_update_found)
        self.icons = IconLoader(self)
        self.icons.ready.connect(self.apply_icon)
        root = QWidget()
        self.setCentralWidget(root)
        box = QVBoxLayout(root)
        box.setContentsMargins(16, 10, 16, 8)
        box.setSpacing(7)
        top = QHBoxLayout()
        top.setSpacing(10)
        logo = QLabel()
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setFixedSize(30, 30)
        pm = brand_pixmap(30)
        if pm is not None:
            logo.setPixmap(pm)
        else:
            logo.setObjectName('logo')
            logo.setText('GG')
        top.addWidget(logo)
        self.brand_label=label('GGStore', 'brand')
        top.addWidget(self.brand_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.count = label('', 'countPill')
        self.count.setWordWrap(False)
        top.addWidget(self.count, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch()
        self.update_pill = button('Обновление', self.check_updates)
        self.update_pill.setObjectName('updatePill')
        self.update_pill.setToolTip('Доступна новая версия GGStore')
        self.update_pill.hide()
        top.addWidget(self.update_pill)
        self.account_button = button('Мой аккаунт', self.account_menu)
        self.account_button.setObjectName('accountPill')
        self.account_button.hide()
        self.account_button.setMaximumWidth(200)
        phone_card = QFrame()
        self.phone_card=phone_card
        phone_card.setObjectName('devicePill')
        phone_card.setFixedWidth(245)
        phone = QHBoxLayout(phone_card)
        phone.setContentsMargins(11, 4, 10, 4)
        phone.setSpacing(7)
        self.phone_dot = QLabel('●')
        self.phone_dot.setFixedWidth(10)
        self.phone_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.phone_dot.setStyleSheet('font-size: 9px; color: #6e6e78;')
        phone.addWidget(self.phone_dot)
        phone_text=QVBoxLayout()
        phone_text.setSpacing(0)
        self.phone_title = ElidedLabel('Подключите iPhone')
        self.phone_title.setFixedHeight(19)
        self.phone_detail = ElidedLabel('Кабелем к этому компьютеру')
        self.phone_detail.setObjectName('small')
        self.phone_detail.setFixedHeight(16)
        phone_text.addWidget(self.phone_title)
        phone_text.addWidget(self.phone_detail)
        self.device_picker = ChevronCombo()
        self.device_picker.setFixedHeight(24)
        self.device_picker.hide()
        self.device_picker.currentIndexChanged.connect(self.device_selected)
        phone_text.addWidget(self.device_picker)
        phone.addLayout(phone_text,1)
        self.phone_help = button('?', self.connection_help, link=True)
        self.phone_help.setFixedSize(24,24)
        self.phone_help.setToolTip('Помощь с подключением iPhone')
        phone.addWidget(self.phone_help)
        top.addWidget(phone_card)
        top.addWidget(self.account_button)
        more=button('···',self.more_menu,link=True)
        more.setFixedSize(30,30)
        more.setToolTip('О программе и помощь')
        self.more_button=more
        top.addWidget(more)
        box.addLayout(top)
        self.catalog_bar = QWidget()
        catalog_layout = QHBoxLayout(self.catalog_bar)
        catalog_layout.setContentsMargins(0,0,0,0)
        row = catalog_layout
        row.setContentsMargins(0, 0, 0, 0)
        self.list_filter = QLineEdit()
        self.list_filter.setPlaceholderText('Поиск в библиотеке')
        self.list_filter.setClearButtonEnabled(True)
        self.list_filter.setFixedHeight(30)
        self.list_filter.setMinimumWidth(180)
        self.list_filter.textChanged.connect(self.filter_apps)
        row.addWidget(self.list_filter, 1)
        filters = QHBoxLayout()
        filters.setSpacing(6)
        self.state_filter = ChevronCombo()
        for caption,key in [('Все приложения','all'),('Избранные','favorites'),('Установленные','installed'),('Выгруженные','offloaded'),('Ожидают загрузки','pending'),('Не установлены','absent')]:
            self.state_filter.addItem(caption,key)
        self.state_filter.currentIndexChanged.connect(self.filter_apps)
        self.state_filter.setFixedHeight(30)
        self.state_filter.setMinimumWidth(150)
        filters.addWidget(self.state_filter)
        self.sort_order = ChevronCombo()
        for caption,key in [('Порядок библиотеки','original'),('По названию: А–Я','name'),('По состоянию','state')]:
            self.sort_order.addItem(caption,key)
        self.sort_order.currentIndexChanged.connect(self.render_apps)
        self.sort_order.setFixedHeight(30)
        self.sort_order.setMinimumWidth(158)
        # Sorting is available in the overflow menu, not a second permanent picker.
        self.sort_order.hide()
        self.refresh_button = button('↻', self.reload_apps, link=True)
        self.refresh_button.setFixedSize(30,30)
        self.refresh_button.setStyleSheet('font-size: 18px;')
        self.refresh_button.setToolTip('Обновить библиотеку и список iPhone')
        filters.addWidget(self.refresh_button)
        self.app_store_button = button('Найти приложение',self.open_app_store)
        self.app_store_button.setFixedHeight(30)
        filters.addWidget(self.app_store_button)
        row.addLayout(filters)
        box.addWidget(self.catalog_bar)
        self.catalog_bar.hide()
        self.update_banner = QFrame()
        self.update_banner.setObjectName('updateBanner')
        upd_row = QHBoxLayout(self.update_banner)
        upd_row.setContentsMargins(14, 7, 10, 7)
        upd_row.setSpacing(10)
        self.update_banner_label = label('Доступна новая версия GGStore.', 'selected')
        upd_row.addWidget(self.update_banner_label, 1)
        self.update_now_btn = button('Обновить', self.check_updates, primary=True)
        self.update_now_btn.setFixedHeight(28)
        upd_row.addWidget(self.update_now_btn)
        upd_dismiss = button('×', self._dismiss_update_banner, link=True)
        upd_dismiss.setFixedSize(26, 26)
        upd_dismiss.setToolTip('Скрыть уведомление')
        upd_row.addWidget(upd_dismiss)
        self.update_banner.hide()
        box.addWidget(self.update_banner)
        self.welcome = QFrame()
        self.welcome.setObjectName('welcomeBanner')
        welcome_outer = QVBoxLayout(self.welcome)
        welcome_outer.setContentsMargins(16, 12, 16, 12)
        welcome_outer.setSpacing(10)
        welcome = QHBoxLayout()
        self.welcome_top_row = welcome
        welcome.setSpacing(14)
        welcome_icon = QLabel()
        welcome_icon.setFixedSize(40, 40)
        wpm = brand_pixmap(40)
        if wpm is not None:
            welcome_icon.setPixmap(wpm)
        welcome.addWidget(welcome_icon)
        welcome_text=QVBoxLayout()
        welcome_text.setSpacing(2)
        self.welcome_title = label('Добро пожаловать в GGStore', 'brand')
        welcome_text.addWidget(self.welcome_title)
        self.welcome_detail = label('1. Войдите в Apple Account   →   2. Подключите iPhone кабелем   →   3. Устанавливайте приложения', 'muted')
        welcome_text.addWidget(self.welcome_detail)
        self.password_note = label('Используйте 1 личный Apple Account на этом ПК без VPN · пароль не сохраняется на диске.', 'small')
        welcome_text.addWidget(self.password_note)
        welcome.addLayout(welcome_text,1)
        self.clear_shield_btn = button('Снять паузу', self._clear_shield_cooldown, link=True)
        self.clear_shield_btn.hide()
        welcome.addWidget(self.clear_shield_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        welcome_outer.addLayout(welcome)
        self.creds_container = QWidget()
        self.creds_container.setObjectName('credsRow')
        creds = QHBoxLayout(self.creds_container)
        self.creds_row_layout = creds
        creds.setContentsMargins(0, 0, 0, 0)
        creds.setSpacing(8)
        self.welcome_email = QLineEdit()
        self.welcome_email.setPlaceholderText('Apple ID (email или телефон)')
        self.welcome_email.setFixedHeight(34)
        creds.addWidget(self.welcome_email, 2)
        self.welcome_password = QLineEdit()
        self.welcome_password.setPlaceholderText('Пароль')
        self.welcome_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.welcome_password.setFixedHeight(34)
        self.welcome_password.returnPressed.connect(self.login)
        creds.addWidget(self.welcome_password, 2)
        self.login_button = button('Войти в Apple Account', self.login, primary=True)
        self.login_button.setFixedHeight(34)
        self.login_button.setMinimumWidth(116)
        self.login_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        creds.addWidget(self.login_button)
        welcome_outer.addWidget(self.creds_container)
        box.addWidget(self.welcome)
        self.store_table = AppTable(0, 2)
        self.store_table.setHorizontalHeaderLabels(['Приложение','Состояние'])
        self.store_table.horizontalHeader().setFixedHeight(27)
        self.store_table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
        self.store_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.store_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.store_table.setColumnWidth(1,195)
        self.store_table.verticalHeader().hide()
        self.store_table.verticalHeader().setMinimumSectionSize(28)
        self.store_table.verticalHeader().setDefaultSectionSize(28)
        self.store_table.setIconSize(QSize(22, 22))
        self.store_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.store_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.store_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.store_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.store_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.store_table.setShowGrid(False)
        self.store_table.setItemDelegateForColumn(0,AppNameDelegate(self.store_table))
        self.store_table.setWordWrap(False)
        self.store_table.currentCellChanged.connect(self.selection_changed)
        self.store_table.hide()
        box.addWidget(self.store_table, 1)
        self.install_card = QFrame()
        self.install_card.setObjectName('actionBar')
        footer = QHBoxLayout(self.install_card)
        footer.setContentsMargins(10, 5, 6, 5)
        footer.setSpacing(8)
        self.selected_icon = QLabel()
        self.selected_icon.setFixedSize(24, 24)
        self.selected_icon.hide()
        footer.addWidget(self.selected_icon)
        self.selected_title = ElidedLabel('Выберите приложение')
        self.selected_title.setObjectName('selected')
        self.selected_detail = label('Оно будет загружено из ваших покупок.', 'small')
        self.selected_detail.setParent(self.install_card)
        self.selected_detail.hide()
        footer.addWidget(self.selected_title, 1)
        self.install_button = button('Установить на iPhone', self.install_selected, primary=True)
        self.install_button.setEnabled(False)
        self.install_button.setFixedHeight(30)
        footer.addWidget(self.install_button)
        self.install_card.hide()
        box.addWidget(self.install_card)
        self.recover_button = QAction('Не нашли приложение?',self)
        self.recover_button.triggered.connect(self.recover_app)
        self.recover_button.setVisible(False)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        box.addWidget(self.progress)
        bottom = QHBoxLayout()
        self.status = label('Начните со входа в Apple Account.', 'muted')
        self.status.setObjectName('small')
        self.status.hide()
        bottom.addWidget(self.status, 1)
        self.cancel_button = button('Отменить', self.cancel_operation, link=True)
        self.cancel_button.hide()
        bottom.addWidget(self.cancel_button)
        box.addLayout(bottom)
        self.usb_timer = QTimer(self)
        self.usb_timer.setInterval(5000)
        self.usb_timer.timeout.connect(self.refresh_devices)
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self.show_elapsed)
        self.cooldown_timer = QTimer(self)
        self.cooldown_timer.setInterval(1000)
        self.cooldown_timer.timeout.connect(self._refresh_cooldown_banner)
        self.render_apps()
        if autostart:
            self.usb_timer.start()
            QTimer.singleShot(100, self.restore_session)
            QTimer.singleShot(200, self.refresh_devices)
            QTimer.singleShot(2500, self.check_updates_silently)

    def _set_welcome_mode(self, show_inputs: bool, button_text: str | None = None, show_button: bool = True):
        self.welcome_email.setVisible(show_inputs)
        self.welcome_password.setVisible(show_inputs)
        self.password_note.setVisible(show_inputs)
        self.creds_container.setVisible(show_inputs)
        if show_inputs:
            self.creds_row_layout.addWidget(self.login_button)
        else:
            self.welcome_top_row.addWidget(self.login_button, 0, Qt.AlignmentFlag.AlignVCenter)
        if button_text is not None:
            self.login_button.setText(button_text)
        self.login_button.setVisible(show_button)

    def check_updates_silently(self):
        if self.closing or self.close_requested:
            return
        self.bg_update_checker.check()

    def _on_bg_update_found(self, result):
        if not isinstance(result, dict) or not result.get('newer'):
            return
        self.available_update = result
        version = str(result.get('version') or '').strip()
        self.update_pill.setText(f'Обновить до {version}')
        self.update_pill.setToolTip(f'Доступна новая версия GGStore {version} (Ed25519 подтверждён)')
        self.update_pill.show()
        self.update_banner_label.setText(f'Доступна новая версия GGStore {version} · Подпись Ed25519 подтверждена')
        self.update_banner.show()

    def _dismiss_update_banner(self):
        self.update_banner.hide()

    def _refresh_cooldown_banner(self):
        if self.account_data:
            self.cooldown_timer.stop()
            self.clear_shield_btn.hide()
            return
        email = self._login_email_hint or self.welcome_email.text().strip()
        left, reason = auth_shield.remaining_cooldown(email)
        if left <= 0:
            self.cooldown_timer.stop()
            self.clear_shield_btn.hide()
            if not self.worker:
                self.signed_out()
            return
        if reason == 'locked':
            pause_line = f'Защита Apple Account: пауза {left} с. Разблокируйте аккаунт на iforgot.apple.com.'
        elif reason == 'rate_limit':
            pause_line = f'Защита Apple Account: пауза {left} с после ограничения Apple.'
        else:
            pause_line = f'Защита Apple Account: пауза {left} с после повторных ошибок входа.'
        self.welcome.show()
        self.welcome_title.setText(f'Защита Apple Account · пауза {left} с')
        self.welcome_detail.setText(f'{self._last_login_error}\n{pause_line}' if self._last_login_error else pause_line)
        self.clear_shield_btn.show()

    def _clear_shield_cooldown(self):
        email = self._login_email_hint or self.welcome_email.text().strip()
        auth_shield.clear_cooldown(email)
        self._last_login_error = ''
        self.cooldown_timer.stop()
        self.clear_shield_btn.hide()
        self.signed_out()

    def store(self, worker, *args):
        scope=getattr(worker,'account_scope',None) if args and args[0] not in ('auth','prepare') else None
        return run_store(list(args), worker.ask, worker.cancel, worker.status.emit,account_scope=scope)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not hasattr(self,'phone_card'):
            return
        narrow=self.width()<1200
        self.brand_label.show()
        self.count.setVisible(self.width()>=900)
        self.phone_card.setFixedWidth(210 if narrow else 245)
        self.account_button.setMaximumWidth(90 if narrow else 200)
        if self.account_data:
            self.account_button.setText('Аккаунт' if narrow else self.account_button.fontMetrics().elidedText(self.account_data['email'],Qt.TextElideMode.ElideMiddle,170))
    def begin(self, operation, task, done):
        if self.worker is not None or self.closing or self.close_requested:
            return
        self.operation, self.phase_name, self.last_error = operation, '', ''
        self.status.show()
        self.installing = False
        self.status.setStyleSheet('')
        self.progress.setRange(0, 0)
        self.progress.show()
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        for control in (self.login_button, self.refresh_button, self.account_button,self.recover_button,self.app_store_button):
            control.setEnabled(False)
        worker = Worker(task)
        worker.account_scope=hashlib.sha256(self.account_data['email'].strip().lower().encode()).hexdigest() if self.account_data and operation not in ('login','restore','logout') else None
        self.worker = worker
        worker.prompt.connect(self.answer_prompt)
        worker.phase.connect(self.set_phase)
        worker.account.connect(self.set_account)
        worker.status.connect(self.backend_status)
        worker.result.connect(done)
        worker.failed.connect(self.operation_failed)
        worker.cancelled.connect(self.operation_cancelled)
        worker.finished.connect(self.finished)
        worker.start()
        self.selection_changed()
    def set_phase(self, phase):
        self.phase_name, self.installing = phase, phase == 'install'
        self.phase_started = time.monotonic()
        self.progress.setRange(0,0)
        self.elapsed_timer.start()
        messages = {'session':'Проверяем вход в Apple Account…',
            'recover':'Проверяем право повторной загрузки для этого Apple Account…',
            'acquire':'Получаем бесплатное приложение для вашего аккаунта…',
            'prepare':'Подготавливаем вход. Первый запуск может занять несколько минут…',
            'login':'Входим в Apple Account…','apps':'Получаем ваши приложения…',
            'checking':'Шаг 1 из 3 · Проверяем аккаунт и сохранённый пакет…',
            'download':'Шаг 2 из 3 · Запрашиваем загрузку у Apple…',
            'validating':'Шаг 2 из 3 · Проверяем загруженный файл…',
            'install':'Шаг 3 из 3 · Подключаемся к iPhone…'}
        text = messages.get(phase, 'Подождите немного…')
        self.status_base = text
        self.status.setText(text)
        self.cancel_button.setVisible(not self.installing)
        if phase in ('session','prepare','login','apps') and self.welcome.isVisible():
            if self.account_data and self.apps:
                self.welcome.hide()
            else:
                self.welcome_title.setText('Подождите немного')
                self.welcome_detail.setText(text)
                self._set_welcome_mode(False, show_button=False)
    def backend_status(self, message):
        if isinstance(message,dict):
            stage = message.get('stage')
            if stage == 'download' and self.phase_name == 'download':
                received,total = message.get('bytes'),message.get('total')
                if type(received) is not int or type(total) is not int or not 0 <= received <= 2**53 or not 0 <= total <= 2**53 or (total and received>total):
                    return
                if total:
                    percent=min(100,received*100//total)
                    self.progress.setRange(0,100)
                    self.progress.setValue(percent)
                    self.status_base = f'Шаг 2 из 3 · Скачивание: {percent}% · {received/1024**2:.1f} из {total/1024**2:.1f} МБ'
                    if received == total:
                        self.status_base = 'Шаг 2 из 3 · Файл скачан: 100% · Подготавливаем пакет…'
                else:
                    self.progress.setRange(0,0)
                    self.status_base = f'Шаг 2 из 3 · Скачивание · Получено {received/1024**2:.1f} МБ'
            elif stage=='upload' and self.phase_name=='install' and 'bytes' in message:
                received,total=message.get('bytes'),message.get('total')
                if type(received) is not int or type(total) is not int or not 0<=received<=total<=2**53 or total==0:
                    return
                self.progress.setRange(0,100)
                self.progress.setValue(received*100//total)
                self.status_base=f'Шаг 3 из 3 · Передача на iPhone: {received*100//total}% · {received/1024**2:.1f} из {total/1024**2:.1f} МБ'
            elif stage in ('upload','verify_install') and self.phase_name == 'install':
                self.progress.setRange(0,0)
                self.status_base = 'Шаг 3 из 3 · Передаём файл на iPhone…' if stage == 'upload' else 'Шаг 3 из 3 · Проверяем результат установки…'
            elif stage == 'install' and self.phase_name == 'install':
                percent=message.get('percent')
                if type(percent) not in (int,float) or not 0 <= percent <= 100:
                    return
                self.progress.setRange(0,100)
                self.progress.setValue(int(percent))
                self.status_base = f'Шаг 3 из 3 · Установка на iPhone: {percent:.0f}%'
            else:
                return
            self.status.setText(self.status_base)
        elif self.phase_name in ('install','apps','download','prepare','login','checking'):
            if self.phase_name == 'download':
                return  # Numeric stream carries download progress; don't overwrite it.
            self.status_base = str(message).replace('IPA','приложение')
            self.status.setText(self.status_base)
    def show_elapsed(self):
        if self.worker and self.status_base:
            elapsed=int(time.monotonic()-self.phase_started)
            self.status.setText(f'{self.status_base} · {elapsed} с')
    def set_account(self, account):
        self.account_data = account
        self.account_button.setText('Аккаунт' if self.width()<1200 else self.account_button.fontMetrics().elidedText(account['email'],Qt.TextElideMode.ElideMiddle,170))
        self.account_button.setToolTip(account['email'])
        self.account_button.show()
    def restore_session(self):
        if self.closing:
            return
        def task(w):
            w.phase.emit('session')
            try:
                account = account_from_events(self.store(w,'auth','info'))
            except StoreError as error:
                if error.code == 'sign_in_required':
                    return None
                raise
            w.account.emit(account)
            return self.load_account(w,account)
        self.begin('restore',task,self.loaded)
    def load_account(self, worker, account):
        worker.account_scope=hashlib.sha256(account['email'].strip().lower().encode()).hexdigest()
        worker.phase.emit('prepare')
        self.store(worker,'prepare')
        if worker.cancel.is_set():
            raise Cancelled('Операция отменена.')
        worker.phase.emit('apps')
        return {'account':account,'events':self.load_catalog(worker)}
    def load_catalog(self, worker):
        events = self.store(worker,'list-purchases','--all','--platform','iphone')
        return complete_catalog(events,lambda *args:self.store(worker,*args),
                                worker.cancel,worker.status.emit)
    def login(self):
        if self.account_data:
            self.reload_apps()
            return
        email_text = self.welcome_email.text().strip()
        left, reason = auth_shield.remaining_cooldown(email_text)
        if left > 0:
            self._login_email_hint = email_text
            self.welcome_password.clear()
            self._set_welcome_mode(True, 'Войти в Apple Account', True)
            self._refresh_cooldown_banner()
            self.cooldown_timer.start()
            return
        self._login_email_hint = email_text
        self._last_login_error = ''
        self.cooldown_timer.stop()
        self.clear_shield_btn.hide()
        password_text = self.welcome_password.text()
        inline_creds = None
        if email_text and password_text and not any(c in (email_text + password_text) for c in '\r\n'):
            inline_creds = (email_text, password_text)
        self.welcome_password.clear()
        def custom_ask(w, kind):
            nonlocal inline_creds
            if inline_creds is not None:
                if kind == 'email':
                    email, self.pending_password = inline_creds
                    inline_creds = None
                    return email
            return w.ask(kind)
        def task(w):
            w.phase.emit('prepare')
            self.store(w,'prepare')
            if w.cancel.is_set():
                raise Cancelled('Вход отменён.')
            w.phase.emit('login')
            account = account_from_events(run_store(['auth','login'], lambda kind: custom_ask(w, kind), w.cancel, w.status.emit))
            w.account.emit(account)
            w.phase.emit('apps')
            return {'account':account,'events':self.load_catalog(w)}
        self.begin('login',task,self.loaded)
    def reload_apps(self):
        if self.worker is not None:
            return
        self.inventories.clear()
        self.inventory_generation += 1
        self.refresh_devices()
        self.clear_apps()
        self.restore_session()
    def clear_apps(self):
        self.icons.clear()
        self.purchases = []
        self.render_apps()
    def loaded(self, result):
        if not result:
            self.signed_out()
            return
        auth_shield.record_success(self._login_email_hint or result['account'].get('email', ''))
        self._last_login_error = ''
        self.cooldown_timer.stop()
        self.clear_shield_btn.hide()
        self.set_account(result['account'])
        self.show_apps(result['events'])
        self.status.setText('Выберите приложение и нажмите «Установить на iPhone».')
        self.status.hide()
        checks = app_events(result['events']).get('recoveryChecks',{})
        if '1563419339' in checks:
            self.status.show()
            reason = checks['1563419339']
            self.status.setText('VK Почта: Apple не подтвердила доступ для этого аккаунта. Подробности — «О программе».' if reason in ('license_required','redownload_unavailable') else 'Список загружен, но проверка VK Почты не завершилась. Нажмите «Обновить», чтобы повторить.')
            self.last_error = 'VK Почта (1563419339): '+reason
        if self.pending_catalog_choice:
            chosen,self.pending_catalog_choice=self.pending_catalog_choice,None
            self.after_finished=lambda:self.install_catalog_choice(chosen)
    def signed_out(self):
        self.account_data = None
        self._last_login_error = ''
        self.failed_app_id = None
        self.catalog_country = 'us'
        self.account_button.hide()
        self.clear_apps()
        self.recover_button.setVisible(False)
        self.list_filter.clear()
        self.state_filter.setCurrentIndex(self.state_filter.findData('all'))
        self.welcome_title.setText('Добро пожаловать в GGStore')
        self.welcome_detail.setText('1. Войдите в Apple Account   →   2. Подключите iPhone кабелем   →   3. Устанавливайте приложения')
        self.welcome_password.clear()
        self._set_welcome_mode(True, 'Войти в Apple Account', True)
        self.status.setText('Начните со входа в Apple Account.')
        self.status.hide()
    def show_apps(self, events, source=None):
        event = app_events(events)
        self.catalog_country = event.get('country') or self.catalog_country
        self.purchases = list(event.get('apps') or [])
        self.render_apps()
    def device_selected(self, *args):
        if self.account_data:
            self.render_apps()
        self.selection_changed()
    def render_apps(self):
        selected = self.store_table.currentRow()
        prior = self.apps[selected] if 0 <= selected < len(self.apps) else {}
        prior_key = (str(prior.get('id')), prior.get('bundleID'))
        installed = self.inventories.get(self.device_picker.currentData(), []) if self.account_data else []
        self.apps = with_favorites(merge_apps(self.purchases, installed))
        order=self.sort_order.currentData()
        if order == 'name':
            self.apps.sort(key=lambda app:str(app.get('name','')).casefold())
        elif order == 'state':
            ranks={'installed':0,'offloaded':1,'pending':2,'previous':3}
            self.apps.sort(key=lambda app:(ranks.get(app.get('deviceState'),4),str(app.get('name','')).casefold()))
        # Stable partition keeps favorites first without disturbing the chosen
        # order inside the remaining library or duplicating actual purchases.
        favorite_order={str(app['id']):rank for rank,app in enumerate(favorite_apps())}
        self.apps.sort(key=lambda app:(0,favorite_order[str(app['id'])]) if app.get('_favorite') else (1,0))
        self.icon_rows = {str(app['id']):row for row,app in enumerate(self.apps) if app.get('id')}
        self.store_table.blockSignals(True)
        self.store_table.setRowCount(len(self.apps))
        for row,app in enumerate(self.apps):
            app['_searchText']=' '.join(str(app.get(key,'')) for key in ('name','bundleID','id','aliases')).casefold()
            name = QTableWidgetItem(str(app.get('name') or 'Приложение'))
            name.setData(Qt.ItemDataRole.UserRole,bool(app.get('_favorite')))
            name.setIcon(placeholder(app.get('name','?')))
            name.setToolTip(str(app.get('name') or 'Приложение')+('\n★ Избранное' if app.get('_favorite') else ''))
            state = app.get('deviceState') or ('installed' if app['onDevice'] else '')
            origin = {'installed':'Установлено','offloaded':'Выгружено',
                      'pending':'Ожидает загрузки','previous':'Ранее на iPhone'}.get(state,'Доступ не проверен' if app.get('_catalogOnly') else 'В библиотеке')
            if not app.get('id'):
                origin += ' · Нет данных'
            version = QTableWidgetItem(origin)
            version.setToolTip('Избранная карточка. Apple проверит доступ после входа; добавление в избранное не создаёт лицензию.' if app.get('_catalogOnly') else 'Наличие на iPhone не подтверждает право загрузки для текущего аккаунта.' if not app['inPurchases'] else 'Приложение найдено в истории покупок аккаунта.')
            status_color = {'installed': '#58d67d', 'offloaded': '#6cb4ff', 'pending': '#ffd166', 'previous': '#b5b5c0'}.get(state, '#7c7d87' if app.get('_catalogOnly') else '#9ea0aa')
            version.setForeground(QColor(status_color))
            version.setTextAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
            self.store_table.setItem(row,0,name)
            self.store_table.setItem(row,1,version)
        self.store_table.setCurrentCell(-1,-1)
        self.store_table.clearSelection()
        for row, app in enumerate(self.apps):
            if (str(app.get('id')), app.get('bundleID')) == prior_key:
                self.store_table.setCurrentCell(row,0)
                break
        self.store_table.blockSignals(False)
        self.catalog_bar.show()
        self.recover_button.setVisible(True)
        self.install_card.show()
        self.welcome.setVisible(not self.account_data)
        self.store_table.setVisible(bool(self.apps))
        if not self.apps:
            self.welcome_title.setText('Пока нет приложений')
            self.welcome_detail.setText('Apple не вернула покупки. Подключите iPhone, чтобы добавить установленные приложения, или проверьте аккаунт.')
            self._set_welcome_mode(False, show_button=False)
        self.filter_apps()
        records=[app for app in self.apps if app.get('id')]
        if self.account_data or self.autostart:
            self.icons.load(records,self.catalog_country)
        else:
            self.icons.load_local(records)
    def apply_icon(self, identifier, icon):
        row = self.icon_rows.get(str(identifier))
        if row is not None and row < self.store_table.rowCount():
            self.store_table.item(row,0).setIcon(icon)
            if row == self.store_table.currentRow():
                self.selected_icon.setPixmap(icon.pixmap(24,24))
    def filter_apps(self):
        query = self.list_filter.text().strip().casefold()
        count = 0
        for row,app in enumerate(self.apps):
            match = not query or query in app.get('_searchText','')
            state=self.state_filter.currentData()
            actual=app.get('deviceState') or ('installed' if app.get('onDevice') else 'absent')
            match = match and (state=='all' or (state=='favorites' and app.get('_favorite')) or state==actual or (state=='absent' and actual in ('absent','previous')))
            if self.store_table.isRowHidden(row)==bool(match):
                self.store_table.setRowHidden(row,not match)
            count += int(match)
        selected = self.store_table.currentRow()
        if selected >= 0 and self.store_table.isRowHidden(selected):
            self.store_table.setCurrentCell(-1,-1)
            self.store_table.clearSelection()
        self.count.setText(f'Всего: {len(self.apps)}' if count==len(self.apps) else f'Найдено: {count} из {len(self.apps)}')
        self.count.setToolTip(f'Покупки Apple Account: {len(self.purchases)}\nВ общем списке: {len(self.apps)}\nИзбранных: {sum(bool(app.get("_favorite")) for app in self.apps)}\nИзбранное не добавляется к истории покупок.')
        self.store_table.viewport().update()
        self.selection_changed()
    def selection_changed(self, *args):
        if not hasattr(self,'install_button'):
            return
        row = self.store_table.currentRow()
        app = self.apps[row] if 0 <= row < len(self.apps) and not self.store_table.isRowHidden(row) else None
        if app:
            self.selected_title.setText(str(app.get('name') or 'Выбранное приложение'))
            self.selected_detail.setText('Загрузим и установим сами. Уже установленная версия может обновиться.' if app['inPurchases'] else 'Проверим доступ для текущего аккаунта, затем загрузим и установим.' if app.get('id') else 'iPhone не сообщил номер App Store. Повторная загрузка по этой записи недоступна.')
            self.selected_title.setToolTip(str(app.get('name') or '')+'\n'+self.selected_detail.text())
            self.install_button.setToolTip(self.selected_detail.text())
            item = self.store_table.item(row,0)
            if item:
                self.selected_icon.setPixmap(item.icon().pixmap(24,24))
            self.selected_icon.show()
        else:
            self.selected_title.setText('Выберите приложение')
            self.selected_detail.setText('Нажмите на нужное приложение в списке.')
            self.selected_icon.hide()
            self.selected_title.setToolTip('Выберите приложение из списка')
            self.install_button.setToolTip('Выберите приложение из списка')
        if self.devices:
            device = self.devices[max(0,self.device_picker.currentIndex())]
            self.phone_title.setText(device['name'])
            self.phone_detail.setText('Подключён · iOS '+device['version'] if device['version']!='—' else 'Подтвердите доверие на iPhone')
        self.install_button.setEnabled(bool(app and app.get('id') and self.worker is None))
        retry = app and app.get('id') == self.failed_app_id
        action = 'Обновить приложение' if app and app.get('deviceState') == 'installed' else 'Загрузить снова' if app and app.get('deviceState') in ('offloaded','pending','previous') else 'Установить на iPhone'
        self.install_button.setText('Войти для установки' if app and not self.account_data else 'Подключите iPhone' if app and not self.devices else 'Попробовать снова' if retry else action)
        if app and not self.account_data:
            self.install_button.setToolTip('Сначала войдите в свой Apple Account. Apple проверит доступ к приложению.')
        elif app and not self.devices:
            self.install_button.setToolTip('Подключите iPhone кабелем. Нажмите для помощи с подключением.')
    def install_selected(self):
        row = self.store_table.currentRow()
        if self.worker or not 0 <= row < len(self.apps) or self.store_table.isRowHidden(row):
            return
        app = dict(self.apps[row])
        if not app.get('id'):
            return
        if not self.account_data:
            self.pending_catalog_choice=dict(app,_archive=True,priceKnown=False)
            self.login()
            return
        if not self.devices:
            self.connection_help()
            return
        if app.get('_catalogOnly'):
            self.install_catalog_choice(app)
            return
        device = dict(self.devices[max(0,self.device_picker.currentIndex())])
        email = self.account_data['email']
        fresh = app['id'] == self.failed_app_id or app.get('deviceState') == 'installed'
        self.install_app_id = app['id']
        def task(w):
            return install_owned_app(app,device,email,self.folder,lambda *args:self.store(w,*args),
                w.cancel,w.status.emit,w.phase.emit,fresh=fresh)
        self.begin('install',task,self.installed)
    def installed(self, result):
        self.phase_name = 'complete'
        self.elapsed_timer.stop()
        self.progress.setRange(0,100)
        self.progress.setValue(100)
        self.status.setText(f'Готово! {result["app"]} установлено на {result["device"]}. Откройте приложение на телефоне.')
        self.status.setStyleSheet('color: #61d88b;')
        self.failed_app_id = None
        self.inventories.clear()
        self.inventory_generation += 1
        self.after_finished = self.refresh_devices
    def open_app_store(self):
        if self.worker:
            return
        dialog=AppStoreDialog(self)
        dialog.exec()
        chosen=dialog.chosen
        dialog.deleteLater()
        if not chosen:
            return
        if not self.account_data:
            self.pending_catalog_choice=chosen
            self.login()
            return
        self.install_catalog_choice(chosen)
    def install_catalog_choice(self,chosen):
        if self.worker or not self.account_data:
            return
        device=dict(self.devices[max(0,self.device_picker.currentIndex())]) if self.devices else None
        email=self.account_data['email']
        self.install_app_id=chosen['id']
        if chosen.get('_archive'):
            def resolve(w):
                w.phase.emit('recover')
                current=account_from_events(self.store(w,'auth','info'))
                if current['email'].casefold()!=email.casefold():
                    raise StoreError('Аккаунт изменился. Обновите список.','account_changed')
                return self.store(w,'resolve-owned','--app-id',str(chosen['id']))
            def resolved(events):
                self.state_filter.setCurrentIndex(self.state_filter.findData('all'))
                self.recovered(events)
                app=next((app for app in app_events(events).get('apps',[]) if str(app.get('id'))==str(chosen['id'])),None)
                if device and app:
                    def install():
                        self.begin('install',lambda w:install_owned_app(app,device,email,self.folder,
                            lambda *args:self.store(w,*args),w.cancel,w.status.emit,w.phase.emit),self.installed)
                    self.after_finished=install
                else:
                    self.status.setText('Apple подтвердила доступ. Подключите iPhone и выберите приложение в библиотеке.')
            self.begin('recover',resolve,resolved)
            return
        if device is None:
            self.status.show()
            self.status.setText('Подключите iPhone, чтобы получить и установить приложение.')
            return
        def task(w):
            w.phase.emit('acquire')
            current=account_from_events(self.store(w,'auth','info'))
            if current['email'].casefold()!=email.casefold():
                raise StoreError('Аккаунт изменился. Обновите список.','account_changed')
            events=self.store(w,'acquire-free','--app-id',str(chosen['id']),
                              '--expected-bundle',chosen['bundleID'],'--confirm-free')
            acquired=next((app for app in app_events(events).get('apps',[]) if str(app.get('id'))==str(chosen['id'])),None)
            if not acquired:
                raise RuntimeError('Apple не подтвердила получение приложения.')
            return install_owned_app(acquired,device,email,self.folder,lambda *args:self.store(w,*args),
                                     w.cancel,w.status.emit,w.phase.emit)
        self.begin('install',task,self.installed)
    def recover_app(self):
        if self.worker or not self.account_data:
            return
        value,ok=QInputDialog.getText(self,'Найти ранее скачанное приложение',
            'Введите название (например, VK Почта или Сбер), ссылку App Store или номер приложения.\nПроверим доступ для вашего аккаунта.')
        if not ok or not value.strip():
            return
        try:
            identifier=known_app_id(value)
        except ValueError:
            self.status.setText('Нужна ссылка apps.apple.com или числовой номер приложения.')
            return
        email=self.account_data['email']
        def task(w):
            w.phase.emit('recover')
            current=account_from_events(self.store(w,'auth','info'))
            if current['email'].casefold()!=email.casefold():
                raise StoreError('Аккаунт изменился. Обновите список.','account_changed')
            return self.store(w,'resolve-owned','--app-id',identifier)
        self.begin('recover',task,self.recovered)
        self.status.setText('Проверяем возможность повторной загрузки…')
    def recovered(self,events):
        incoming=app_events(events).get('apps') or []
        merged={str(app['id']):app for app in self.purchases}
        for app in incoming:
            merged[str(app['id'])]=app
        self.list_filter.clear()
        self.show_apps([{'apps':list(merged.values())}])
        if incoming:
            row=self.icon_rows.get(str(incoming[0]['id']))
            if row is not None:
                self.store_table.selectRow(row)
                self.store_table.scrollToItem(self.store_table.item(row,0))
        self.status.setText('Apple разрешила повторную загрузку. Можно установить приложение.')
    def refresh_devices(self):
        if self.closing or self.close_requested or self.device_worker is not None or self.installing:
            return
        generation = self.inventory_generation
        inventories = dict(self.inventories) if time.monotonic()-self.inventory_updated < 60 else {}
        worker = Worker(lambda w:asyncio.run(probe_devices(w.cancel, inventories)))
        self.device_worker = worker
        worker.result.connect(lambda devices:self.accept_devices(devices,generation))
        worker.failed.connect(self.device_error)
        worker.finished.connect(self.device_finished)
        worker.start()
    def device_finished(self):
        if self.device_worker:
            self.device_worker.deleteLater()
        self.device_worker = None
        if not self.closing and not self.close_requested and self.inventory_retry:
            self.inventory_retry = False
            QTimer.singleShot(0,self.refresh_devices)
        if self.close_requested and self.worker is None:
            self.close()
    def accept_devices(self, devices, generation):
        if generation != self.inventory_generation:
            self.inventory_retry = True
            return
        if any(device.get('inventoryFresh') for device in devices):
            self.inventory_updated = time.monotonic()
        self.show_devices(devices)
    def show_devices(self, devices):
        prior = self.device_picker.currentData()
        before = (prior, self.inventories)
        self.inventories = {device['udid']:device['apps'] for device in devices if 'apps' in device}
        self.devices = devices
        self.last_device_error = ''
        self.device_picker.blockSignals(True)
        self.device_picker.clear()
        for device in devices:
            self.device_picker.addItem(device['name'],device['udid'])
        selected = self.device_picker.findData(prior)
        if selected >= 0:
            self.device_picker.setCurrentIndex(selected)
        self.device_picker.blockSignals(False)
        self.device_picker.setVisible(len(devices)>1)
        self.phone_title.setVisible(len(devices)<=1)
        self.phone_help.setVisible(not devices)
        self.phone_dot.setStyleSheet('font-size: 9px; color: #30d158;' if devices else 'font-size: 9px; color: #6e6e78;')
        if not devices:
            self.phone_title.setText('Подключите iPhone')
            self.phone_detail.setText('Кабелем к этому компьютеру')
        if self.account_data and before != (self.device_picker.currentData(), self.inventories):
            self.render_apps()
        self.selection_changed()
        current = devices[max(0,self.device_picker.currentIndex())] if devices else {}
        if current.get('inventoryError'):
            self.phone_detail.setText('Список приложений не прочитан · нажмите «Обновить»')
        elif current.get('historyError'):
            self.phone_detail.setText('Список прочитан · Локальная история не сохранена')
    def device_error(self, error):
        self.show_devices([])
        self.last_device_error = str(error)
        self.phone_detail.setText('Нужна помощь с подключением')
    def connection_help(self):
        dialog = QMessageBox(QMessageBox.Icon.Information,'Подключение iPhone',
            '1. Подключите iPhone кабелем и разблокируйте экран.\n2. Если появится «Доверять этому компьютеру», подтвердите.\n3. Телефон появится автоматически.\n\nДля Windows нужны драйвер и фоновый USB-компонент Apple. Окно Apple Devices держать открытым не обязательно.',QMessageBox.StandardButton.Ok,self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        if self.last_device_error:
            dialog.setDetailedText(self.last_device_error)
        install = dialog.addButton('Компоненты Apple',QMessageBox.ButtonRole.ActionRole)
        dialog.exec()
        if dialog.clickedButton()==install:
            QDesktopServices.openUrl(QUrl('https://apps.microsoft.com/detail/9np83lwlpz9k'))
    def answer_prompt(self, kind):
        worker = self.worker
        if not worker or worker.cancel.is_set():
            return
        if isinstance(kind,dict):
            dialog = VerificationDialog(kind,self)
            dialog.exec()
            worker.answers.put(dialog.payload or '{"action":"cancel"}')
            dialog.payload = None
            dialog.deleteLater()
        elif kind=='email':
            dialog = AccountDialog(self, email=self.welcome_email.text().strip())
            dialog.exec()
            if dialog.credentials:
                email,self.pending_password = dialog.credentials
                self._login_email_hint = email
                dialog.credentials = None
                worker.answers.put(email)
            else:
                worker.answers.put(None)
            dialog.deleteLater()
        elif kind=='password':
            password,self.pending_password = self.pending_password,None
            worker.answers.put(password)
        else:
            worker.answers.put(None)
    def operation_failed(self,error):
        self.elapsed_timer.stop()
        self.pending_catalog_choice=None
        self.last_error = str(error)
        code = getattr(error,'code','')
        if code=='cancelled':
            self.operation_cancelled()
            return
        self.status.setStyleSheet('color: #ff8a80;')
        if code=='operation_busy':
            self.status.show()
            self.status.setText(str(error))
            if not self.account_data:
                self.welcome.show()
                self.welcome_title.setText('Другая копия GGStore занята')
                self.welcome_detail.setText(str(error))
                self._set_welcome_mode(False, 'Повторить', True)
        elif code in ('sign_in_required','account_changed'):
            self.signed_out()
            self.status.show()
            self.status.setText('Нужен вход в Apple Account. Войдите, чтобы продолжить.')
        elif self.operation in ('restore','login'):
            self.welcome.show()
            if self.account_data:
                self.welcome_title.setText('Не удалось получить приложения')
                err_text = ' '.join(str(error).split()).strip()
                detail = (err_text[:180] + ' Сохранённый вход не потерян.') if err_text else 'Проверьте интернет и повторите попытку. Уже сохранённый вход не потерян.'
                self.welcome_detail.setText(detail)
                self._set_welcome_mode(False, 'Повторить', True)
            elif self.operation == 'login':
                self._last_login_error = str(error)
                dur, _ = auth_shield.record_failure(self._login_email_hint or self.welcome_email.text().strip(), code)
                self._set_welcome_mode(True, 'Попробовать ещё раз', True)
                if dur > 0:
                    self._refresh_cooldown_banner()
                    self.cooldown_timer.start()
                else:
                    self.cooldown_timer.stop()
                    self.clear_shield_btn.hide()
                    self.welcome_title.setText('Не удалось войти')
                    self.welcome_detail.setText(self._last_login_error)
            else:
                self.welcome_title.setText('Не удалось войти')
                self.welcome_detail.setText(str(error))
                self._set_welcome_mode(True, 'Попробовать ещё раз', True)
            self.status.setText('')
            self.status.setStyleSheet('')
            self.status.hide()
        elif self.operation=='install':
            self.failed_app_id = self.install_app_id
            self.status.setText(str(error) if code in ('acquire_in_store','free_only') else 'Apple не предоставила доступ к этому приложению для вашего аккаунта.' if code=='license_required' else 'Не удалось установить приложение. Попробуйте ещё раз. Подробности доступны в «О программе».')
        elif self.operation=='recover':
            self.status.setText(str(error))
        else:
            self.status.setText('Не удалось завершить действие. Повторите попытку.')
    def operation_cancelled(self):
        self.elapsed_timer.stop()
        self.pending_catalog_choice=None
        self.pending_password = None
        if not self.purchases:
            if self.account_data:
                self.welcome.show()
                self.welcome_title.setText('Загрузка списка отменена')
                self.welcome_detail.setText('Вход сохранён. Нажмите «Повторить», чтобы получить приложения.')
                self._set_welcome_mode(False, 'Повторить', True)
                self.status.setText('')
                self.status.setStyleSheet('')
                self.status.hide()
                return
            else:
                self.signed_out()
        self.status.setText('Операция отменена.')
    def cancel_operation(self):
        if self.worker and not self.installing:
            self.worker.cancel.set()
            self.pending_password = None
            self.cancel_button.setEnabled(False)
            self.status.setText('Отменяем действие…')
    def finished(self):
        self.pending_password = None
        self.elapsed_timer.stop()
        self.progress.setVisible(self.phase_name == 'complete')
        self.cancel_button.hide()
        self.installing = False
        for control in (self.login_button,self.refresh_button,self.account_button,self.recover_button,self.app_store_button):
            control.setEnabled(True)
        if self.worker:
            self.worker.deleteLater()
        self.worker = None
        self.selection_changed()
        callback,self.after_finished=self.after_finished,None
        if self.close_requested:
            self.close()
        elif callback:
            callback()
    def account_menu(self):
        if self.worker:
            return
        menu = QMenu(self)
        if self.account_data:
            menu.addAction(self.account_data['email']).setEnabled(False)
        menu.addSeparator()
        menu.addAction('Сменить аккаунт',self.switch_account)
        menu.addAction('Выйти из аккаунта',self.logout)
        menu.exec(self.account_button.mapToGlobal(self.account_button.rect().bottomLeft()))
    def more_menu(self):
        menu=QMenu(self)
        sorting=menu.addMenu('Сортировка')
        for index in range(self.sort_order.count()):
            action=sorting.addAction(self.sort_order.itemText(index))
            action.setCheckable(True)
            action.setChecked(index==self.sort_order.currentIndex())
            action.triggered.connect(lambda checked=False,index=index:self.sort_order.setCurrentIndex(index))
        menu.addSeparator()
        updates=menu.addAction('Обновить GGStore…',self.check_updates)
        updates.setEnabled(self.worker is None and not self.installing)
        if self.account_data:
            menu.addAction(self.recover_button)
            menu.addSeparator()
        menu.addAction('О программе',self.about)
        menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))
    def check_updates(self):
        if self.worker or self.installing:
            return
        dialog=UpdateDialog(self,prefetched=self.available_update)
        if self.available_update is None:
            dialog.checker.check()
        dialog.exec()
        dialog.deleteLater()
    def _confirm_sign_out(self, heading: str) -> bool:
        if heading == 'Сменить аккаунт?':
            body = (
                'Частая смена разных Apple Account на одном ПК повышает риск проверки безопасности со стороны Apple.\n\n'
                'Текущая сессия будет очищена (машинный идентификатор этого ПК сохранится), а при следующем входе Apple может снова запросить код 2FA.\n\n'
                'Если список просто не обновился из-за сети, нажмите «Повторить» вместо выхода.'
            )
        else:
            body = (
                'Выход очистит сохранённую сессию на этом компьютере (машинный идентификатор ПК сохранится). При следующем входе Apple может снова запросить код 2FA.\n\n'
                'Если список не обновился из-за сети, лучше нажать «Повторить» вместо выхода.'
            )
        box = QMessageBox(
            QMessageBox.Icon.Question,
            heading,
            body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes
    def logout(self):
        if not self._confirm_sign_out('Выйти из аккаунта?'):
            return
        self.begin('logout',lambda w:self.store(w,'auth','revoke'),lambda _:self.signed_out())
    def switch_account(self):
        if not self._confirm_sign_out('Сменить аккаунт?'):
            return
        def done(_):
            self.signed_out()
            self.after_finished=self.login
        self.begin('logout',lambda w:self.store(w,'auth','revoke'),done)
    def about(self):
        dialog = QMessageBox(QMessageBox.Icon.Information,'О программе',
            f'GGStore · версия {VERSION}\n\nПокупки Apple Account, поиск App Store и установка приложений на iPhone в одном окне.\nПароль не сохраняется. Сессия защищена Windows DPAPI.\nЭто стороннее приложение, не продукт Apple.\n\nДля USB-подключения нужны компоненты Apple Devices / iTunes.\nОбновление приложения: «··· → Обновить GGStore».',QMessageBox.StandardButton.Ok,self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        if self.last_error:
            dialog.setDetailedText('Последняя ошибка:\n'+self.last_error[:2500])
        dialog.exec()
    def closeEvent(self,event):
        if self.installing:
            dialog = QMessageBox(QMessageBox.Icon.Information,'Идёт установка','Дождитесь завершения установки на iPhone, затем закройте приложение.',QMessageBox.StandardButton.Ok,self)
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.exec()
            event.ignore()
            return
        self.close_requested = True
        self.elapsed_timer.stop()
        self.cooldown_timer.stop()
        self.usb_timer.stop()
        self.bg_update_checker.cancel()
        self.icons.clear()
        if self.worker:
            self.worker.cancel.set()
        if self.device_worker:
            self.device_worker.cancel.set()
        if self.worker or self.device_worker:
            self.status.setText('Закрываем приложение…')
            event.ignore()
        else:
            self.closing = True
            self.pending_password = None
            event.accept()

def dispose_application(app):
    # Release Python-backed widgets while Qt and their signal handlers are alive.
    # Leaving cyclic window/button callbacks until interpreter finalization can
    # crash the Windows Qt runtime after an otherwise successful shutdown.
    import shiboken6
    from PySide6.QtCore import QCoreApplication,QEvent
    for widget in app.topLevelWidgets():
        if shiboken6.isValid(widget):
            shiboken6.delete(widget)
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    shiboken6.delete(app)


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setFont(QFont('Segoe UI',10))
    app.setWindowIcon(brand_icon())
    app.setStyleSheet(STYLE)
    window = Window()
    window.showMaximized()
    if '--smoke-test' in sys.argv:
        QTimer.singleShot(800,window.close)
    result=app.exec()
    dispose_application(app)
    sys.exit(result)
