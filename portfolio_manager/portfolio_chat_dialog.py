"""Non-modal portfolio chat with a separate review step for proposed actions."""
import json
import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel,
                               QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout)

from .conversation_panel import ConversationPanel
from .conversations import GLOBAL
from .portfolio_chat import LABELS, apply_reviewed, inventory, manager_plan, receipt, shared

ERRORS = (ValueError, RuntimeError, OSError, sqlite3.Error)


class PortfolioPanel(ConversationPanel):
    def _create(self):
        if self.scope != GLOBAL:
            return super()._create()
        name, ok = QInputDialog.getText(self, 'Portfolio chat', 'Conversation name')
        if ok and name.strip():
            try:
                self._reload(self.conversations.create(GLOBAL, 'Management', name))
            except ERRORS as error:
                self.status.setText(str(error))


class PortfolioDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.host = window.host
        self.setWindowTitle('Portfolio chat')
        self.resize(870, 760)
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        self.heading = QLabel()
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        tools.addWidget(self.heading, 1)
        self.review = QPushButton('View shared context')
        self.review.clicked.connect(lambda: self.snapshot(preview=True))
        tools.addWidget(self.review)
        self.back = QPushButton('Back to portfolio chat')
        self.back.clicked.connect(self.open_portfolio)
        tools.addWidget(self.back)
        layout.addLayout(tools)
        self.panel = PortfolioPanel(self.host.conversations, self.host.research.model_catalog)
        self.panel.portfolio_snapshot = self.snapshot
        self.panel.toggle.setChecked(True)
        self.panel.toggle.hide()
        layout.addWidget(self.panel, 1)
        self.action = QPushButton()
        self.action.clicked.connect(self.confirm)
        layout.addWidget(self.action)
        self.approved = None
        self.timer = QTimer(self)
        self.timer.setInterval(700)
        self.timer.timeout.connect(self.refresh)

    def open_portfolio(self):
        service = self.host.conversations
        if service.scope(GLOBAL) != GLOBAL:
            QMessageBox.warning(self, 'Portfolio chat', 'Private controller storage is required.')
            return
        if not service.list(GLOBAL):
            service.create(GLOBAL, 'Management', 'Portfolio chat')
        self.panel.set_selection(GLOBAL)
        if getattr(self, 'prior', None):
            self.panel._reload(self.prior)
            self.prior = None
        self.panel.model_options.show()
        self.panel.message.setPlaceholderText('Brainstorm ideas, ask what’s due, open a chat or enable a franchise manager…')
        self.heading.setText('Portfolio chat  ·  Hosted Codex receives a reviewed index including private titles and statuses.')
        self.back.hide()
        self.review.show()
        self.refresh()
        self.show()
        self.raise_()
        self.activateWindow()
        self.panel.message.setFocus()

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        self.approved = None
        super().hideEvent(event)

    def snapshot(self, preview=False):
        try:
            rows = inventory(self.host)
        except ERRORS as error:
            if not preview:
                raise ValueError(str(error)) from error
            self.panel.status.setText(str(error))
            return
        data = shared(rows)
        if preview or data != self.approved:
            dialog = QDialog(self)
            dialog.setWindowTitle('Portfolio context')
            dialog.resize(760, 560)
            layout = QVBoxLayout(dialog)
            notice = QLabel('Hosted Codex will see this index, your message, attachments and this chat’s history. '
                            'Review private names before sharing. Approval lasts until the index changes or you close this window.')
            notice.setWordWrap(True)
            layout.addWidget(notice)
            view = QPlainTextEdit(json.dumps(data, indent=2, ensure_ascii=False))
            view.setReadOnly(True)
            layout.addWidget(view)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            accept = buttons.addButton('Allow this index' if preview else 'Share and send', QDialogButtonBox.ButtonRole.AcceptRole)
            accept.setDefault(False)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            ok = dialog.exec()
            dialog.deleteLater()
            if ok:
                self.approved = data
            elif not preview:
                raise ValueError('Message kept as a draft.')
        return rows

    def refresh(self):
        self.panel.refresh()
        turn = getattr(self.panel, 'latest_turn', None)
        pending = self.panel.scope == GLOBAL and turn and turn['proposal'] and not turn['outcome']
        self.action.setVisible(bool(pending))
        if pending:
            request = json.loads(turn['proposal'])
            self.action.setText('Review  ·  ' + LABELS[request['op']] + '  ·  ' + request['row']['title'][:52])
            self.action.setProperty('turn', turn['id'])

    def _approve(self, detail):
        dialog = QDialog(self)
        dialog.setWindowTitle('Review portfolio action')
        dialog.resize(640, 420)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(detail)
        text.setReadOnly(True)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton('Confirm action', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec()
        dialog.deleteLater()
        return bool(accepted)

    def confirm(self):
        turn = self.panel.latest_turn
        if not turn or self.action.property('turn') != turn['id'] or turn['outcome']:
            self.refresh()
            return
        request = json.loads(turn['proposal'])
        row, op = request['row'], request['op']
        label = LABELS[op] + ' — ' + row['title']
        detail = f"{label}\n{row['kind']} · {row['id']}\nParent · {row.get('parent', '—')}"
        plan = limits = None
        try:
            if op in ('enable', 'disable'):
                plan = manager_plan(self.host, row['id'])
                if op == 'enable':
                    detail += ('\n\nStarts enabled inbox checks and schedules. A manager review runs now and daily '
                               'unless a saved schedule specifies otherwise. Verified tasks may be created.\n'
                               + json.dumps(plan, ensure_ascii=False, indent=2))
                else:
                    detail += '\n\nStops manager checks. Independent workers continue.'
            talk = op == 'research_chat' and row['kind'] in ('task', 'subniche', 'category')
            if talk:
                detail += '\nContinue in Talk with existing discussion history and record context.'
            if op == 'research' or talk:
                limits = dict(budget=self.window.research_budget.text().strip(), days=int(self.window.project_days.text()))
                detail += f"\nResearch · CAD {limits['budget']} planning ceiling · {limits['days']} days"
            if op in ('message', 'research_chat', 'research'):
                if row['kind'] == 'task':
                    detail += '\nTask discussion includes the task description, due date and phase.'
                elif row['kind'] == 'franchise':
                    detail += '\nIncludes franchise context for this workflow.'
                elif row.get('context') == 'messages only':
                    detail += '\nOnly supplied messages and conversation history are shared.'
                elif row.get('context') == 'public record':
                    detail += '\nIncludes the public project record.'
            if request['text']:
                detail += '\n\nSend to hosted Codex for this record\n' + request['text']
            if not self._approve(detail):
                return
            thread = apply_reviewed(self.host, turn, plan=plan, limits=limits)
            if thread:
                self.prior = self.panel.threads.currentData()
                self.panel.set_selection(row['selection'])
                self.panel._reload(thread)
                self.heading.setText('Record chat  ·  ' + row['title'] + '  ·  Planning only')
                self.back.show()
                self.review.hide()
            elif op in ('enable', 'disable'):
                manager = self.window.manager_panel
                if manager.account == row['id']:
                    manager.enabled.setChecked(op == 'enable')
                    manager.describe()
            else:
                self.window._change_view('projects')
                if not self.window.select(row['selection']):
                    raise ValueError('Could not display the record. Check its current status.')
                if op == 'chat' or talk:
                    self.window._open_detail_tab('create')
                    self.window.creation_panel.tabs.setCurrentIndex(0)
                elif op == 'research':
                    self.window._open_detail_tab('research' if row['kind'] == 'project' else 'create')
                self.hide()
            receipt(self.host, turn, 'Accepted · ' + label)
        except ERRORS as error:
            QMessageBox.warning(self, 'Portfolio action', str(error))
        self.refresh()
