"""Franchise-local controls. Saving a schedule and enabling autonomy are separate decisions."""
import sqlite3

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget, QComboBox, QDialog, QFormLayout)


class ManagerPanel(QWidget):
    publishing = Signal(str)

    def __init__(self, scheduler, schedules, limits):
        super().__init__()
        self.limits = limits
        self.scheduler = scheduler
        self.account = None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.enabled = QCheckBox('Autonomous manager')
        self.enabled.clicked.connect(self.toggle)
        layout.addWidget(self.enabled)
        review = QPushButton('Schedules…')
        review.clicked.connect(schedules)
        row.addWidget(review)
        queue = QPushButton('Project queue…')
        queue.clicked.connect(self.projects)
        row.addWidget(queue)
        layout.addLayout(row)
        publish = QPushButton('Publishing queue...')
        publish.clicked.connect(lambda: self.publishing.emit(self.account))
        layout.addWidget(publish)
        pause = QPushButton('Pause manager and workers')
        pause.clicked.connect(self.pause)
        layout.addWidget(pause)
        self.dispatch = QCheckBox('Auto-start managed work')
        self.dispatch.setToolTip('Starts queued projects and manager-controlled tasks (external delivery pauses for review) when autonomy is on.')
        layout.addWidget(self.dispatch)
        self.adopt = QCheckBox('Queue new approved proposals')
        self.adopt.setToolTip('Queue new projects approved here and follow verified phases, including release and marketing. External approval gates remain in force.')
        layout.addWidget(self.adopt)
        hint = QLabel('Manager instructions and reviewed strategy guide managed workers and public research in Codex. Review before enabling.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.instructions = QPlainTextEdit()
        self.instructions.setPlaceholderText('Standing instructions for public research. Keep private details out.')
        self.instructions.setMaximumHeight(85)
        layout.addWidget(self.instructions)
        save = QPushButton('Save preferences')
        save.clicked.connect(self.save)
        layout.addWidget(save)
        self.info = QLabel()
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.hide()

    def pause(self):
        try:
            self.scheduler.pause_franchise(self.account)
            self.info.setText('Stop requested for this manager, its tasks and its public project workers.')
        except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
            self.info.setText(str(error))
        self.enabled.setChecked(bool(self.scheduler.manager(self.account)['enabled']))

    def projects(self):
        account = self.account
        try:
            projects = self.scheduler.projects(account)
            dialog = QDialog(self)
            dialog.setWindowTitle('Project queue')
            layout = QFormLayout(dialog)
            choice = QComboBox()
            for ident, row in projects.items():
                choice.addItem(row['title'], ident)
            layout.addRow('Project', choice)
            priority = QComboBox()
            priority.addItems(['High', 'Normal', 'Low'])
            priority.setCurrentIndex(1)
            layout.addRow('Priority', priority)
            follow = QCheckBox('Continue after verified phase changes')
            layout.addRow(follow)
            warning = QLabel('Following phases may start release and marketing workers. Existing approval requirements apply.')
            warning.setWordWrap(True)
            layout.addRow(warning)
            status = QLabel()
            status.setTextFormat(Qt.TextFormat.PlainText)
            status.setWordWrap(True)
            layout.addRow(status)
            def update():
                item = self.scheduler.project_queue(account).get(choice.currentData())
                follow.setChecked(bool(item and item['follow']))
                status.setText(item['state'] + ' · ' + item['detail'] if item else 'Owner controlled')
                priority.setCurrentIndex(item['priority'] - 1 if item else 1)
            def change(queue):
                try:
                    if queue:
                        self.scheduler.queue_project(account, choice.currentData(), priority.currentIndex()+1,
                                                     *self.limits(), follow=follow.isChecked())
                    else:
                        self.scheduler.dequeue(choice.currentData())
                    update()
                except (ValueError, OSError, sqlite3.Error) as exc:
                    status.setText(str(exc))
            choice.currentIndexChanged.connect(update)
            for title, add in [('Queue project', True), ('Remove from queue', False)]:
                button = QPushButton(title)
                button.setEnabled(bool(projects))
                button.clicked.connect(lambda checked=False, add=add: change(add))
                layout.addRow(button)
            layout.addRow(QLabel('Requires autonomy and dispatch. Removing a queued item leaves active workers running.'))
            update()
            dialog.exec()
        except (ValueError, OSError, sqlite3.Error) as error:
            self.info.setText(str(error))

    def select(self, account):
        self.setVisible(bool(account))
        if self.account == account:
            return
        self.account = account
        if account:
            settings = self.scheduler.manager(account)
            self.enabled.setChecked(bool(settings['enabled']))
            self.dispatch.setChecked(bool(settings['dispatch']))
            self.adopt.setChecked(bool(settings.get('adopt')))
            profile = self.scheduler.host.income_accounts.get(account)
            self.instructions.setPlainText(settings['instructions'] if 'account_id' in settings
                                           else (profile or {}).get('purpose', '')[:4000])
            self.describe()

    def describe(self):
        self.info.setText('Manager on. Scheduled reviews may create verified tasks. Check Schedules for results.'
                          if self.enabled.isChecked() else
                          'Manager off. No scheduled checks or automatic dispatch. Existing workers run independently.')

    def toggle(self, enabled):
        try:
            if enabled:
                schedules, _ = self.scheduler.settings(self.account)
                if 'manager' not in schedules:
                    self.scheduler.configure(self.account, 'manager', hours=24, enabled=True)
            self.save(first=enabled)
        except (ValueError, sqlite3.Error) as error:
            self.enabled.setChecked(False)
            self.info.setText(str(error))

    def save(self, *, first=False):
        try:
            enabled = self.enabled.isChecked()
            if first and self.scheduler.settings(self.account)[0]['manager']['enabled']:
                first = not self.scheduler.manager(self.account)['enabled']
            else:
                first = False
            if not enabled and len(self.instructions.toPlainText()) > 4000:
                self.instructions.setPlainText(self.scheduler.manager(self.account)['instructions'])
            self.scheduler.set_manager(self.account, enabled, dispatch=self.dispatch.isChecked(),
                                       instructions=self.instructions.toPlainText(), adopt=self.adopt.isChecked())
            if first:
                self.scheduler.run_now(self.account, 'manager')
            self.describe()
        except (ValueError, sqlite3.Error) as error:
            self.enabled.setChecked(bool(self.scheduler.manager(self.account)['enabled']))
            self.info.setText(str(error))


def notifications(window):
    from PySide6.QtWidgets import QListWidget
    dialog = QDialog(window)
    dialog.setWindowTitle('Notifications')
    dialog.resize(650, 440)
    layout = QVBoxLayout(dialog)
    items = QListWidget()
    items.setWordWrap(True)
    items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    layout.addWidget(items)
    rows = window.host.schedules.notifications()
    for row in rows:
        title = row['franchise'] or 'Task'
        kind = 'Completed' if row['kind']=='absorbed' else row['kind']
        items.addItem(f"{title} · {kind} · {row['stamp']}\n{row['detail']}")
    if not rows:
        items.addItem('No recent events.')
    button = QPushButton('Open item')
    button.setEnabled(bool(rows))
    layout.addWidget(button)
    items.setCurrentRow(0)

    def jump():
        if not rows or items.currentRow() < 0:
            return
        row = rows[items.currentRow()]
        if row['task'] and row['kind'] != 'absorbed':
            selection = 'franchise-task:' + row['task']
        elif row['account']:
            selection = row['account'].replace('-', ':', 1)
        else:
            folder = window.host.franchise_tasks.folder(row['account_id'], row['task'])
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            return
        dialog.accept()
        if window.select(selection):
            if row['kind'] == 'Inbox':
                window._open_detail_tab('communications')
            elif row['kind'] == 'manager':
                latest = window.host.research.latest(selection)
                if latest and latest['status'] == 'awaiting approval':
                    window._open_detail_tab('create')

    button.clicked.connect(jump)
    items.itemActivated.connect(jump)
    dialog.exec()
