"""The same persistent proposal conversation for every eligible parent."""
import sqlite3

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox, QTabBar,
                               QVBoxLayout, QWidget)

from .theme import primary, danger
from .attachment_composer import AttachmentComposer
from .chat_attachments import attachment_label
from .workspace import account_selection_id
from .model_picker import ModelPicker
from .chat_transcript import ChatTranscript
from .research import MAX_CREATION_ATTEMPTS


class CreationPanel(QWidget):
    manual = Signal(str, str)
    plan_requested = Signal()
    manage = Signal(str, str, str, str)

    def __init__(self, research, settings, share_context):
        super().__init__()
        self.research = research
        self.settings = settings
        self.share_context = share_context
        self.selection = None
        self.drafts = {}
        self.pending = None
        self._last_text = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QVBoxLayout()
        self.tabs = QTabBar()
        self.tabs.setExpanding(True)
        for name in ('Talk', 'Task', 'Project', 'Franchise'):
            self.tabs.addTab(name)
        row.addWidget(self.tabs)
        self.output = QLineEdit('deliverables/result.md')
        self.output.setToolTip('Expected local output file. Use the Work tab to start the worker.')
        row.addWidget(self.output)
        self.external = QCheckBox('Require verified external delivery')
        row.addWidget(self.external)
        self.tabs.currentChanged.connect(self._mode_changed)
        self.tabs.setAccessibleName('Creation type')
        self.output.hide()
        self.next_decision = QPushButton('Send instructions to manager')
        self.next_decision.setToolTip('Try “status report”, “pause task TITLE”, “prioritize project ID” or “queue project ID”. Other requests start a management review.')
        self.next_decision.clicked.connect(self._next)
        row.addWidget(self.next_decision)
        self.plan = QPushButton('Plan worker changes...')
        self.plan.clicked.connect(lambda: self.plan_requested.emit())
        row.addWidget(self.plan)
        layout.addLayout(row)
        settings_row = QGridLayout()
        initial = settings()
        self.days = QLineEdit(str(initial['days']))
        self.days.setAccessibleName('Maximum project days')
        self.budget = QLineEdit(str(initial['budget']))
        self.budget.setAccessibleName('Maximum cost CAD')
        settings_row.addWidget(QLabel('Maximum days'), 0, 0)
        settings_row.addWidget(self.days, 0, 1)
        settings_row.addWidget(QLabel('Max cost (CAD)'), 1, 0)
        settings_row.addWidget(self.budget, 1, 1)
        self.attempts = QSpinBox()
        self.attempts.setAccessibleName('Research attempts per batch')
        self.attempts.setRange(1, MAX_CREATION_ATTEMPTS)
        self.attempts.setValue(research.creation_attempts())
        self.attempts.setToolTip('Each attempt independently researches and verifies an opportunity. Continue a rejected batch to try more without discarding evidence.')
        self.attempts.valueChanged.connect(self._save_attempts)
        settings_row.addWidget(QLabel('Research attempts'), 2, 0)
        settings_row.addWidget(self.attempts, 2, 1)
        layout.addLayout(settings_row)
        self.transcript = ChatTranscript()
        self.transcript.setAccessibleName('Creation conversation')
        self.transcript.setReadOnly(True)
        self.transcript.setMinimumHeight(150)
        layout.addWidget(self.transcript, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.composer = AttachmentComposer()
        self.message = self.composer.editor
        self.message.setPlaceholderText('Describe an idea, or leave blank to discover opportunities.')
        self.message.setAccessibleName('Creation instructions')
        self.message.setMaximumHeight(110)
        layout.addWidget(self.composer)
        options = QHBoxLayout()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItem('Codex default', '')
        self.model.setAccessibleName('Creation model')
        self.effort = QComboBox()
        self.effort.setAccessibleName('Creation reasoning effort')
        for label, value in [('Default effort', ''), ('Low', 'low'), ('Medium', 'medium'),
                             ('High', 'high'), ('Extra high', 'xhigh')]:
            self.effort.addItem(label, value)
        options.addWidget(self.model, 1)
        options.addWidget(self.effort)
        self.model_picker = ModelPicker(self.model, self.effort, research.model_catalog)
        layout.addLayout(options)
        catalog_row = QHBoxLayout()
        catalog_row.addWidget(self.model_picker.status, 1)
        catalog_row.addStretch()
        catalog_row.addWidget(self.model_picker.retry)
        layout.addLayout(catalog_row)
        actions = QGridLayout()
        actions.setColumnStretch(0, 1)
        actions.setColumnStretch(1, 1)
        self.send = QPushButton('Send')
        primary(self.send)
        self.send.clicked.connect(self._send)
        self.approve = QPushButton('Approve & create')
        primary(self.approve)
        self.approve.clicked.connect(lambda: self._decide(True))
        self.full_report = QPushButton('Full research & plan')
        self.full_report.clicked.connect(self._show_full_report)
        self.revise = QPushButton('Revise')
        self.revise.clicked.connect(self._revise)
        self.reject = QPushButton('Reject proposal')
        danger(self.reject)
        self.reject.clicked.connect(lambda: self._decide(False))
        self.resume = QPushButton('Resume')
        self.resume.clicked.connect(self._resume_research)
        self.stop = QPushButton('Stop')
        self.stop.clicked.connect(lambda: self._control('stop'))
        for index, button in enumerate((self.send, self.approve, self.revise, self.reject,
                                        self.resume, self.stop)):
            actions.addWidget(button, index // 2, index % 2)
        self.direct = QPushButton('Create directly')
        self.direct.clicked.connect(self._manual)
        actions.addWidget(self.direct, 3, 0, 1, 2)
        actions.addWidget(self.full_report, 4, 0, 1, 2)
        layout.addLayout(actions)
        self.set_scope(None)

    def set_scope(self, selection, *, talk_only=False):
        if talk_only or selection != self.selection:
            self.tabs.setCurrentIndex(0)
        for i in range(1, 4):
            self.tabs.setTabVisible(i, not talk_only)
        if selection != self.selection:
            if self.selection:
                self.drafts[self.selection] = (self.message.toPlainText(), self.composer.entries())
            self.external.setChecked(False)
            self.output.setText('deliverables/result.md')
            self.selection = selection
            self.model_picker.set_scope(selection)
            self.pending = None
            self._last_text = None
            message, entries = self.drafts.get(selection, ('', []))
            self.message.setPlainText(message)
            self.composer.set_entries(entries)
            self.status.clear()
            self.transcript.clear()
        self.next_decision.setVisible(False)
        self.plan.hide()
        self.refresh()

    def refresh(self):
        self.model_picker.refresh()
        history = self.research.creation_history(self.selection) if self.selection else []
        latest = self.research.latest(self.selection) if history else None
        if latest and latest['id'] != history[-1]['id']:
            latest = None
        active = bool(latest and latest['status'] in {'queued', 'running'})
        self.pending = (latest['id'] if latest and latest['status'] == 'awaiting approval' else None)
        applying = bool(latest and latest['stage'] == 'apply' and latest['status'] in {'interrupted', 'failed'})
        self.send.setEnabled(bool(self.selection) and not active and not self.pending and not applying)
        self.tabs.setEnabled(self.send.isEnabled())
        self._mode_changed()
        self.next_decision.setEnabled(self.send.isEnabled())
        self.plan.setEnabled(self.send.isEnabled())
        self.approve.setVisible(bool(self.pending))
        self.reject.setVisible(bool(self.pending))
        self.revise.setVisible(bool(self.pending))
        exhausted = bool(latest and latest['stage'] == 'exhausted' and latest['status'] == 'needs review')
        self.report_id = self.pending or (latest['id'] if exhausted else None)
        self.full_report.setVisible(bool(self.report_id))
        self.resume.setText('Continue research' if exhausted else 'Resume')
        self.resume.setVisible(exhausted or bool(latest and latest['status'] in {'interrupted', 'failed'}))
        self.attempts.setEnabled(not active and not self.pending)
        self.stop.setVisible(active)
        chunks = []
        for turn in history:
            chunks.append(('You', (turn['message'] or 'Discover a suitable opportunity.') +
                           attachment_label(turn.get('attachment_names', [])), False))
            if turn['reply']:
                chunks.append(('Codex', turn['reply'], True))
            chunks.append((turn['status'].capitalize(), turn['detail'], False))
        if active and latest.get('progress'):
            chunks.append(('Codex activity', latest['progress'], False))
        self.transcript.render_messages(chunks)

    def mode(self):
        return ('none', 'task', 'project', 'franchise')[self.tabs.currentIndex()]

    def _manual(self):
        text = self.message.toPlainText().strip()
        if not text or self.composer.entries():
            self.status.setText('Enter a title on the first line, then optional instructions. Direct creation accepts text only.')
            return
        self.manual.emit(self.mode(), text)

    def _mode_changed(self, *_):
        if hasattr(self, 'message'):
            self.next_decision.setVisible(self.mode() == 'none' and bool(account_selection_id(self.selection)))
            self.plan.setVisible(not self.next_decision.isHidden())
            task = self.mode() == 'task'
            self.output.setVisible(task)
            self.external.setVisible(task and bool(account_selection_id(self.selection)))
            direct = self.mode() in ('franchise','project')
            self.direct.setVisible(direct)
            self.direct.setEnabled(self.send.isEnabled())
            self.direct.setText('Create ' + self.mode() + ' directly')
            self.send.setText('Create task' if task else 'Research first' if direct else 'Send')
            if task:
                self.message.setPlaceholderText('Describe one objective and what will count as done. First line becomes the title.')
                return
            self.message.setPlaceholderText('Ask a question or discuss an idea.' if self.mode() == 'none'
                                            else 'First line is the name. Add instructions below, or leave blank for research.')

    def _next(self):
        if self.composer.entries():
            self.status.setText('For manager instructions, use text and the reviewed franchise context.')
            return
        self.manage.emit(self.selection, self.message.toPlainText(), self.model.currentData() or '',
                         self.effort.currentData() or '')

    def _send(self):
        self._submit(self.message.toPlainText(), use_attachments=True)

    def _submit(self, instructions, *, use_attachments=False, mode=None):
        selection = self.selection
        attachments = self.composer.entries() if use_attachments else []
        if attachments and not instructions.strip():
            instructions = 'Review the attached materials and evaluate what to create.'
        if not selection or (self.mode() == 'none' and not instructions.strip() and not attachments):
            self.status.setText('Choose a workspace and enter a message for discussion.')
            return
        try:
            settings = self.settings()
            if self.mode() == 'task':
                if attachments:
                    raise ValueError('Share attachments directly with the worker after creating the task.')
                from .franchise_tasks import FranchiseTasks
                FranchiseTasks(self.research.coordinator).create(
                    selection, instructions, settings['days'], self.output.text().strip(),
                    external=self.external.isChecked())
                self.composer.clear()
                self.status.setText('Task created. Select it in the tree to start its worker.')
                return
            settings.update(model_choice=self.model.currentData() or "", effort=self.effort.currentData(),
                            creation_mode=mode or self.mode(), max_attempts=self.attempts.value())
            if account_selection_id(selection):
                reviewed = self.share_context(selection)
                if reviewed is None or self.selection != selection:
                    return
                settings['reviewed_evidence'] = reviewed
            if self.selection != selection:
                return
            if attachments:
                settings['attachments'] = attachments
            self.research.start_creation(selection, instructions=instructions, **settings)
            if use_attachments:
                self.composer.clear()
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))

    def _show_full_report(self):
        if not self.report_id or not self.selection:
            return
        try:
            report = self.research.full_proposal(self.selection,self.report_id)
            dialog = QDialog(self)
            dialog.setWindowTitle('Full independently reviewed proposal')
            dialog.resize(760,560)
            layout = QVBoxLayout(dialog)
            content = QPlainTextEdit(report)
            content.setReadOnly(True)
            layout.addWidget(content)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            dialog.exec()
        except (OSError,ValueError,sqlite3.Error) as error:
            self.status.setText(str(error))

    def _revise(self):
        instructions = self.message.toPlainText().strip()
        if not instructions and not self.composer.entries():
            self.status.setText('Describe the changes you want before revising.')
            return
        prior = self.research.latest(self.selection)
        import json
        mode = json.loads(prior['request']).get('creation_mode','auto') if prior else 'auto'
        self._decide(False)
        if self.pending is None:
            self._submit('Revise the previous proposal: ' + instructions, use_attachments=True, mode=mode)

    def _decide(self, approve):
        if not self.pending or not self.selection:
            return
        try:
            self.research.decide_creation(self.selection, self.pending, approve)
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))

    def _save_attempts(self, value):
        try:
            self.research.save_creation_attempts(value)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))

    def _resume_research(self):
        if self.resume.text() != 'Continue research':
            self._control('resume')
            return
        if not self.selection:
            return
        try:
            self.research.continue_creation(self.selection, additional_attempts=self.attempts.value())
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))

    def _control(self, action):
        if not self.selection:
            return
        try:
            getattr(self.research, action)(self.selection)
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
