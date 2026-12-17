"""Manage any number of franchise inbox sources without exposing their credentials."""
import sqlite3

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (QDialog, QFormLayout, QHBoxLayout, QLabel, QComboBox,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QMessageBox)


class InboxDialog(QDialog):
    def __init__(self, parent, service, account, url=''):
        super().__init__(parent)
        self.service, self.account = service, account
        self.setWindowTitle('Inbox sources')
        self.resize(570, 520)
        layout = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.list = QComboBox()
        self.list.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.list.setAccessibleName('Connected sources')
        layout.addWidget(self.list)
        self.last = QLabel()
        self.last.setTextFormat(Qt.TextFormat.PlainText)
        self.last.setWordWrap(True)
        layout.addWidget(self.last)
        controls = QHBoxLayout()
        self.buttons = []
        for title, action in [('Check now','check'),('Pause','pause'),('Disconnect','remove')]:
            button = QPushButton(title)
            button.clicked.connect(lambda _, op=action: self.change(op))
            self.buttons.append(button)
            controls.addWidget(button)
        layout.addLayout(controls)
        form = self.form = QFormLayout()
        layout.addLayout(form)
        self.kind = QComboBox()
        self.kind.addItem('Website notifications', 'website')
        self.kind.addItem('Email (IMAP)', 'email')
        form.addRow('Source type',self.kind)
        self.fields = {}
        for key, title in [('label','Name'),('url','Notification page'),('selector','Row selector (optional)'),
                           ('host','IMAP server'),('username','Username'),('folder','Folder'),('password','App password')]:
            field = self.fields[key] = QLineEdit()
            field.setAccessibleName(title)
            form.addRow(title,field)
        self.fields['password'].setEchoMode(QLineEdit.EchoMode.Password)
        self.fields['url'].setPlaceholderText('https://example.com/notifications')
        self.fields['selector'].setPlaceholderText('Auto-detect rows or enter CSS, e.g. .alert-item')
        self.minutes = QSpinBox()
        self.minutes.setRange(1,1440)
        self.minutes.setSuffix(' min')
        form.addRow('Check every', self.minutes)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.save = QPushButton()
        self.save.clicked.connect(self.connect_source)
        layout.addWidget(self.save)
        close = QPushButton('Close')
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self.kind.currentIndexChanged.connect(self.show_type)
        self.list.currentIndexChanged.connect(self.select)
        self.reload()
        if url.startswith('https://') and '?' not in url and '#' not in url:
            self.fields['url'].setText(url)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1500)

    def reload(self, ident=None):
        with QSignalBlocker(self.list):
            self.list.clear()
            self.list.addItem('+ Add source', None)
            for row in self.service.list(self.account):
                self.list.addItem(row['label']+' · '+row['kind']+('' if row['enabled'] else ' · paused'), row)
                if row['id']==ident:
                    self.list.setCurrentIndex(self.list.count()-1)
        self.select()

    def select(self):
        row = self.list.currentData()
        self.status.clear()
        for button in self.buttons:
            button.setEnabled(bool(row))
        self.buttons[0].setEnabled(bool(row and row['enabled']))
        self.buttons[1].setText('Resume' if row and not row['enabled'] else 'Pause')
        self.kind.setEnabled(not row)
        if row:
            self.kind.setCurrentIndex(self.kind.findData(row['kind']))
        config = row['config'] if row else {}
        for key, field in self.fields.items():
            field.setReadOnly(bool(row) and key not in ('label','password'))
            field.setText(config.get(key,'INBOX' if key=='folder' else ''))
        self.fields['label'].setText(row['label'] if row else '')
        self.minutes.setValue(row['minutes'] if row else 15)
        self.save.setText('Update and enable' if row else 'Connect source')
        self.show_type()
        self.refresh()

    def show_type(self):
        web = self.kind.currentData()=='website'
        self.fields['password'].clear()
        for key in ('url','selector','host','username','folder','password'):
            self.form.setRowVisible(self.fields[key],web == (key in ('url','selector')))
        self.hint.setText('Connect a read-only notifications page. For private sites, sign in manually in Connections '
                          'and close the browser first. Opening a page may mark alerts seen on that site. '
                          'Disconnect and add again to change the page or selector.' if web else
                          'Use a dedicated mailbox folder. Enter the password here after a restart or disabling autonomy. '
                          'Passwords stay in memory only.')

    def refresh(self):
        enabled = self.service.scheduler.manager(self.account)['enabled']
        self.info.setText('Automatic inbox checks enabled while Portfolio Manager is running.' if enabled else
                          'Checks paused. Enable Autonomous manager in Current Status to check connected sources.')
        row = self.list.currentData()
        self.last.clear()
        if row:
            current = next((r for r in self.service.list(self.account) if r['id']==row['id']),None)
            if current:
                running = self.service.active.get(self.account)
                self.last.setText('Checking…' if running and running[0]==row['id'] else current['detail'])

    def connect_source(self):
        kind = self.kind.currentData()
        keys = ('url','selector') if kind=='website' else ('host','username','folder')
        values = {k:self.fields[k].text().strip() for k in keys}
        try:
            ident = self.service.connect(self.account, kind, self.fields['label'].text(),
                                         minutes=self.minutes.value(), password=self.fields['password'].text(), **values)
            self.reload(ident)
            self.status.setText('Connected. Choose + Add source to connect another.')
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error))
        finally:
            self.fields['password'].clear()

    def change(self, action):
        row = self.list.currentData()
        if not row:
            return
        if action=='remove' and QMessageBox.question(self,'Disconnect source',
                'Stop checks and remove this connection? Existing inbox items will be kept.') != QMessageBox.StandardButton.Yes:
            return
        if action=='pause' and not row['enabled']:
            action = 'resume'
        try:
            self.service.change(self.account,row['id'],action)
            self.reload(row['id'])
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error))
