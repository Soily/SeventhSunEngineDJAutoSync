"""One Qt event loop and one continuous worker per inventory."""
from pathlib import Path
from threading import Thread

from PySide6.QtCore import QLockFile, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMainWindow, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .. import __version__
from ..platform_backend import prepare_engine
from ..sync_service import SyncService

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
QPushButton:checked { background:#ffc267; color:#17191e; font-weight:600; }
QPushButton:disabled { color:#8593a6; }
QMenu::item { padding:7px 20px; }
QMenu::item:selected { background:#344051; }
"""


def icon():
    pix = QPixmap(96, 96)
    pix.fill(Qt.transparent)
    with QPainter(pix) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor('#171e29'))
        p.setPen(QPen(QColor('#ffc267'), 6))
        p.drawEllipse(5, 5, 86, 86)
        for angle in (30, 210):
            p.drawArc(22, 22, 52, 52, angle * 16, 134 * 16)
        p.setBrush(QColor('#ffc267'))
        p.drawEllipse(42, 42, 12, 12)
    return QIcon(pix)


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
    def __init__(self, service, config_path):
        super().__init__()
        self.service = service
        self.stopping = False
        self.failure = None
        self.setWindowTitle('Seventh Sun Engine DJ AutoSync')
        self.setWindowIcon(icon())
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
        layout.addWidget(label('Missing managed tracks are tracked for review. No collection entries are deleted.', 'muted'))
        layout.addStretch()
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.menu.addSeparator()
        self.retry = self.menu.addAction('Retry unconfirmed import…', self.confirm_retry)
        for title, path in [('Open config', config_path), ('Open log', Path('logs/engine_dj_auto_sync.log'))]:
            button = QPushButton(title)
            callback = lambda checked=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.resolve())))
            button.clicked.connect(callback)
            self.menu.addAction(title, callback)
            footer.addWidget(button)
        footer.addStretch()
        self.run_now = QPushButton('Run cycle now')
        self.run_now.clicked.connect(service.wake_event.set)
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

    def start(self, background):
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        if not background or not self.tray.isVisible():
            self.show()
        self.thread.start()
        self.timer.start(500)

    def work(self):
        try:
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
            QApplication.exit(int(self.failure is not None))
            return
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
        self.run_now.setEnabled(enabled and mode != 'paused' and state not in ('scanning', 'importing'))
        self.run_now.setToolTip('Run the current mode now. Automatic Sync may import tracks.')
        detail = status.get('detail', '')
        if self.failure:
            state, detail = 'Worker error', self.failure
        elif self.stopping:
            state, detail = 'Stopping', 'Waiting for the current operation to finish.'
        self.state.setText(state.capitalize())
        self.detail.setText(detail)
        self.tray.setToolTip(f'AutoSync • {MODES[mode]} • {state}')
        cfg = self.service.config
        self.summary.setText(f'Inventory    /    {len(cfg.music_folders)} sources    •    {cfg.scan_interval_seconds}s interval    •    Target: {cfg.target_playlist}')
        for name, count in status.get('inventory', {}).items():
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


def run_desktop(config, database, logger, config_path, background):
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    state = database.resolve().parent / (database.resolve().name + '.import')
    state.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(state / 'desktop.lock'))
    lock.setStaleLockTime(0)
    request = state / 'show-dashboard'
    if not lock.tryLock(0):
        if lock.error() != QLockFile.LockFailedError:
            raise OSError('Cannot acquire desktop lock')
        if not background:
            request.touch()
        return 0
    service = SyncService(config, database, logger)
    window = Dashboard(service, config_path)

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
    window.start(background)
    try:
        return app.exec()
    finally:
        service.stop()
        window.thread.join()
        lock.unlock()
