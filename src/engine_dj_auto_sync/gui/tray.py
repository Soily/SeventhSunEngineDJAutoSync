"""One Qt event loop and one continuous worker per inventory."""
import os
from pathlib import Path
import sys
from threading import Thread

from PySide6.QtCore import QLockFile, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMainWindow, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .. import __version__
from ..platform_backend import prepare_engine, check_owner
from ..core.config import AppConfig
from ..core.setup import discover_executable
from . import app_icon
from .settings import Settings, open_user_guide
from .browser import Browser, Playlists
from ..sync_service import SyncService
from ..controller import controller_lease, ControllerUnavailable

MODES = {'automatic': 'Automatic Sync', 'performance': 'Performance Mode', 'paused': 'Paused'}
STYLE = """
QWidget { background:#11151c; color:#edf1f8; font-size:14px; }
QLabel { background:transparent; }
QFrame#card { background:#1b222d; border:1px solid #2a3442; border-radius:12px; }
QLabel#brand { color:#ffc267; font-size:12px; font-weight:700; letter-spacing:2px; }
QLabel#title { font-size:27px; font-weight:700; }
QLabel#count { font-size:32px; font-weight:600; }
QLabel#muted { color:#aab8ca; font-size:13px; }
QLabel#state { color:#73dec0; font-size:21px; font-weight:600; }
QPushButton { background:#242d3a; padding:11px 14px; border:1px solid #344051; border-radius:8px; }
QPushButton:hover, QPushButton:focus { border-color:#ffc267; }
QPushButton:checked, QPushButton#primary { background:#ffc267; color:#17191e; font-weight:600; }
QPushButton:disabled { color:#8593a6; }
QMenu::item { padding:7px 20px; }
QMenu::item:selected { background:#344051; }
"""


def label(text, style):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(style)
    return widget


def card():
    frame = QFrame()
    frame.setObjectName('card')
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    return frame, layout


