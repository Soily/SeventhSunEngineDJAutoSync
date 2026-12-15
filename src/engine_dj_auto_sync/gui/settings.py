"""Shared first-run assistant and settings editor."""
import os
import re
import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)

from .browser import Playlists
from ..core.engine_library import EngineLibraryReader
from ..core.config import source_databases
from ..core.setup import discover_executable, validate, save_settings


def action(title, callback):
    button = QPushButton(title)
    button.clicked.connect(callback)
    return button


def open_user_guide(parent):
    guide = Path(__file__).resolve().parents[1] / 'User-Guide.txt'
    if not guide.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide))):
        QMessageBox.warning(parent, 'User Guide', 'The user guide could not be opened.')


QUICK_START = """
<h2>Welcome to Engine DJ AutoSync</h2>
<p>Keep your music folders and Engine DJ playlists in sync, automatically.
Your folder structure becomes a playlist structure beneath the target you choose.</p>
<h3>1. Prepare a small test library</h3>
<p>Back up your Engine DJ library and music. In Engine DJ Desktop, create an empty
playlist (for example, <b>AutoSync Test</b>). Put copies of a few songs in a
separate test folder, preferably in a subfolder. Keep Engine DJ available on
an unlocked desktop. Use Engine DJ in English. On macOS, follow the system
permission prompts, including Input Monitoring if requested.</p>
<h3>2. Choose your music source and target</h3>
<p>On <b>Music sources</b>, click Browse and select your test folder. Leave Playlist
prefix empty. On <b>Engine DJ</b>, use Auto-detect, then Check and select playlist
to choose your test playlist. If the library is not detected, browse to
Engine Library/Database2/m.db. Leave Path mappings empty for ordinary local folders.</p>
<h3>3. Start with a preview</h3>
<p>On <b>Synchronization</b>, enable automatic import and Include subfolders.
Choose Performance Mode as the Initial mode. On <b>Removal</b>, turn off Remove
missing managed tracks for your first import. Keep other settings at their defaults,
then choose Save and start. In the dashboard, open Library and monitoring, then Preview.
Check the source files and destination playlists; new files may need another scan to stabilize.</p>
<h3>4. Choose how AutoSync operates</h3>
<p><b>Automatic Sync:</b> imports tracks and creates playlists; removes missing managed
entries when removal is enabled (the default). Keep the desktop idle during automation.<br/>
<b>Performance Mode:</b> scans and compares without changing Engine DJ.<br/>
<b>Paused:</b> stops new scans and native actions; current work finishes first.</p>
<h3>5. Understand automatic removal</h3>
<p>When enabled, removal can delete missing managed tracks from the Engine DJ
Collection (including references in other playlists) and remove empty managed
playlist branches after the configured delay. AutoSync never deletes your source audio.
Keep your source drive or share connected. Test removal only on copied music in a dedicated playlist.</p>
<p>Use Activity or Live log to see verified operations. You can reopen this Quick Start
in Settings at any time, or open the full User Guide below.</p>
"""


class Rows(QWidget):
    def __init__(self, headers, rows, browse=None):
        super().__init__()
        self.browse = browse
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        if browse == 'folder':
            header = self.table.horizontalHeader()
            header.setSectionResizeMode(1, QHeaderView.Interactive)
            header.resizeSection(1, 200)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        layout.addWidget(self.table)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(action('+ Add', lambda: self.add([])))
        if browse:
            controls.addWidget(action('Browse…', self.pick))
        controls.addWidget(action('Remove', lambda: self.table.removeRow(self.table.currentRow())))
        controls.addStretch()
        controls.addWidget(action('Up', lambda: self.move(-1)))
        controls.addWidget(action('Down', lambda: self.move(1)))
        for row in rows:
            self.add(row)

    def add(self, values):
        t = self.table
        i = t.rowCount()
        t.insertRow(i)
        for j in range(t.columnCount()):
            t.setItem(i, j, QTableWidgetItem(values[j] if j < len(values) else ''))
        t.setCurrentCell(i, 0)
        if not values:
            t.editItem(t.item(i, 0))

    def pick(self):
        path = (QFileDialog.getExistingDirectory(self, 'Music source') if self.browse == 'folder'
                else QFileDialog.getOpenFileName(self, 'Engine DJ database')[0])
        if path:
            self.add([path])

    def move(self, delta):
        t = self.table
        i = t.currentRow()
        j = i + delta
        if i >= 0 and 0 <= j < t.rowCount():
            for col in range(t.columnCount()):
                a, b = t.takeItem(i, col), t.takeItem(j, col)
                t.setItem(j, col, a)
                t.setItem(i, col, b)
            t.selectRow(j)

    def values(self):
        t = self.table
        rows = [[t.item(i, j).text().strip() for j in range(t.columnCount())]
                for i in range(t.rowCount())]
        if any(not row[0] for row in rows):
            raise ValueError('Fill in or remove empty rows.')
        return rows


