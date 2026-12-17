"""Account-local review of provider messages in Portfolio Manager."""
import sqlite3

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)


class CommunicationsPanel(QWidget):
    analyze_excerpt = Signal(str, str)
    open_private_project = Signal(str)

    def __init__(self, inbox, private_projects):
        super().__init__()
        self.inbox = inbox
        self.private_projects = private_projects
        self.account = None
        self.last_status = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        actions = QVBoxLayout()
        layout.addLayout(actions)
        self.sources = QPushButton('Inbox sources...')
        actions.addWidget(self.sources)
        self.check = QPushButton('Check email once')
        self.check.clicked.connect(self._check)
        actions.addWidget(self.check)
        self.toggle = QPushButton('Review messages')
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._show_messages)
        actions.addWidget(self.toggle)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.content = QWidget()
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.content)
        self.content.hide()
        self.messages = QComboBox()
        self.messages.setAccessibleName('Messages for this account')
        # Long subject lines must not impose a minimum width on the workspace.
        self.messages.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.messages.setMinimumContentsLength(16)
        self.messages.currentIndexChanged.connect(self._preview)
        content.addWidget(self.messages)
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        self.body.setMaximumHeight(185)
        self.body.setAccessibleName('Selected message')
        content.addWidget(self.body)
        review = QGridLayout()
        self.mark_reviewed = QPushButton('Mark reviewed')
        self.mark_reviewed.clicked.connect(self._mark_reviewed)
        self.save_assignment = QPushButton('Save or update private assignment')
        self.save_assignment.clicked.connect(self._assignment)
        self.analyze = QPushButton('Analyze excerpt with Codex')
        self.analyze.clicked.connect(self._analyze)
        review.addWidget(self.mark_reviewed, 0, 0)
        review.addWidget(self.save_assignment, 1, 0)
        review.addWidget(self.analyze, 2, 0)
        content.addLayout(review)
        self.project = QPushButton('Open or create private project…')
        self.project.clicked.connect(self._private_project)
        content.addWidget(self.project)

    def set_account(self, account):
        if account == self.account:
            return
        self.account = account
        self.setVisible(account is not None)
        self.last_status = None
        self.status.clear()
        self.refresh()
        if self.toggle.isChecked():
            self._reload()

    def refresh(self):
        if not self.account:
            return
        status = self.inbox.status(self.account)
        if status == self.last_status:
            return
        self.last_status = status
        self.check.setEnabled(status[0] != 'running')
        self.status.setText(status[1])
        if self.toggle.isChecked():
            self._reload()

    def _reload(self):
        previous = self.messages.currentData()
        rows = self.inbox.messages(self.account) if self.account else []
        with QSignalBlocker(self.messages):
            self.messages.clear()
            for index, message in enumerate(rows):
                self.messages.addItem(('New · ' if not message['reviewed'] else '') + message['sender'][:75] + ' - ' + message['subject'], message)
                if previous and previous['id'] == message['id']:
                    self.messages.setCurrentIndex(index)
        self._preview()

    def _show_messages(self, visible):
        self.content.setVisible(visible)
        if visible:
            self._reload()

    def _preview(self):
        message = self.messages.currentData()
        self.mark_reviewed.setEnabled(bool(message and not message['reviewed']))
        self.save_assignment.setEnabled(bool(message))
        self.analyze.setEnabled(bool(message))
        self.project.setEnabled(bool(message and message['assignment'] and self.private_projects.available))
        if not message:
            self.body.clear()
            return
        lines = [message['sender'], message['message_date'], message['subject']]
        if message['assignment']:
            lines.append('Private assignment: ' + message['assignment'])
            if message['due_date']:
                lines.append('Due ' + message['due_date'])
        self.body.setPlainText('\n'.join(lines) + '\n\n' + (message['body'] or 'No plain-text preview.'))

    def _check(self):
        account = self.account
        if not account:
            return
        saved = self.inbox.mailbox(account)
        dialog = QDialog(self)
        dialog.setWindowTitle('Read an account mailbox')
        form = QFormLayout(dialog)
        host = QLineEdit(saved['host'])
        username = QLineEdit(saved['username'])
        folder = QLineEdit(saved['folder'])
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow('IMAP server', host)
        form.addRow('Username', username)
        form.addRow('Folder', folder)
        form.addRow('IMAP password or app password', password)
        info = QLabel('Use a dedicated folder for this account. The password is used for this check only.')
        info.setWordWrap(True)
        form.addRow(info)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and self.account == account:
                self.inbox.check(account, host.text().strip(), username.text().strip(), folder.text().strip(),
                                 password.text())
                self.refresh()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
        finally:
            password.clear()
            dialog.deleteLater()

    def _mark_reviewed(self):
        message = self.messages.currentData()
        if message and self.account:
            self.inbox.review(self.account, message['id'])
            self._reload()

    def _analyze(self):
        message = self.messages.currentData()
        account = self.account
        if not message or not account:
            return
        from .excerpt_dialog import review_excerpt

        excerpt = review_excerpt(self, message['body'], accessible_name='Approved communication excerpt')
        if excerpt and account == self.account:
            self.analyze_excerpt.emit(account, excerpt)

    def _assignment(self):
        message = self.messages.currentData()
        account = self.account
        if not message or not account:
            return
        title, accepted = QInputDialog.getText(self, 'Private assignment', 'Title:',
                                               text=message['assignment'] or message['subject'])
        if not accepted or account != self.account:
            return
        due, accepted = QInputDialog.getText(self, 'Private assignment', 'Due date (YYYY-MM-DD, optional):',
                                             text=message['due_date'] or '')
        if accepted and account == self.account:
            try:
                self.inbox.save_assignment(account, message['id'], title.strip(), due.strip(),
                                           create_project=self.private_projects.available)
                self._reload()
                self.status.setText('Assignment saved. Its private project is ready; later changes require review.'
                                    if self.private_projects.available else 'Assignment saved.')
            except (OSError, ValueError) as error:
                self.status.setText(str(error))

    def _private_project(self):
        message, account = self.messages.currentData(), self.account
        if not message or not account:
            return
        try:
            source = self.private_projects.proposal(account, message['id'])
            ident = source['project_id']
            if ident is None:
                title, accepted = QInputDialog.getText(self, 'Create private account project',
                    'Review the title for this local project. The assignment stays in private storage.',
                    text=source['title'])
                if not accepted or account != self.account:
                    return
                ident = self.private_projects.create(account, source['thread_key'],
                                                     expected=source['version'], title=title)
            self.open_private_project.emit(ident)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error))