class Dashboard(QMainWindow):
    finished = Signal(int)

    def __init__(self, service, config_path):
        super().__init__()
        self.service = service
        self.config_path = config_path
        self.restart = False
        self.initial_counts = {}
        self.failure_shown = False
        self.stopping = False
        self.failure = None
        self.setWindowTitle('Seventh Sun Engine DJ AutoSync')
        self.setWindowIcon(app_icon())
        self.resize(880, 550)
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        layout.addWidget(label('SEVENTH SUN STUDIO', 'brand'))
        top = QHBoxLayout()
        top.addWidget(label('Engine DJ AutoSync', 'title'))
        top.addStretch()
        top.addWidget(label(f'Dashboard    /    v{__version__}', 'muted'))
        layout.addLayout(top)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.group = QButtonGroup(self)
        self.buttons = {}
        self.menu = QMenu(self)
        self.menu.addAction('Open dashboard', self.reveal)
        self.menu.addSeparator()
        self.actions = {}
        for mode, name in MODES.items():
            button = QPushButton(name)
            button.setCheckable(True)
            self.group.addButton(button)
            self.buttons[mode] = button
            controls.addWidget(button)
            action = self.menu.addAction(name)
            action.setCheckable(True)
            self.actions[mode] = action
            for signal in (button.clicked, action.triggered):
                signal.connect(lambda checked=False, m=mode: self.choose(m))
        frame, panel = card()
        layout.addWidget(frame)
        self.state = label('Starting…', 'state')
        self.detail = label('', 'muted')
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        panel.addWidget(self.state)
        panel.addWidget(self.detail)
        self.summary = label('', 'muted')
        layout.addWidget(self.summary)
        grid = QGridLayout()
        layout.addLayout(grid)
        self.counts = {}
        for i, (key, title) in enumerate([
            ('active', 'Active files'), ('ready', 'Stable files'),
            ('pending', 'Stabilizing'), ('managed_missing', 'Managed missing')
        ]):
            frame, panel = card()
            self.counts[key] = label('—', 'count')
            panel.addWidget(label(title, 'muted'))
            panel.addWidget(self.counts[key])
            grid.addWidget(frame, 0, i)
            grid.setColumnStretch(i, 1)
        line = QHBoxLayout()
        layout.addLayout(line)
        for title, callback in [('Library and monitoring', self.browse), ('Playlists', self.playlists)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            line.addWidget(button)
        line.addStretch()
        removal = 'On • Automatic Sync only' if service.config.remove_missing else 'Off'
        line.addWidget(label('Managed removal: ' + removal, 'muted'))
        layout.addStretch()
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.menu.addSeparator()
        self.retry = self.menu.addAction('Retry unconfirmed import…', self.confirm_retry)
        self.settings = QPushButton('Settings')
        self.settings.setObjectName('primary')
        self.settings.clicked.connect(self.configure)
        self.settings_action = self.menu.addAction('Settings', self.configure)
        self.menu.addAction('User Guide', lambda: open_user_guide(self))
        footer.addWidget(self.settings)
        for title, path in [ ('Open log', Path('logs/engine_dj_auto_sync.log'))]:
            button = QPushButton(title)
            callback = lambda checked=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.resolve())))
            button.clicked.connect(callback)
            self.menu.addAction(title, callback)
            footer.addWidget(button)
        footer.addStretch()
        self.run_now = QPushButton('Run cycle now')
        self.run_now.clicked.connect(service.run_now)
        footer.addWidget(self.run_now)
        self.exit_button = QPushButton('Exit safely')
        self.exit_button.clicked.connect(self.shutdown)
        footer.addWidget(self.exit_button)
        self.menu.addAction('Exit safely', self.shutdown)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activated)
        self.thread = Thread(target=self.work, name='AutoSync')
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def browse(self):
        dialog = Browser(self.service, self)
        dialog.exec()
        dialog.deleteLater()

    def playlists(self):
        cfg = self.service.config
        try:
            if not cfg.engine_databases:
                raise ValueError('Choose an Engine DJ database in Settings first.')
            dialog = Playlists(cfg.engine_databases[0], cfg.target_playlist,
                               (cfg.target_database_uuid, cfg.target_playlist_id), self, select=False)
            dialog.exec()
            dialog.deleteLater()
        except Exception as exc:
            QMessageBox.warning(self, 'Playlists', str(exc))

    def configure(self):
        try:
            dialog = Settings(AppConfig.load(self.config_path), self.config_path, parent=self)
            if dialog.exec() and dialog.saved:
                self.restart = True
                self.shutdown()
        except (ValueError, TypeError, OSError) as exc:
            QMessageBox.warning(self, 'Cannot open settings', str(exc))

    def start(self, background):
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        if not background or not self.tray.isVisible():
            self.show()
        self.thread.start()
        self.timer.start(500)

    def work(self):
        try:
            self.initial_counts = self.service.monitor.store.status()
            self.service.run(prepare=prepare_engine)
        except Exception as error:
            self.service.log.exception('Worker stopped')
            self.failure = str(error) or type(error).__name__

    def activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.reveal()

    def reveal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def choose(self, mode):
        try:
            self.service.set_mode(mode)
        except OSError as error:
            QMessageBox.warning(self, 'Cannot change mode', str(error))
        self.refresh()

    def confirm_retry(self):
        if QMessageBox.question(self, 'Retry import', 'Reviewed the comparison? Retry the unconfirmed delivery?',
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            try:
                self.service.retry_unconfirmed()
            except ValueError as error:
                QMessageBox.warning(self, 'Retry unavailable', str(error))

    def refresh(self):
        if self.stopping and not self.thread.is_alive():
            self.timer.stop()
            self.tray.hide()
            self.finished.emit(int(self.failure is not None))
            return
        self.settings.setEnabled(not self.stopping)
        self.settings_action.setEnabled(not self.stopping)
        runtime = self.service.runtime
        mode = runtime.mode()
        status = runtime.status()
        enabled = not self.stopping and self.failure is None
        for key in MODES:
            for control in (self.actions[key], self.buttons[key]):
                control.setChecked(key == mode)
                control.setEnabled(enabled)
        state = status.get('state', 'starting')
        self.retry.setEnabled(enabled and mode == 'automatic' and self.service.config.auto_import)
        self.run_now.setEnabled(enabled and mode != 'paused' and state not in ('scanning', 'importing', 'removing'))
        self.run_now.setToolTip('Run the current mode now. Automatic Sync may import tracks.')
        detail = status.get('detail', '')
        if self.failure:
            state, detail = 'Worker error', self.failure
            if not self.failure_shown:
                self.failure_shown = True
                self.tray.showMessage('AutoSync worker stopped', detail)
        elif self.stopping:
            state, detail = 'Stopping', 'Waiting for the current operation to finish.'
        self.state.setText(state.capitalize())
        self.detail.setText(detail)
        self.tray.setToolTip(f'AutoSync • {MODES[mode]} • {state}')
        cfg = self.service.config
        unit = 'source' if len(cfg.music_folders) == 1 else 'sources'
        self.summary.setText(f'Inventory    /    {len(cfg.music_folders)} {unit}    •    {cfg.scan_interval_seconds}s interval    •    Target: {cfg.target_playlist}')
        counts = status.get('inventory') or self.initial_counts
        if status.get('inventory'):
            self.initial_counts = counts
        for name, count in counts.items():
            if name in self.counts:
                self.counts[name].setText(f'{count:,}')

    def shutdown(self):
        self.stopping = True
        self.service.stop()
        self.refresh()

    def closeEvent(self, event):
        event.ignore()
        if self.tray.isVisible():
            self.hide()
        else:
            self.shutdown()


def run_desktop(config_path, override, logger, background):
    app = QApplication.instance() or QApplication([])
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    try:
        while True:
            config = AppConfig.load(config_path) if config_path.exists() else AppConfig()
            if not config.music_folders:
                if background:
                    raise ValueError('Run gui to configure music sources before unattended startup.')
                if override is not None:
                    config.inventory_database = str(override)
                with controller_lease():
                    if not config_path.exists():
                        config.target_playlist = ''
                        if sys.platform == 'darwin' and getattr(sys, 'frozen', False):
                            config.engine_executable = discover_executable(os.environ)
                            prepare_engine(config, logger)
                    wizard = Settings(config, config_path, wizard=True)
                    if not wizard.exec():
                        return 0
                    config = wizard.saved
            database = override or Path(config.inventory_database)
            result, restart = run_instance(app, config, database, logger, config_path, background)
            if not restart:
                return result
            background = False
    except Exception as error:
        if not background:
            QMessageBox.critical(None, 'AutoSync could not start', str(error))
        raise


def run_instance(app, config, database, logger, config_path, background):
    state = database.resolve().parent / (database.resolve().name + '.import')
    state.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(state / 'desktop.lock'))
    lock.setStaleLockTime(0)
    request = state / 'show-dashboard'
    if not lock.tryLock(0):
        if lock.error() != QLockFile.LockFailedError:
            raise OSError('Cannot acquire desktop lock')
        info = lock.getLockInfo()
        if not info:
            raise OSError('Cannot identify the running desktop instance.')
        check_owner(info[-3])
        if not background:
            request.touch()
        return 0, False
    try:
        with controller_lease():
            return run_owned_instance(app, config, database, logger, config_path, background, request)
    except ControllerUnavailable as error:
        logger.warning('%s', error)
        if not background:
            QMessageBox.warning(None, 'AutoSync controller unavailable', str(error))
        return 1, False
    finally:
        lock.unlock()


def run_owned_instance(app, config, database, logger, config_path, background, request):
    service = SyncService(config, database, logger)
    window = Dashboard(service, config_path)
    window.finished.connect(app.exit)

    def check_request():
        try:
            request.unlink()
        except FileNotFoundError:
            return
        except OSError as error:
            logger.warning('Cannot acknowledge dashboard request: %s', error)
            return
        window.reveal()

    window.timer.timeout.connect(check_request)
    try:
        window.start(background)
        return app.exec(), window.restart
    finally:
        service.stop()
        if window.thread.ident is not None:
            window.thread.join()
        window.timer.stop()
        window.tray.hide()
        window.deleteLater()
