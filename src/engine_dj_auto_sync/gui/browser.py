"""Read-only browsers for the inventory and the Engine DJ library."""
from collections import Counter
from contextlib import closing
from datetime import datetime
import logging
import os
from pathlib import Path
import platform
import posixpath
from threading import Thread

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QTableView, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QListWidget, QHeaderView, QMessageBox,
)
from .. import __version__
from ..core.setup import application_exists
from ..core.engine_library import EngineLibraryReader
from ..engine_import import atomic_json
from ..hierarchy_import import HierarchyBatch
from ..removal import candidates


def playlist_data(path):
    reader = EngineLibraryReader(path)
    with reader.connection() as db:
        uuid = reader._read_info(db).uuid
        rows = db.execute('SELECT id,title,parentListId FROM Playlist ORDER BY title,id').fetchall()
        counts = dict(db.execute('SELECT listId,count(*) FROM PlaylistEntity GROUP BY listId'))
        return uuid, [(i, name or '', parent, counts.get(i, 0)) for i, name, parent in rows]


class Playlists(QDialog):
    def __init__(self, path, title, identity, parent=None, select=True):
        super().__init__(parent)
        self.setWindowTitle('Primary library • Playlists')
        self.resize(720, 550)
        self.uuid, rows = playlist_data(path)
        self.tree = QTreeWidget()
        self.setStyleSheet('QTreeWidget, QLineEdit { background:#1b222d; padding:8px; selection-background-color:#40516a; } QHeaderView::section {background:#242d3a;padding:7px;border:none;}')
        self.tree.setHeaderLabels(['Playlist', 'Direct tracks', 'ID'])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setStretchLastSection(False)
        layout = QVBoxLayout(self)
        search = QLineEdit()
        search.setPlaceholderText('Find a playlist…')
        layout.addWidget(search)
        layout.addWidget(self.tree)
        self.nodes = {i: QTreeWidgetItem([name, str(n), str(i)]) for i, name, _, n in rows}
        parents = {i: p for i, _, p, _ in rows}
        titles = Counter(name.casefold() for _, name, _, _ in rows)
        current = None
        for i, name, parent_id, _ in rows:
            node = self.nodes[i]
            seen = {i}
            p = parent_id
            while p in parents:
                if p in seen:
                    raise ValueError('Cycle in playlist hierarchy.')
                seen.add(p)
                p = parents[p]
            if parent_id in self.nodes:
                self.nodes[parent_id].addChild(node)
            else:
                self.tree.addTopLevelItem(node)
            if identity == (self.uuid, i) or (not identity[1] and name.casefold() == title.casefold()
                                             and titles[name.casefold()] == 1):
                current = node
        if current:
            self.tree.setCurrentItem(current)
            ancestor = current.parent()
            while ancestor:
                ancestor.setExpanded(True)
                ancestor = ancestor.parent()
            self.tree.scrollToItem(current)
        search.textChanged.connect(self.filter)
        button = QPushButton('Use selected playlist' if select else 'Close')
        button.clicked.connect(self.accept)
        if select:
            button.setEnabled(current is not None)
            self.tree.itemSelectionChanged.connect(lambda: button.setEnabled(bool(self.tree.selectedItems())))
        layout.addWidget(button)

    def filter(self, text):
        for node in self.nodes.values():
            node.setHidden(bool(text))
        if text:
            for node in self.nodes.values():
                if text.casefold() in node.text(0).casefold():
                    while node:
                        node.setHidden(False)
                        node = node.parent()
                        if node:
                            node.setExpanded(True)
            if self.tree.currentItem() and self.tree.currentItem().isHidden():
                self.tree.clearSelection()


class Table(QAbstractTableModel):
    def __init__(self, headers, rows):
        super().__init__()
        self.headers, self.rows = headers, rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]

    def data(self, index, role):
        if index.isValid() and role in (Qt.DisplayRole, Qt.ToolTipRole):
            return str(self.rows[index.row()][index.column()])

    def sort(self, column, order):
        if 0 <= column < len(self.headers):
            self.layoutAboutToBeChanged.emit()
            self.rows.sort(key=lambda row: row[column], reverse=order == Qt.DescendingOrder)
            self.layoutChanged.emit()


