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

def _apply_update_cli():
    from pathlib import Path
    from ggapp.updates import apply_staged_update
    pid = int(sys.argv[sys.argv.index('--pid') + 1])
    target = Path(sys.argv[sys.argv.index('--target') + 1])
    source = Path(sys.argv[sys.argv.index('--source') + 1])
    try:
        apply_staged_update(pid, target, source, launch=True)
    except Exception as error:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(error), 'Обновление GGStore', 0x10)
        raise SystemExit(1)


def _uninstall_cli():
    import shutil
    import subprocess
    import winreg
    from pathlib import Path
    silent = '--silent' in sys.argv
    remove_user_data = '--wipe-data' in sys.argv
    app_dir = Path(sys.executable).resolve().parent
    if not silent:
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
        from ggapp.gui import STYLE, UninstallDialog, brand_icon, dispose_application
        qt_app = QApplication(sys.argv)
        qt_app.setStyle('Fusion')
        qt_app.setFont(QFont('Segoe UI', 10))
        qt_app.setWindowIcon(brand_icon())
        qt_app.setStyleSheet(STYLE)
        dialog = UninstallDialog(app_dir)
        accepted = dialog.exec()
        remove_user_data = dialog.remove_user_data
        dispose_application(qt_app)
        if not accepted:
            return
    desktop = Path.home() / 'Desktop'
    start_menu = Path(os.environ.get('APPDATA', str(Path.home()))) / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs'
    for name in ('GGStore.lnk', 'GG IPA.lnk'):
        (desktop / name).unlink(missing_ok=True)
        (start_menu / name).unlink(missing_ok=True)
    for key_name in ('GGStore', 'GG IPA'):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf'Software\Microsoft\Windows\CurrentVersion\Uninstall\{key_name}')
        except OSError:
            pass
    if remove_user_data:
        local = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))
        for folder_name in ('GG IPA', 'GGStore'):
            candidate = local / folder_name
            if candidate.is_dir() and candidate.resolve() != app_dir:
                shutil.rmtree(candidate, ignore_errors=True)
    if getattr(sys, 'frozen', False) and (app_dir / 'GGStore.exe').is_file() and (app_dir / 'BUILD-PROVENANCE.json').is_file():
        comspec = os.environ.get('COMSPEC', 'cmd.exe')
        subprocess.Popen(
            [comspec, '/C', 'ping 127.0.0.1 -n 3 >NUL & rmdir /S /Q "' + str(app_dir) + '"'],
            close_fds=True,
            creationflags=0x08000000,
        )


if __name__ == '__main__':
    if '--apply-update' in sys.argv:
        _apply_update_cli()
    elif '--uninstall' in sys.argv:
        _uninstall_cli()
    elif '--self-check' in sys.argv:
        self_check(sys.argv[sys.argv.index('--self-check') + 1])
    else:
        if '--cleanup-update' in sys.argv:
            import threading
            from pathlib import Path
            from ggapp.updates import cleanup_update_artifacts
            idx = sys.argv.index('--cleanup-update')
            if idx + 3 < len(sys.argv):
                threading.Thread(
                    target=cleanup_update_artifacts,
                    args=(Path(sys.argv[idx + 1]), Path(sys.argv[idx + 2]), int(sys.argv[idx + 3])),
                    daemon=True,
                ).start()
        from ggapp.gui import main
        main()
