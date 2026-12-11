"""First-class, scoped task Work workspace using the shared AI components."""
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)
from .attachment_composer import AttachmentComposer
from .chat_attachments import attachment_label
from .chat_transcript import ChatTranscript
from .model_picker import ModelPicker
from .theme import primary

def task_progress(row):
    # Only completed, independently verified phase boundaries count.
    return 100 if row['status'] == 'absorbed' else 50 if row['phase'] == 'release' else 0

class TaskPanel(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.task = None
        self.drafts = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.transcript = ChatTranscript()
        self.transcript.setAccessibleName('Task Work conversation')
        self.transcript.setMinimumHeight(230)
        layout.addWidget(self.transcript, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.composer = AttachmentComposer()
        self.composer.editor.setMaximumHeight(100)
        self.composer.editor.setPlaceholderText('Instructions for this task')
        layout.addWidget(self.composer)
        self.model, self.effort = QComboBox(), QComboBox()
        self.model.setAccessibleName('Task model')
        self.effort.setAccessibleName('Task reasoning effort')
        self.picker = ModelPicker(self.model, self.effort, host.research.model_catalog)
        options = QHBoxLayout()
        options.addWidget(self.model, 1)
        options.addWidget(self.effort)
        layout.addLayout(options)
        catalog = QHBoxLayout()
        catalog.addWidget(self.picker.status, 1)
        catalog.addWidget(self.picker.retry)
        layout.addLayout(catalog)
        actions = QGridLayout()
        self.resume = QPushButton('Resume Work')
        self.send = QPushButton('Send')
        self.stop = QPushButton('Stop')
        primary(self.resume)
        self.resume.clicked.connect(self._resume)
        self.send.clicked.connect(self._send)
        self.stop.clicked.connect(self._stop)
        actions.addWidget(self.resume, 0, 0)
        actions.addWidget(self.send, 0, 1)
        actions.addWidget(self.stop, 1, 0, 1, 2)
        layout.addLayout(actions)
        self.hide()

    def set_task(self, row):
        old = self.task['id'] if self.task else None
        ident = row['id'] if row else None
        if old != ident:
            if old:
                self.drafts[old] = (self.composer.editor.toPlainText(), self.composer.entries())
            message, entries = self.drafts.get(ident, ('', []))
            self.composer.editor.setPlainText(message)
            self.composer.set_entries(entries)
            self.transcript.clear()
            self.picker.set_scope(ident)
        self.task = row
        self.setVisible(row is not None)
        if row:
            self.refresh()

    def refresh(self):
        if not self.task:
            return
        self.picker.refresh()
        account, ident = self.task['account_id'], self.task['id']
        queue = self.host.franchise_tasks.queue_status(account)
        running = queue['status'] == 'running'
        self.resume.setEnabled(not running)
        self.send.setEnabled(not running)
        self.stop.setVisible(running and queue.get('current_task') == ident)
        detail = queue['detail'] if running and queue.get('current_task') == ident else self.task.get('detail', '')
        self.status.setText(self.task['status'].title() + ' · ' + self.task['phase'].title() +
                            (' · ' + detail if detail else ''))
        chunks = []
        for row in self.host.franchise_tasks.history(account, ident):
            if row['stage'] == 'request':
                chunks.append(('You', (row['instructions'] or 'Resume Work') +
                               attachment_label(row['attachment_names']), False))
            elif row['response']:
                chunks.append(('Codex · ' + row['stage'].title(), row['response'], True))
        if self.task['checkpoint']:
            chunks.append(('Checkpoint', self.task['checkpoint'], False))
        self.transcript.render_messages(chunks)

    def _resume(self):
        self._start(False)

    def _send(self):
        self._start(True)

    def _start(self, message):
        if not self.task:
            return
        try:
            self.host.task_runner.start(self.task['account_id'], ident=self.task['id'],
                instructions=self.composer.editor.toPlainText() if message else '',
                attachments=self.composer.entries() if message else (),
                model=self.model.currentData() or '', effort=self.effort.currentData() or '')
            if message:
                self.composer.clear()
            self.refresh()
        except (OSError, ValueError, RuntimeError) as error:
            self.status.setText(str(error))

    def _stop(self):
        if self.task:
            queue = self.host.franchise_tasks.queue_status(self.task['account_id'])
            if queue.get('current_task') == self.task['id']:
                self.host.task_runner.stop(self.task['account_id'])
            self.refresh()