class Settings(QDialog):
    def __init__(self, cfg, path, wizard=False, parent=None):
        super().__init__(parent)
        self.path = path
        self.original = path.read_bytes() if path.exists() else None
        self.wizard = wizard
        self.saved = None
        self.identity = (cfg.target_database_uuid, cfg.target_playlist_id)
        self.primary = cfg.engine_databases[:1]
        self.target = cfg.target_playlist
        self.setWindowTitle('Engine DJ AutoSync • ' + ('First setup' if wizard else 'Settings'))
        self.resize(930, 565)
        self.setStyleSheet("""
            QCheckBox::indicator { width:20px; height:20px; }
            QLineEdit, QComboBox, QSpinBox, QListWidget, QTableWidget {
                background:#1b222d; padding:6px; border:1px solid #344051;
                selection-background-color:#40516a; selection-color:white; }
            QListWidget::item { padding:12px 8px; }
            QListWidget::item:selected { background:#ffc267; color:#11151c; }
            QHeaderView::section { background:#242d3a; padding:6px; border:none; }
            QTableWidget { gridline-color:#344051; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 22, 22, 22)
        title = QLabel('Set up AutoSync' if wizard else 'Settings')
        title.setObjectName('title')
        outer.addWidget(title)
        center = QHBoxLayout()
        outer.addLayout(center, 1)
        self.nav = QListWidget()
        self.nav.setFixedWidth(192)
        self.pages = QStackedWidget()
        center.addWidget(self.nav)
        center.addWidget(self.pages, 1)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.fields = {}

        self.nav.addItem('Quick Start')
        self.quick_start = QTextBrowser()
        self.quick_start.setObjectName('quickStart')
        self.quick_start.setStyleSheet('QTextBrowser { background:#1b222d; color:#edf1f8; border:1px solid #344051; padding:12px; }')
        self.quick_start.setHtml(QUICK_START)
        self.pages.addWidget(self.quick_start)

        form = self.page('Music sources', 'Add local or mounted folders. Leave Playlist prefix empty for the target itself. Only enter existing subplaylists below it, separated by /.')
        self.prefixes = cfg.source_playlist_paths
        self.sources = Rows(['Music folder', 'Playlist prefix'],
                            [[p, '/'.join(cfg.source_playlist_paths.get(p, []))] for p in cfg.music_folders], 'folder')
        form.addRow(self.sources)
        form.addRow(action('Check folders', self.check_sources))

        form = self.page('Engine DJ', 'The first database is the primary library. Reorder with Up and Down.')
        self.databases = Rows(['Engine DJ database (m.db)'], [[p] for p in cfg.engine_databases], 'file')
        form.addRow(self.databases)
        self.field(form, cfg, 'target_playlist', 'Target playlist')
        self.field(form, cfg, 'engine_executable', 'Application', browse=True)
        buttons = QHBoxLayout()
        buttons.addWidget(action('Auto-detect', self.detect))
        buttons.addWidget(action('Check and select playlist…', self.playlists))
        form.addRow(buttons)

        form = self.page('Path mappings', 'Map absolute Windows library aliases to monitored paths. These mappings apply to native Engine DJ imports.')
        self.mappings = Rows(['Engine DJ path', 'Monitored path'],
                             [[r['source'], r['target']] for r in cfg.path_mappings])
        form.addRow(self.mappings)

        form = self.page('Synchronization', 'The saved operating mode takes precedence over the initial mode. Automatic imports require a supported desktop.')
        for name, caption in [('scan_interval_seconds', 'Scan interval (s)'),
                              ('file_stability_seconds', 'File stability (s)'),
                              ('minimum_idle_seconds', 'Minimum idle time (s)'),
                              ('import_batch_size', 'Tracks per batch'),
                              ('recursive', 'Include subfolders'),
                              ('auto_import', 'Enable automatic import'),
                              ('audio_extensions', 'Audio extensions')]:
            self.field(form, cfg, name, caption)
        self.field(form, cfg, 'startup_mode', 'Initial mode', ['performance', 'automatic', 'paused'])

        removal_help = ('Automatic Sync manages verified source and playlist matches, including earlier imports. '
                        'It removes missing managed tracks. After a verified move, '
                        'the old Collection entry and all of its playlist references are removed. '
                        'Source files are never deleted.')
        if sys.platform == 'darwin':
            removal_help += ' Keep the old playlist and track visible.'
        form = self.page('Removal', removal_help)
        self.field(form, cfg, 'remove_missing', 'Remove missing managed tracks')
        self.field(form, cfg, 'removal_delay_seconds', 'Removal delay (s)')
        self.field(form, cfg, 'detect_moves', 'Check for moves and renames')
        form = self.page('Application', 'Use a separate AutoSync inventory. A different inventory has its own mode and import history. Display options apply on Windows.')
        self.field(form, cfg, 'inventory_database', 'Inventory database', browse=True)
        self.field(form, cfg, 'engine_render_backend', 'Rendering', ['default', 'software'])
        self.field(form, cfg, 'display_resolution', 'Display resolution')
        self.fields['display_resolution'].lineEdit().setPlaceholderText('Current display or 1920 x 1080')
        foot = QHBoxLayout()
        outer.addLayout(foot)
        foot.addWidget(action('Cancel', self.reject))
        foot.addWidget(action('User Guide', lambda: open_user_guide(self)))
        foot.addStretch()
        self.back = action('Back', lambda: self.nav.setCurrentRow(self.nav.currentRow()-1))
        self.back.setVisible(wizard)
        foot.addWidget(self.back)
        self.save = action('', self.submit)
        self.save.setObjectName('primary')
        foot.addWidget(self.save)
        self.nav.currentRowChanged.connect(self.step)
        self.nav.setCurrentRow(0 if wizard else 1)
        if wizard:
            self.detect(silent=True)

    def page(self, name, description):
        self.nav.addItem(name)
        page = QWidget()
        form = QFormLayout(page)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        hint = QLabel(description)
        hint.setWordWrap(True)
        hint.setObjectName('muted')
        form.addRow(hint)
        self.pages.addWidget(page)
        return form

    def field(self, form, cfg, name, caption, choices=None, browse=False):
        value = getattr(cfg, name)
        if name == 'display_resolution':
            widget = QComboBox()
            widget.setEditable(True)
            widget.addItem('')
            if os.name == 'nt':
                from ..windows_startup import display_resolutions
                widget.addItems([f'{w} x {h}' for w, h in display_resolutions()])
            widget.setCurrentText(' x '.join(map(str, value or [])))
        elif choices:
            widget = QComboBox()
            for choice in choices:
                widget.addItem({'software':'Software rendering', 'default':'Engine DJ default',
                                'automatic':'Automatic Sync', 'performance':'Performance Mode'}.get(choice, choice.title()), choice)
            widget.setCurrentIndex(widget.findData(value))
        elif isinstance(value, bool):
            widget = QCheckBox()
            widget.setChecked(value)
        elif isinstance(value, int):
            widget = QSpinBox()
            widget.setRange(0, 2147483647)
            widget.setValue(value)
        else:
            if name == 'audio_extensions':
                value = ', '.join(value)
            widget = QLineEdit(value)
        widget.setToolTip({
            'removal_delay_seconds':'Time since the first complete scan that missed this file.',
            'detect_moves':'Check the destination before removing the old Collection entry. Ambiguous matches are held for review.',
            'startup_mode':'Used only when this inventory has no saved mode.',
            'engine_render_backend':'Software rendering applies when AutoSync launches Engine DJ.',
            'file_stability_seconds':'Wait until size and modification time remain unchanged.',
            'minimum_idle_seconds':'Wait after mouse or keyboard activity before native actions.',
            'import_batch_size':'A complete folder can exceed the batch size.',
        }.get(name, caption))
        self.fields[name] = widget
        if browse:
            row = QHBoxLayout()
            row.addWidget(widget)
            row.addWidget(action('Browse…', lambda: self.browse(name)))
            form.addRow(caption, row)
        else:
            form.addRow(caption, widget)

    def browse(self, name):
        path = QFileDialog.getOpenFileName(self, 'Select file')[0]
        if path:
            self.fields[name].setText(path)

    def detect(self, checked=False, silent=False):
        exe = self.fields['engine_executable']
        if not exe.text():
            exe.setText(discover_executable(os.environ))
        music = QStandardPaths.writableLocation(QStandardPaths.MusicLocation)
        db = Path(music)/'Engine Library'/'Database2'/'m.db'
        if not self.databases.table.rowCount() and db.is_file():
            self.databases.add([str(db)])
        self.detect_sources()
        if not silent and not self.databases.table.rowCount():
            QMessageBox.information(self, 'Discovery', 'No database found in Music. Browse to your m.db file.')

    def detect_sources(self):
        try:
            paths = [r[0] for r in self.databases.values()]
            folders = [r[0] for r in self.sources.values()]
            for path in source_databases(paths, folders)[len(paths):]:
                self.databases.add([path])
        except (ValueError, OSError):
            # Incomplete edits are validated on submit.
            return

    def playlists(self):
        try:
            rows = self.databases.values()
            if not rows:
                raise ValueError('Add an Engine DJ database first.')
            for row in rows[1:]:
                EngineLibraryReader(row[0]).information()
            title = self.fields['target_playlist'].text()
            selected = self.identity if self.primary == rows[0] and title == self.target else ('', None)
            dialog = Playlists(rows[0][0], title, selected, self)
            if dialog.exec() and dialog.tree.selectedItems():
                node = dialog.tree.selectedItems()[0]
                self.target = node.text(0)
                self.primary = rows[0]
                self.identity = (dialog.uuid, int(node.text(2)))
                self.fields['target_playlist'].setText(self.target)
        except (ValueError, sqlite3.Error, OSError) as exc:
            QMessageBox.warning(self, 'Database check', str(exc))

    def step(self, i):
        if self.wizard and i >= 0 and self.nav.item(i).text() == 'Engine DJ':
            self.detect_sources()
        self.back.setEnabled(i > 0)
        self.save.setText(('Next' if i < self.pages.count()-1 else 'Save and start')
                          if self.wizard else 'Save and restart worker')

    def collect(self):
        data = {}
        for name, widget in self.fields.items():
            if isinstance(widget, QCheckBox):
                value = widget.isChecked()
            elif isinstance(widget, QSpinBox):
                value = widget.value()
            elif isinstance(widget, QComboBox):
                value = widget.currentText().strip() if widget.isEditable() else widget.currentData()
            else:
                value = widget.text().strip()
            data[name] = value
        resolution = data['display_resolution']
        if resolution and not re.fullmatch(r'\d+\s*[xX×]\s*\d+', resolution):
            raise ValueError('Enter width x height or leave display resolution empty.')
        data['display_resolution'] = list(map(int, re.findall(r'\d+', resolution))) or None
        data['audio_extensions'] = [x.strip() for x in data['audio_extensions'].split(',') if x.strip()]
        sources = self.sources.values()
        data['music_folders'] = [p for p, _ in sources]
        data['source_playlist_paths'] = {}
        for path, prefix in sources:
            previous = self.prefixes.get(path)
            if previous is not None and '/'.join(previous) == prefix:
                data['source_playlist_paths'][path] = previous
            elif prefix:
                data['source_playlist_paths'][path] = [part.strip() for part in prefix.split('/')]
        data['engine_databases'] = [p for p, in self.databases.values()]
        data['path_mappings'] = [dict(source=a, target=b) for a, b in self.mappings.values()]
        if data['engine_databases'][:1] == self.primary and data['target_playlist'] == self.target:
            data['target_database_uuid'], data['target_playlist_id'] = self.identity
        return validate(data)

    def submit(self):
        i = self.nav.currentRow()
        if self.wizard and i < self.pages.count()-1:
            self.nav.setCurrentRow(i+1)
            return
        try:
            cfg = self.collect()
            save_settings(self.path, self.original, cfg)
            self.saved = cfg
            self.accept()
        except (ValueError, OSError, TypeError, sqlite3.Error) as exc:
            QMessageBox.warning(self, 'Settings could not be saved', str(exc))

    def check_sources(self):
        from threading import Thread
        from PySide6.QtCore import QTimer
        try:
            rows = self.sources.values()
        except ValueError as exc:
            QMessageBox.warning(self, 'Music sources', str(exc))
            return
        button = self.sender()
        button.setEnabled(False)
        button.setText('Checking…')
        results = []

        def check():
            for path, _ in rows:
                try:
                    with os.scandir(path):
                        results.append(f'Available    {path}')
                except OSError as exc:
                    results.append(str(exc))

        thread = Thread(target=check, daemon=True)
        timer = QTimer(self)

        def finish():
            if not thread.is_alive():
                timer.stop()
                button.setEnabled(True)
                button.setText('Check folders')
                QMessageBox.information(self, 'Music sources', '\n'.join(results) or 'Add a folder first.')
                timer.deleteLater()

        timer.timeout.connect(finish)
        thread.start()
        timer.start(100)