def preview(service):
    cfg = service.config
    rows = [('Managed missing', reason or 'Check before removal', row['path'])
            for row, reason in candidates(service.monitor.store, cfg)]
    if os.name != 'nt' and any(posixpath.isabs(p) for p in cfg.music_folders):
        from ..core.hierarchy import Hierarchy
        from ..core.library_compare import read_engine, read_inventory
        from ..core.path_mapper import PosixPathMapper
        from ..engine_import import check_target

        if cfg.path_mappings or not all(posixpath.isabs(p) for p in cfg.music_folders):
            raise ValueError('Use absolute local music folders without Windows aliases.')
        if not cfg.engine_databases:
            raise ValueError('Select an Engine DJ database.')
        mapper = PosixPathMapper()
        snapshots = [read_engine(Path(path).absolute(), mapper, cfg.target_playlist,
                                 cfg.target_playlist_id if i == 0 else -1)
                     for i, path in enumerate(cfg.engine_databases)]
        check_target(cfg, snapshots[0])
        h = Hierarchy(cfg, mapper, read_inventory(service.database), snapshots)
    else:
        batch = HierarchyBatch(cfg, service.database, service.runtime.directory,
                               logging.getLogger(__name__), None)
        h = batch.hierarchy()
    counts, actions = h.plan()
    for action in actions:
        rows.append((action['kind'].title(), ' / '.join([cfg.target_playlist]+action['target']), action['path']))
    return ['Action', 'Destination / reason', 'Path'], rows, '   •   '.join(
        f"{v} {k.replace('_', ' ')}" for k, v in counts.items() if v)


def report(service):
    cfg = service.config
    counts = service.monitor.store.status()
    state = service.runtime.status().get('state')
    return dict(version=__version__, system=platform.system(), mode=service.runtime.mode(),
                state=state if state in
                ('idle','paused','scanning','importing','monitoring','waiting','removing','stopped') else 'unknown',
                inventory=counts,
                sources=[Path(path).is_dir() for path in cfg.music_folders],
                databases=[Path(path).is_file() for path in cfg.engine_databases],
                executable=application_exists(cfg.engine_executable),
                auto_import=cfg.auto_import, removal=cfg.remove_missing,
                native_backend=os.name == 'nt')


def load(service, page):
    store = service.monitor.store
    if page == 'Preview':
        return preview(service)
    if page == 'Diagnostics':
        data = report(service)
        return ['Check', 'Value'], [(k.replace('_',' ').title(), str(v)) for k,v in data.items()], 'Export includes only these diagnostic fields.'
    if page == 'Live log':
        with Path('logs/engine_dj_auto_sync.log').open('rb') as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 256 * 1024))
            return [], f.read().decode('utf-8', 'replace').splitlines(), 'Local log • latest 256 KiB'
    with closing(store._connect()) as db:
        if page == 'Activity':
            rows = db.execute("SELECT at,operation,detail,seconds FROM activity ORDER BY rowid DESC LIMIT 2000")
            return ['Time', 'Operation', 'Detail', 'Seconds'], [
                (datetime.fromtimestamp(at).isoformat(' ', 'seconds'), op, detail, round(sec, 2))
                for at, op, detail, sec in rows], 'Latest 2,000 events'
        rows = db.execute("""SELECT status,path,size,modified_ns FROM music_files ORDER BY path""")
        return ['Status', 'File', 'Bytes', 'Modified', 'Path'], [
            (status, Path(path).name, size, datetime.fromtimestamp(stamp/1e9).isoformat(' ', 'seconds'), path)
            for status, path, size, stamp in rows], 'Double-click to open the containing folder.'


