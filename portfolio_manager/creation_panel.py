"""The same persistent proposal conversation for every eligible parent."""
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from .theme import primary, danger
from .chat_models import ChatModels
from .chat_input import AttachmentEdit, ChatAttachments
from .workspace import account_selection_id


class CreationPanel(QWidget):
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
        row = QHBoxLayout()
        row.addWidget(QLabel('Create with Codex'), 1)
        self.next_decision = QPushButton('Next Decision')
        self.next_decision.clicked.connect(self._next)
        row.addWidget(self.next_decision)
        layout.addLayout(row)
        self.transcript = QPlainTextEdit()
        self.transcript.setAccessibleName('Creation conversation')
        self.transcript.setReadOnly(True)
        self.transcript.setMinimumHeight(240)
        layout.addWidget(self.transcript, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.message = AttachmentEdit()
        self.message.setPlaceholderText('Describe an idea or ask what project or franchise is worth creating.')
        self.message.setAccessibleName('Creation instructions')
        self.message.setMaximumHeight(110)
        layout.addWidget(self.message)
        self.attachments = ChatAttachments(self.message)
        layout.addWidget(self.attachments)
        self.intent = QComboBox()
        self.intent.setAccessibleName('Creation intent')
        for label, value in [('Chat', 'chat'), ('Create Project', 'project'), ('Create Franchise', 'franchise')]:
            self.intent.addItem(label, value)
        self.intent.currentIndexChanged.connect(self._intent_changed)
        self.intent.setMaximumWidth(190)
        layout.addWidget(self.intent)
        self.models = ChatModels(research)
        self.model, self.effort = self.models.model, self.models.effort
        layout.addWidget(self.models)
        self._intent_changed()
        actions = QGridLayout()
        actions.setColumnStretch(0, 1)
        actions.setColumnStretch(1, 1)
        self.send = QPushButton('Send')
        primary(self.send)
        self.send.clicked.connect(self._send)
        self.approve = QPushButton('Approve & create')
        primary(self.approve)
        self.approve.clicked.connect(lambda: self._decide(True))
        self.revise = QPushButton('Revise')
        self.revise.clicked.connect(self._revise)
        self.reject = QPushButton('Reject proposal')
        danger(self.reject)
        self.reject.clicked.connect(lambda: self._decide(False))
        self.resume = QPushButton('Resume')
        self.resume.clicked.connect(lambda: self._control('resume'))
        self.stop = QPushButton('Stop')
        self.stop.clicked.connect(lambda: self._control('stop'))
        for index, button in enumerate((self.send, self.approve, self.revise, self.reject,
                                        self.resume, self.stop)):
            actions.addWidget(button, index // 2, index % 2)
        layout.addLayout(actions)
        self.set_scope(None)

    def set_scope(self, selection):
        if selection != self.selection:
            if self.selection:
                self.drafts[self.selection] = self.message.toPlainText()
            self.selection = selection
            self.pending = None
            self._last_text = None
            self.message.setPlainText(self.drafts.get(selection, ''))
            self.status.clear()
            self.transcript.clear()
        self.models.set_scope('create/' + selection if selection else None)
        self.attachments.set_scope(selection)
        self.next_decision.setVisible(bool(account_selection_id(selection)))
        self.refresh()

    def refresh(self):
        self.models.sync()
        history = self.research.creation_history(self.selection) if self.selection else []
        latest, self.pending = self.research.creation_state(self.selection) if history else (None, None)
        active = bool(latest and latest['status'] in {'queued', 'running'})
        applying = bool(latest and latest['stage'] == 'apply' and latest['status'] in {'interrupted', 'failed'})
        available = bool(self.selection) and not active and not applying
        self.send.setEnabled(available and (not self.pending or self.intent.currentData() == 'chat'))
        self.next_decision.setEnabled(available and not self.pending)
        for button in (self.approve, self.reject, self.revise):
            button.setVisible(bool(self.pending))
            button.setEnabled(not active and not applying)
        self.resume.setVisible(bool(latest and latest['status'] in {'interrupted', 'failed'}))
        self.stop.setVisible(active)
        self.attachments.set_saved([entry for turn in history for entry in turn.get('files', [])])
        chunks = []
        for turn in history:
            chunks.extend(('You\n' + turn['message'], 'Codex\n' + (turn['reply'] or 'Working…'),
                           turn['status'].capitalize() + ' · ' + turn['detail']))
        if active and latest.get('progress'):
            chunks.append('Codex activity\n' + latest['progress'])
        text = '\n\n'.join(chunks)
        if self._last_text != text:
            scroll = self.transcript.verticalScrollBar()
            old, at_end = scroll.value(), scroll.value() == scroll.maximum()
            self.transcript.setPlainText(text)
            scroll.setValue(scroll.maximum() if at_end else old)
            self._last_text = text

    def _intent_changed(self, *_):
        self.message.setPlaceholderText({
            'chat': 'Ask Codex a question or discuss an idea.',
            'project': 'Describe the project to research, verify and propose.',
            'franchise': 'Describe the ongoing franchise to research, verify and propose.'
        }[self.intent.currentData()])
        if hasattr(self, 'send'):
            self.refresh()

    def _next(self):
        self._submit('Analyze this franchise, review its work and alternatives, and recommend the best next '
                     'decision for sustainable growth. Propose child projects or franchises only when justified.', intent='decision')

    def _send(self):
        self._submit(self.message.toPlainText())

    def _submit(self, instructions, *, intent=None):
        selection = self.selection
        if not selection or (not instructions.strip() and not self.attachments.pending):
            self.status.setText('Enter your instructions first.')
            return
        try:
            settings = self.settings()
            settings.update(self.models.values())
            settings['intent'] = intent or self.intent.currentData()
            if self.attachments.pending:
                settings['attachments'] = list(self.attachments.pending)
            if account_selection_id(selection) and settings['intent'] != 'chat':
                reviewed = self.share_context(selection)
                if reviewed is None or self.selection != selection:
                    return
                settings['reviewed_evidence'] = reviewed
            if self.selection != selection:
                return
            self.research.start_creation(selection, instructions=instructions, **settings)
            self.attachments.clear()
            self.message.clear()
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))

    def _revise(self):
        instructions = self.message.toPlainText().strip()
        if not instructions:
            self.status.setText('Describe the changes you want before revising.')
            return
        history = self.research.creation_history(self.selection)
        proposal = next((turn for turn in history if turn['id'] == self.pending), {})
        intent = proposal.get('intent', 'auto')
        self._decide(False)
        if self.pending is None:
            self._submit('Revise the previous proposal: ' + instructions, intent=intent)

    def _decide(self, approve):
        if not self.pending or not self.selection:
            return
        try:
            self.research.decide_creation(self.selection, self.pending, approve)
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))

    def _control(self, action):
        if not self.selection:
            return
        try:
            getattr(self.research, action)(self.selection, creation=True)
            self.status.clear()
            self.refresh()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
