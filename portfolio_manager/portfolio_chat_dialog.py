"""Non-modal portfolio chat with a separate review step for proposed actions."""
import json
import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel,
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
        from .tracker_bridge import HOME
        self.devtools = QLabel('DevTools available' if (HOME / 'portfolio.py').is_file() else 'DevTools unavailable')
        self.devtools.setToolTip('Task Tracker shared DevTools for scoped file work. Used operations appear below each reply.')
        tools.addWidget(self.devtools)
        self.updates = getattr(self.host, 'program_updates', None)
        if self.updates:
            self.watch = QCheckBox('Watch local edits')
            self.watch.setToolTip('Also reload Python changes from other editors in this trusted checkout. '
                                  'Approved chat changes always reload automatically.')
            self.watch.clicked.connect(self._watch_edits)
            tools.addWidget(self.watch)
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

    def _watch_edits(self, enabled):
        try:
            self.updates.watch_edits(enabled)
        except OSError as error:
            QMessageBox.warning(self, 'Local edits', str(error))
        self.watch.setChecked(self.updates.watch.isActive())

    def open_portfolio(self):
        if self.updates:
            self.watch.setChecked(self.updates.watch.isActive())
        service = self.host.conversations
        if service.scope(GLOBAL) != GLOBAL:
            QMessageBox.warning(self, 'Portfolio chat', 'Private controller storage is required.')
            return
        if not service.list(GLOBAL):
            service.create(GLOBAL, 'Management', 'Portfolio chat')
        self.host.research.model_catalog.refresh()
        self.panel.set_selection(GLOBAL)
        if getattr(self, 'prior', None):
            self.panel._reload(self.prior)
            self.prior = None
        self.panel.model_options.show()
        self.panel.message.setPlaceholderText('Brainstorm, manage projects or ask for a change to Portfolio Manager...')
        self.heading.setText('Portfolio chat  ·  Codex can inspect app source and propose edits. Review changes before installation.')
        self.back.hide()
        self.review.show()
        self.devtools.show()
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
            notice = QLabel('Codex can search and read Portfolio Manager source files, tests and documentation. '
                            'Program edits require separate confirmation. Hosted Codex will see this index, your message, attachments and this chat’s history. '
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
            if request['op'] == 'note':
                self.action.setText('Review research note')
                self.action.setProperty('turn', turn['id'])
                return
            if request['op'] == 'program':
                count = len(request['changes'])
                self.action.setText(f"Review program changes ({count} file{'s' if count != 1 else ''})")
                self.action.setProperty('turn', turn['id'])
                return
            self.action.setText('Review  ·  ' + LABELS[request['op']] + '  ·  ' + request['row']['title'][:52])
            self.action.setProperty('turn', turn['id'])

    def _approve(self, detail, *, program=False):
        dialog = QDialog(self)
        dialog.setWindowTitle('Review portfolio action')
        dialog.resize(*((950, 720) if program else (640, 420)))
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(detail)
        text.setReadOnly(True)
        if program:
            from PySide6.QtGui import QFontDatabase
            text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
            text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton('Apply program changes' if program else 'Confirm action', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec()
        dialog.deleteLater()
        return bool(accepted)

    def _program_review(self, turn, changes):
        from .program_source import review, install
        from .portfolio_chat import claim_review
        from .research import _stopped
        reload_app = getattr(self.host, 'reload_program', None)
        _, diff = review(self.host.repo, changes, self.host.coordinator)
        effect = ('The app will reopen automatically when idle.' if reload_app else
                  'This host requires a manual restart. Use standalone Portfolio Manager for automatic updates.')
        detail = ('These changes will run locally with your Windows permissions.\n'
                  'Python syntax checked. Review the code before applying.\n' + effect + '\n\n' + diff)
        if not self._approve(detail, program=True):
            return
        if _stopped(self.host.coordinator):
            raise ValueError('Resume Portfolio Manager before installing changes.')
        claim_review(self.host, turn)
        try:
            backup = install(self.host, turn, changes)
        except ERRORS:
            receipt(self.host, turn, 'Installation failed. Check local files before retrying.')
            raise
        receipt(self.host, turn, 'Applied program changes to ' + ', '.join(changes) + '. ' + effect)
        self.panel.status.setText('Original files saved in ' + str(backup))
        if reload_app:
            reload_app()

    def confirm(self):
        turn = self.panel.latest_turn
        if not turn or self.action.property('turn') != turn['id'] or turn['outcome']:
            self.refresh()
            return
        request = json.loads(turn['proposal'])
        if request['op'] == 'note':
            from .portfolio_chat import claim_review
            try:
                if self._approve('Save this private research note?\n' + json.dumps(request['note'], ensure_ascii=False, indent=2)):
                    claim_review(self.host, turn)
                    self.host.research.library.save('.', **request['note'])
                    receipt(self.host, turn, 'Saved a private research note.')
            except ERRORS as error:
                QMessageBox.warning(self, 'Research note', str(error))
            self.refresh()
            return
        if request['op'] == 'program':
            try:
                self._program_review(turn, request['changes'])
            except ERRORS as error:
                QMessageBox.warning(self, 'Program changes', str(error))
            self.refresh()
            return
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
                self.devtools.hide()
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
