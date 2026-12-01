import os
import sys

# Windowed Windows executables have no stdio. Third-party progress utilities
# still expect a writable stream; discard it instead of writing sensitive logs.
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

def self_check(output):
    import json
    from pathlib import Path
    from ggapp.terminal import spawn_terminal
    from ggapp.core import IPATOOL, verify_ipatool, clean_terminal
    from ggapp import usb
    from PySide6.QtWidgets import QApplication
    from ggapp.gui import Window, STYLE, AppStoreDialog
    from ggapp.core import verification_challenge
    from ggapp.verification import VerificationDialog
    verify_ipatool()
    proc = spawn_terminal([str(IPATOOL), '--version'])
    terminal = ''
    try:
        while True:
            try:
                terminal += proc.read(8192)
            except EOFError:
                break
    finally:
        proc.close(force=True)
    if 'GG IPA Engine version 0.6.0-dev' not in terminal:
        raise RuntimeError('ipatool version check failed')
    app = QApplication([])
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    window = Window(autostart=False)
    window.show()
    app.processEvents()
    window.icons.load = lambda *args: None  # Credential-free/offline self-check.
    window.show_apps([{'apps': [{'id': 1, 'name': 'Synthetic catalog fixture'}]}])
    window.clear_apps()
    if window.purchases or any(not app.get('_catalogOnly') for app in window.apps) or window.store_table.rowCount() != 4:
        raise RuntimeError('Catalog results retained during a purchases request')
    from ggapp.catalog import favorite_apps
    from PySide6.QtCore import Qt
    if ([str(record['id']) for record in window.apps] != [str(record['id']) for record in favorite_apps()]
            or not all(window.store_table.item(row,0).data(Qt.ItemDataRole.UserRole) for row in range(4))):
        raise RuntimeError('Default favorites are missing from the library rows')
    # Regression: closing search never waits on a terminal or a stalled reply.
    from PySide6.QtCore import QObject,Signal,QByteArray
    class StalledReply(QObject):
        readyRead=Signal()
        finished=Signal()
        aborted=False
        def setReadBufferSize(self,*args): pass
        def readAll(self): return QByteArray()
        def abort(self):
            self.aborted=True
            self.finished.emit()
    search=AppStoreDialog(window)
    search.scope.setCurrentIndex(search.scope.findData('public'))
    stalled=StalledReply()
    search.searcher.manager.get=lambda _:stalled
    search.query.setText('synthetic fixture')
    search.show()
    search.search()
    search.reject()
    if search.isVisible() or search.worker is not None or not stalled.aborted:
        raise RuntimeError('Search did not close on a stalled reply')
    search.deleteLater()
    # Release checking must close just as promptly as App Store search.
    from ggapp.gui import UpdateDialog
    update=UpdateDialog(window)
    update_reply=StalledReply()
    update.checker.manager.get=lambda _:update_reply
    update.checker.check()
    update.reject()
    if not update_reply.aborted or update.checker.deadline.isActive():
        raise RuntimeError('Update checking did not cancel its network request')
    update.deleteLater()
    dialog = VerificationDialog(verification_challenge({'state': 'method',
        'error': 'delivery_not_confirmed', 'retry_after': 30}), window)
    dialog.show()
    app.processEvents()
    if dialog.payload is not None:
        raise RuntimeError('Verification dialog dispatched without a user action')
    dialog.code.setText('654321')  # Synthetic fixture, never submitted.
    if not dialog.verify_button.isEnabled():
        raise RuntimeError('Received code entry is blocked by delivery acknowledgement')
    dialog.reject()
    artwork_check = 'not requested'
    if '--check-artwork' in sys.argv:
        from PySide6.QtCore import QEventLoop, QTimer
        from ggapp.icons import IconLoader
        loop = QEventLoop()
        artwork = IconLoader(window)
        decoded = []
        def received(identifier, icon):
            decoded.append(not icon.isNull())
            loop.quit()
        artwork.ready.connect(received)
        artwork.load([{'id': 1130498044, 'name': 'Apple Support'}], 'us')
        QTimer.singleShot(25000, loop.quit)
        loop.exec()
        artwork.clear()
        if not any(decoded):
            raise RuntimeError('Public Apple artwork check failed')
        artwork_check = 'ok'
    window.close()
    Path(output).write_text(json.dumps({
        'gui': 'ok', 'store_source': 'ok', 'verification_dialog': 'ok', 'received_code_entry': 'ok',
        'search_close_stalled_request':'ok',
        'inline_favorite_rows':'ok',
        'update_check_cancellation':'ok',
        'usb_import': 'ok', 'ipatool_integrity': 'ok',
        'public_artwork': artwork_check,
        'pseudoterminal': clean_terminal(terminal).strip(),
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    from ggapp.gui import dispose_application
    dispose_application(app)

if __name__ == '__main__':
    if '--self-check' in sys.argv:
        self_check(sys.argv[sys.argv.index('--self-check') + 1])
    else:
        from ggapp.gui import main
        main()
