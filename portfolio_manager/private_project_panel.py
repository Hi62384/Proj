"""Local owner controls for a private account project."""
import sqlite3

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from .private_projects import STATES


class PrivateProjectPanel(QWidget):
    saved = Signal()

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.ident = None
        self.record = None
        layout = QVBoxLayout(self)
        self.source = QLabel()
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        form = QFormLayout()
        layout.addLayout(form)
        self.title = QLineEdit()
        self.title.setMaxLength(180)
        form.addRow('Private project title', self.title)
        self.due = QLineEdit()
        self.due.setPlaceholderText('YYYY-MM-DD')
        form.addRow('Due date', self.due)
        self.state = QComboBox()
        for key, label in STATES.items():
            self.state.addItem(label, key)
        form.addRow('Status', self.state)
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName('Private project notes and evidence')
        self.notes.setPlaceholderText('Tasks, progress, delivery evidence, and next step')
        layout.addWidget(self.notes, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.accept_source = QPushButton('Acknowledge assignment update')
        self.accept_source.clicked.connect(lambda: self._save(accept=True))
        actions.addWidget(self.accept_source)
        self.save = QPushButton('Save private work')
        self.save.clicked.connect(self._save)
        actions.addWidget(self.save)
        reload = QPushButton('Reload saved project')
        reload.clicked.connect(self.reload)
        actions.addWidget(reload)
        self.files = QPushButton('Open private files')
        self.files.clicked.connect(self._open_files)
        layout.addWidget(self.files)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def set_project(self, ident):
        if ident == self.ident:
            return
        self.ident = ident
        self.setVisible(ident is not None)
        if ident:
            self.reload()
        else:
            self.record = None
            self.title.clear()
            self.due.clear()
            self.notes.clear()
            self.source.clear()
            self.status.clear()

    def reload(self):
        try:
            record = self.store.get(self.ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.record = None
            self.status.setText(str(error))
            self.save.setEnabled(False)
            self.files.setEnabled(False)
            self.accept_source.hide()
            return
        self.record = record
        self.title.setText(record['title'])
        self.due.setText(record['due_date'] or '')
        self.state.setCurrentIndex(self.state.findData(record['state']))
        self.notes.setPlainText(record['notes'])
        self._show_source()
        self.save.setEnabled(True)
        self.files.setEnabled(True)
        self.status.clear()

    def refresh_source(self):
        if self.record is None:
            return
        current = self.store.get(self.ident)
        if self.record['revision'] != current['revision']:
            self.status.setText('The saved project changed in another window. Reload before saving.')
        if current['latest_version'] != self.record['latest_version']:
            for key in ('latest_version', 'latest_title', 'latest_due'):
                self.record[key] = current[key]
            self._show_source()

    def _show_source(self):
        record = self.record
        changed = record['source_version'] != record['latest_version']
        self.source.setText(f"Updated assignment: {record['latest_title']}\n"
                            f"Source due date: {record['latest_due'] or 'None'}" if changed
                            else 'Linked to a reviewed mailbox assignment. Stored in the private controller database.')
        self.accept_source.setVisible(changed)

    def _save(self, checked=False, *, accept=False):
        record = self.record
        if record is None:
            return
        try:
            self.store.save(self.ident, revision=record['revision'], title=self.title.text(),
                            due=self.due.text().strip(), state=self.state.currentData(),
                            notes=self.notes.toPlainText(),
                            accept_assignment=record['latest_version'] if accept else None)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
        else:
            self.reload()
            self.status.setText('Private project saved.')
            self.saved.emit()

    def _open_files(self):
        try:
            folder = self.store.work_folder(self.ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.status.setText('The private workspace folder could not be opened.')
