"""Owner configuration and results for one account's recurring jobs."""
from datetime import datetime
import json
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QSpinBox)

from .account_scheduler import SCHEDULE_TYPES
from .social_checks import ENDPOINTS
from .finances import EFFORT, EVENTS, SUMMARY, format_amount


class ScheduleDialog(QDialog):
    def __init__(self, parent, scheduler, account):
        super().__init__(parent)
        self.scheduler, self.account = scheduler, account
        self.setWindowTitle('Scheduled reviews')
        self.resize(580, 480)
        layout = QFormLayout(self)
        account_record = scheduler.host.income_accounts.get(account)
        if account_record:
            title = QLabel(account_record['title'])
            title.setTextFormat(Qt.TextFormat.PlainText)
            layout.addRow(title)
        self.kind = QComboBox()
        configured, _ = scheduler.settings(account)
        for key, label in SCHEDULE_TYPES.items():
            # Older installations can still manage their original schedules.
            if key in ('mail','feed') and key not in configured:
                continue
            if key == 'content' and not scheduler.host.content_history.supports(account):
                continue
            self.kind.addItem(label, key)
        self.kind.currentIndexChanged.connect(self.refresh)
        layout.addRow('Scheduled action', self.kind)
        self.hours = QSpinBox()
        self.hours.setRange(1, 8760)
        self.hours.setSuffix(' hours')
        layout.addRow('Interval', self.hours)
        self.enabled = QCheckBox('Enable recurring runs')
        layout.addRow(self.enabled)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addRow(self.hint)
        self.authorize = QPushButton('Authorize mailbox for this session…')
        self.authorize.clicked.connect(self._authorize_mail)
        layout.addRow(self.authorize)
        actions = QHBoxLayout()
        for label, callback in (('Save schedule', self._save), ('Run now', self._run_now),
                                ('Refresh result', self.refresh)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        layout.addRow(actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addRow(self.status)
        self.report = QPlainTextEdit()
        self.report.setAccessibleName('Latest scheduled review result')
        self.report.setReadOnly(True)
        layout.addRow(self.report)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self.refresh()

    def refresh(self):
        kind = self.kind.currentData()
        schedules, recent = self.scheduler.settings(self.account)
        setting, result = schedules.get(kind, {}), recent.get(kind, {})
        self.hours.setValue(setting.get('hours', 168))
        self.enabled.setChecked(bool(setting.get('enabled')))
        self.authorize.setVisible(kind == 'mail' or kind in ENDPOINTS)
        self.authorize.setText('Authorize platform for this session…' if kind in ENDPOINTS else 'Authorize mailbox for this session…')
        self.hint.setText({
            'manager': 'Research next steps and generate verified task plans. Larger proposals still require approval.',
            'performance': 'Save a private snapshot of this account’s financial ledger.',
            'content': 'Save a private snapshot of the latest measured results and observed monetization status.',
            'research': 'Uses Codex for public research and independent review. Findings are saved for the owner.',
            'youtube': 'Use a YouTube read-only OAuth access token. Share statistics only via review.',
            'tiktok': 'Use an OAuth access token with user.info.stats. Share statistics only via review.',
            'feed': 'Reads events.json and events-*.json in the private folder from Connections. No external actions.',
            'mail': 'Checks the saved mailbox while Portfolio Manager runs. Authorize again after restarting the app.',
        }[kind])
        due = setting.get('next_due')
        status = ('Next run ' + datetime.fromtimestamp(due).strftime('%Y-%m-%d %H:%M') if due is not None
                  else 'Schedule disabled')
        if result:
            status += '\nLatest run · ' + result['status'] + ' · ' + result['detail']
        self.status.setText(status)
        report = result.get('report') or ''
        if report and kind == 'performance':
            report = self._financial_report(json.loads(report))
        if report and kind == 'content':
            from .content_dialog import performance_text
            report = performance_text(json.loads(report))
        self.report.setPlainText(report)

    @staticmethod
    def _financial_report(snapshot):
        lines = [snapshot['title']]
        for currency, metrics in snapshot['amounts'].items():
            lines.extend(('', currency))
            lines.extend(label + '  ' + format_amount(metrics.get(key, 0)) for key, label in SUMMARY.items())
        lines.extend(EVENTS[key] + '  ' + str(value) for key, value in snapshot['effort'].items() if key in EFFORT)
        usage = snapshot.get('measured_ai')
        if usage and usage['turns']:
            lines.extend(('', 'Managed Codex', f"Input tokens  {usage['input_tokens']:,}",
                          f"Output tokens  {usage['output_tokens']:,}"))
        return '\n'.join(lines) if len(lines) > 1 else lines[0] + '\nNo ledger entries yet.'

    def _save(self):
        try:
            self.scheduler.configure(self.account, self.kind.currentData(), hours=self.hours.value(),
                                     enabled=self.enabled.isChecked())
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
        else:
            self.refresh()

    def _run_now(self):
        try:
            self.scheduler.run_now(self.account, self.kind.currentData())
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
        else:
            self.refresh()

    def _authorize_mail(self):
        kind = self.kind.currentData()
        if kind in ENDPOINTS:
            token, accepted = QInputDialog.getText(self, SCHEDULE_TYPES[kind], 'Session access token',
                                                  QLineEdit.EchoMode.Password)
            if accepted:
                try:
                    self.scheduler.social.authorize(self.account,kind,token)
                    self.status.setText('Token held for this session. Enable the schedule and run a check to verify.')
                except ValueError as error:
                    self.status.setText(str(error))
            return
        password, accepted = QInputDialog.getText(self, 'Authorize mailbox for this session',
                                                 'IMAP password or app password', QLineEdit.EchoMode.Password)
        if accepted:
            try:
                self.scheduler.authorize_mail(self.account, password)
            except (ValueError, OSError, sqlite3.Error) as error:
                self.status.setText(str(error)[:400])
            else:
                self.status.setText('Mailbox authorized for this controller session.')
