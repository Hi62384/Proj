"""Account-local review of provider messages in Portfolio Manager."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)


class CommunicationsPanel(QWidget):
    analyze_excerpt = Signal(str, str)

    def __init__(self, inbox):
        super().__init__()
        self.inbox = inbox
        self.account = None
        self.last_status = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.check = QPushButton('Check communications')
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
        self.messages.currentIndexChanged.connect(self._preview)
        content.addWidget(self.messages)
        self.body = QPlainTextEdit()
        self.body.setReadOnly(True)
        self.body.setMaximumHeight(185)
        self.body.setAccessibleName('Selected message')
        content.addWidget(self.body)
        review = QHBoxLayout()
        self.mark_reviewed = QPushButton('Mark reviewed')
        self.mark_reviewed.clicked.connect(self._mark_reviewed)
        self.save_assignment = QPushButton('Save or update private assignment')
        self.save_assignment.clicked.connect(self._assignment)
        self.analyze = QPushButton('Analyze excerpt with Codex')
        self.analyze.clicked.connect(self._analyze)
        review.addWidget(self.mark_reviewed)
        review.addWidget(self.save_assignment)
        review.addWidget(self.analyze)
        content.addLayout(review)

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
                self.messages.addItem(('New · ' if not message['reviewed'] else '') + message['subject'], message)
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
        dialog = QDialog(self)
        dialog.setWindowTitle('Review excerpt before sending to Codex')
        layout = QVBoxLayout(dialog)
        label = QLabel('Remove personal or confidential information. Send only text you are allowed to share with Codex.')
        label.setWordWrap(True)
        layout.addWidget(label)
        editor = QPlainTextEdit(message['body'][:9000])
        editor.setAccessibleName('Approved communication excerpt')
        layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Send excerpt to Codex')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and account == self.account:
                excerpt = editor.toPlainText().strip()
                if excerpt:
                    self.analyze_excerpt.emit(account, excerpt)
        finally:
            dialog.deleteLater()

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
                self.inbox.save_assignment(account, message['id'], title.strip(), due.strip())
                self._reload()
            except (OSError, ValueError) as error:
                self.status.setText(str(error))