class Browser(QDialog):
    def __init__(self, service, parent):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle('Engine DJ AutoSync • Library and monitoring')
        self.resize(1050, 620)
        self.setStyleSheet("""
            QLineEdit, QListWidget, QTableView, QPlainTextEdit, QComboBox {
                background:#1b222d; padding:7px; border:1px solid #344051;
                selection-background-color:#40516a; selection-color:white; }
            QListWidget::item { padding:12px; }
            QListWidget::item:selected { background:#ffc267; color:#11151c; }
            QHeaderView::section { background:#242d3a; padding:8px; border:none; }
        """)
        root = QHBoxLayout(self)
        self.nav = QListWidget()
        self.nav.setFixedWidth(165)
        self.nav.addItems(['Library','Preview','Activity','Live log','Diagnostics'])
        root.addWidget(self.nav)
        layout = QVBoxLayout()
        root.addLayout(layout)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Filter results…')
        tools.addWidget(self.search)
        self.filter = QComboBox()
        tools.addWidget(self.filter)
        self.pause = QPushButton('Pause log')
        self.pause.setCheckable(True)
        tools.addWidget(self.pause)
        self.export = QPushButton('Export report')
        self.export.clicked.connect(self.export_report)
        tools.addWidget(self.export)
        refresh = QPushButton('Refresh')
        refresh.clicked.connect(self.refresh)
        tools.addWidget(refresh)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.table = QTableView()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.doubleClicked.connect(self.open_folder)
        layout.addWidget(self.table)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)
        self.data_set = None
        self.pending = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)
        self.follow = QTimer(self)
        self.follow.timeout.connect(self.update_log)
        self.follow.start(1500)
        self.search.textChanged.connect(self.render)
        self.filter.currentIndexChanged.connect(self.render)
        self.nav.currentTextChanged.connect(self.switch)
        self.nav.setCurrentRow(0)

    def switch(self, page):
        self.data_set = None
        self.search.clear()
        self.filter.clear()
        self.filter.addItems(['All'] + {'Library':['ready','pending','removed'],
            'Live log':['INFO','WARNING','ERROR']}.get(page, []))
        self.filter.setVisible(self.filter.count()>1)
        self.pause.setVisible(page=='Live log')
        self.log.setVisible(page=='Live log')
        self.table.setVisible(page!='Live log')
        self.table.setModel(None)
        self.table.clearSelection()
        self.export.setVisible(page=='Diagnostics')
        self.export.setEnabled(False)
        self.note.setText('Loading…')
        self.refresh()

    def refresh(self):
        if self.pending:
            return
        page = self.nav.currentItem().text()
        result = []
        service = self.service

        def worker():
            try:
                result.append(load(service, page))
            except Exception as exc:
                result.append(str(exc))
        self.pending = page, result
        Thread(target=worker, daemon=True).start()

    def poll(self):
        if not self.pending or not self.pending[1]:
            return
        page, result = self.pending
        self.pending = None
        if page != self.nav.currentItem().text():
            self.refresh()
        elif isinstance(result[0], str):
            self.table.setModel(None)
            self.data_set = None
            self.note.setText(result[0])
        else:
            self.data_set = result[0]
            self.export.setEnabled(page=='Diagnostics')
            self.render()

    def update_log(self):
        if self.log.isVisible() and not self.pause.isChecked():
            self.refresh()

    def render(self):
        if not self.data_set:
            return
        headers, rows, message = self.data_set
        query = self.search.text().casefold()
        kind = self.filter.currentText()
        if not headers:
            lines = [line for line in rows if query in line.casefold()
                     and (kind=='All' or f'| {kind} |' in line)]
            self.log.setPlainText('\n'.join(lines))
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
            self.note.setText(message)
            return
        visible = [r for r in rows if (kind=='All' or r[0]==kind)
                   and (not query or any(query in str(cell).casefold() for cell in r))]
        self.note.setText(f'{len(visible):,} rows    •    {message}')
        self.table.setSortingEnabled(False)
        self.model = Table(headers, visible)
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.table.setSortingEnabled(True)
        for i, name in enumerate(headers):
            self.table.setColumnWidth(i, {'File':260,'Path':540,'Detail':440,'Time':180,
                'Modified':180,'Destination / reason':260,'Value':530,'Check':190}.get(name,140))

    def open_folder(self, index):
        if self.nav.currentRow() == 0:
            folder = Path(self.model.rows[index.row()][-1]).parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def export_report(self):
        path = QFileDialog.getSaveFileName(self, 'Diagnostics', 'autosync-report.json', 'JSON (*.json)')[0]
        if path:
            try:
                atomic_json(Path(path), report(self.service))
            except OSError as exc:
                QMessageBox.warning(self, 'Export failed', str(exc))
