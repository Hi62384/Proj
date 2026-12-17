"""First-class, scoped task Work workspace using the shared AI components."""
import json
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QPlainTextEdit)
from .attachment_composer import AttachmentComposer
from .chat_attachments import attachment_label
from .chat_transcript import ChatTranscript
from .model_picker import ModelPicker
from .theme import primary

def task_progress(row):
    # Only completed, independently verified phase boundaries count.
    return 100 if row['status'] == 'absorbed' else 50 if row['phase'] == 'release' else 0

class TaskPanel(QWidget):
    open_delivery_browser = Signal(str, str)

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.task = None
        self.drafts = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        self.owner = QComboBox()
        self.owner.addItems(['Owner', 'Assisted', 'Manager', 'Removed'])
        self.owner.setToolTip('Only Manager allows automatic dispatch. Removed keeps the task outside the queue.')
        self.priority = QComboBox()
        self.priority.addItems(['High', 'Normal', 'Low'])
        save = QPushButton('Save queue settings')
        save.clicked.connect(self._save_control)
        for widget in (self.owner, self.priority, save):
            controls.addWidget(widget)
        layout.addLayout(controls)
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
        self.configure_delivery = QPushButton('Set delivery target')
        self.configure_delivery.clicked.connect(self._configure_delivery)
        self.delivery_browser = QPushButton('Open franchise browser')
        self.delivery_browser.clicked.connect(self._delivery_browser)
        actions.addWidget(self.configure_delivery, 2, 0)
        actions.addWidget(self.delivery_browser, 2, 1)
        layout.addLayout(actions)
        self.hide()

    def _save_control(self):
        if self.task:
            self.host.franchise_tasks.control(self.task['id'], self.owner.currentText(), self.priority.currentIndex()+1)
            self.status.setText('Saved. Changes apply to future dispatches.')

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
            if row:
                self.owner.setCurrentText(row.get('mode', 'Owner'))
                self.priority.setCurrentIndex(row.get('priority', 2)-1)
                for index in (1, 2):
                    self.owner.model().item(index).setEnabled(row['account_id'].startswith('account-'))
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
        running = self.task['status'] == 'running' or queue['status'] == 'running'
        self.resume.setEnabled(not running)
        self.send.setEnabled(not running)
        self.stop.setVisible(self.task['status'] == 'running')
        plan = json.loads(self.task['plan'])
        external = plan['delivery'] == 'external'
        self.configure_delivery.setVisible(external and not plan.get('delivery_target'))
        self.configure_delivery.setEnabled(not running)
        self.delivery_browser.setVisible(external and self.task['phase'] == 'release' and bool(plan.get('delivery_target')))
        self.delivery_browser.setEnabled(not running)
        self.composer.editor.setPlaceholderText('Paste the actual public result URL or describe the delivery receipt; then Send.'
                                                if external and self.task['phase'] == 'release' else 'Instructions for this task')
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
        if running and queue.get('current_task') == ident:
            progress = self.host.task_runner.activity_snapshot(ident)
            if progress.get('progress') or progress.get('activity'):
                chunks.append(('Codex · ' + progress.get('stage','work').title(),
                               progress.get('progress') or progress.get('activity'), False))
        self.transcript.render_messages(chunks)

    def _delivery_browser(self):
        if self.task:
            self.open_delivery_browser.emit(self.task['account_id'], self.task['id'])

    def _configure_delivery(self):
        if not self.task:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Set delivery verification target')
        form = QFormLayout(dialog)
        mode = QComboBox()
        mode.addItem('Public result', 'public')
        mode.addItem('Shared account receipt', 'account')
        platform, domain, criteria = QLineEdit(), QLineEdit(), QPlainTextEdit()
        form.addRow('Evidence type', mode)
        form.addRow('Platform', platform)
        form.addRow('Exact domain', domain)
        form.addRow('Delivery acceptance criteria', criteria)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.host.franchise_tasks.set_delivery_target(
                    self.task['account_id'], self.task['id'],
                    dict(mode=mode.currentData(), platform=platform.text(), host=domain.text().strip().lower(),
                         criteria=criteria.toPlainText()))
                self.set_task(self.host.franchise_tasks.by_id(self.task['id']))
            except (OSError, ValueError, RuntimeError) as error:
                self.status.setText(str(error))

    def _resume(self):
        self._start(False)

    def _send(self):
        self._start(True)

    def _start(self, message):
        if not self.task:
            return
        try:
            self.host.task_runner.start(self.task['account_id'], independent=True, ident=self.task['id'],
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
            if self.task['status'] == 'running':
                self.owner.setCurrentText('Owner')
                self._save_control()
                self.host.task_runner.stop(self.task['account_id'], self.task['id'])
            self.refresh()
