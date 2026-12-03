"""Owner-facing editor for private account knowledge."""
import sqlite3

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog,
                               QLabel, QPlainTextEdit, QPushButton, QVBoxLayout)

from .account_notes import CATEGORIES
from .record_form import edit_record


class AccountNotesDialog(QDialog):
    def __init__(self, parent, notes, account):
        super().__init__(parent)
        self.notes, self.account, self.entry = notes, account, None
        self.setWindowTitle('Private account notes')
        self.resize(680, 480)
        layout = QVBoxLayout(self)
        text = QLabel('Keep strategies, lessons, commitments and other account knowledge locally. '
                      'Notes are not automatically sent to Codex. Earlier revisions are retained.')
        text.setWordWrap(True)
        layout.addWidget(text)
        self.choice = QComboBox()
        self.choice.setAccessibleName('Account note')
        self.choice.currentIndexChanged.connect(self._selected)
        layout.addWidget(self.choice)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Account note revision history')
        layout.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        for title, callback in (('Add note…', self._add), ('Edit selected…', self._edit),
                                ('Resolve / reopen', self._toggle), ('Refresh', self._reload)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            actions.addWidget(button)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self._reload()

    def _reload(self, selected=None):
        if not isinstance(selected, str):
            selected = self.choice.currentData()
        try:
            rows = self.notes.list(self.account)
            with QSignalBlocker(self.choice):
                self.choice.clear()
                for row in rows:
                    self.choice.addItem(f"{row['category']} · {row['status']} · {row['body'].splitlines()[0][:70]}", row['note_id'])
                if selected:
                    self.choice.setCurrentIndex(max(0, self.choice.findData(selected)))
            self._selected()
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])

    def _selected(self):
        ident = self.choice.currentData()
        try:
            versions = self.notes.history(self.account, ident) if ident else []
            self.entry = versions[0] if versions else None
            self.preview.setPlainText('\n\n'.join(
                f"Revision {row['revision']} · {row['updated_at']} · {row['category']} · {row['status']}\n{row['body']}"
                for row in versions))
        except (ValueError, OSError, sqlite3.Error) as error:
            self.entry = None
            self.status.setText(str(error)[:400])

    def _add(self):
        category, accepted = QInputDialog.getItem(self, 'Note category', 'Choose a category:', CATEGORIES, editable=False)
        if accepted:
            self._edit_note(category)

    def _edit(self):
        if self.entry:
            self._edit_note(self.entry['category'], self.entry)

    def _edit_note(self, category, existing=None):
        saved, note = edit_record(self, 'Account note', [('Note', existing['body'] if existing else '', True)],
            lambda values, _: self.notes.save(self.account, category=category, body=values[0],
                status=existing['status'] if existing else 'active', note=existing['note_id'] if existing else None,
                expected=existing['revision'] if existing else None), multiline_height=220)
        if saved:
            self._reload(note)

    def _toggle(self):
        row = self.entry
        if not row:
            return
        try:
            self.notes.save(self.account, category=row['category'], body=row['body'],
                            status='resolved' if row['status'] == 'active' else 'active',
                            note=row['note_id'], expected=row['revision'])
            self._reload(row['note_id'])
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
