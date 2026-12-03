"""Surface pending portfolio approvals in both desktop hosts."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QPlainTextEdit,
                               QVBoxLayout)


class ApprovalPopup(QObject):
    def __init__(self, parent, coordinator):
        super().__init__(parent)
        self.coordinator = coordinator
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='portfolio-approvals')
        self.dialog = self.poll = self.decision = None
        self.seen = set()
        self.timer = QTimer(self)
        self.timer.setInterval(600)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

    def refresh(self):
        if self.decision is not None and self.decision.done():
            decision, self.decision = self.decision, None
            try:
                decision.result()
            except (ValueError, OSError, sqlite3.Error) as error:
                if self.dialog is not None:
                    self.error.setText(str(error)[:350])
                    self.buttons.setEnabled(True)
            else:
                if self.dialog is not None:
                    self.dialog.accept()
        if self.dialog is not None:
            return
        if self.poll is None:
            self.poll = self.pool.submit(self.coordinator.next_approval, frozenset(self.seen))
        elif self.poll.done():
            poll, self.poll = self.poll, None
            try:
                request = poll.result()
            except (OSError, sqlite3.Error):
                return
            if request:
                self.show(request)

    def show(self, request):
        dialog = self.dialog = QDialog()
        dialog.setWindowTitle('Portfolio Manager approval')
        dialog.resize(560, 370)
        layout = QVBoxLayout(dialog)
        action = QLabel(request['action'])
        action.setTextFormat(Qt.TextFormat.PlainText)
        action.setWordWrap(True)
        layout.addWidget(action)
        description = QPlainTextEdit()
        description.setReadOnly(True)
        description.setPlainText('\n\n'.join(filter(None, (
            f"Project {request['project_id']} · Cost CAD {request['cost_cad']:g}",
            request['reason'], request['scope'], request['consequences'], request['after']))))
        layout.addWidget(description, 1)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.buttons = QDialogButtonBox()
        layout.addWidget(self.buttons)
        for label, decision in (('Approve once', 'approve'), ('Deny', 'deny'), ('Review later', 'later')):
            button = self.buttons.addButton(label, QDialogButtonBox.ButtonRole.ActionRole)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, value=decision: self.resolve(request['id'], value))
        dialog.finished.connect(lambda _result: self.finished(request['id'], dialog))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def resolve(self, ident, decision):
        if self.decision is None:
            self.buttons.setEnabled(False)
            self.decision = self.pool.submit(self.coordinator.resolve_request, ident, decision)

    def finished(self, ident, dialog):
        self.seen.add(ident)
        self.dialog = None
        dialog.deleteLater()

    def close(self):
        self.timer.stop()
        if self.dialog is not None:
            self.dialog.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
