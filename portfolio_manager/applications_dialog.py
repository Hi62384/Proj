"""Owner-managed application records for a remote job-search account."""
import sqlite3

from PySide6.QtCore import Qt, QSignalBlocker, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .applications import EVIDENCE, STAGES, TRANSITIONS
from .excerpt_dialog import review_excerpt


class ApplicationsDialog(QDialog):
    draft_requested = Signal(str)
    research_requested = Signal()
    employment_selected = Signal(str)

    def __init__(self, parent, service, account):
        super().__init__(parent)
        self.service, self.account = service, account
        self.entry = None
        self.setWindowTitle('Remote job applications')
        self.resize(690, 530)
        layout = QVBoxLayout(self)
        opening_actions = QHBoxLayout()
        layout.addLayout(opening_actions)
        self._button(opening_actions, 'Find openings with Codex…', lambda: self.research_requested.emit())
        self._button(opening_actions, 'Add opening…', self._add)
        self._button(opening_actions, 'Refresh', self._reload)
        opening_actions.addStretch(1)
        self.choice = QComboBox()
        self.choice.setAccessibleName('Job opening')
        self.choice.setMinimumContentsLength(18)
        self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.currentIndexChanged.connect(self._selected)
        layout.addWidget(self.choice)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Job evidence and application history')
        layout.addWidget(self.preview, 1)
        evidence_actions = QHBoxLayout()
        layout.addLayout(evidence_actions)
        self.verify = self._button(evidence_actions, 'Review verification…', self._verify)
        self.draft = self._button(evidence_actions, 'Draft with Codex…', self._draft)
        self.page = self._button(evidence_actions, 'Open application page', self._open_page)
        self.files = self._button(evidence_actions, 'Private files', self._open_files)
        workflow = QHBoxLayout()
        layout.addLayout(workflow)
        self.stage = QComboBox()
        self.stage.setAccessibleName('Next application status')
        workflow.addWidget(self.stage, 1)
        self.move = self._button(workflow, 'Record status…', self._move)
        self.employment = self._button(workflow, 'Create employment account…', self._employment)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self._reload()

    @staticmethod
    def _button(layout, label, handler):
        button = QPushButton(label)
        button.clicked.connect(handler)
        layout.addWidget(button)
        return button

    def _reload(self, selected=None):
        if isinstance(selected, bool) or selected is None:
            selected = self.choice.currentData()
        try:
            rows = self.service.list(self.account)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            rows = []
        with QSignalBlocker(self.choice):
            self.choice.clear()
            for row in rows:
                self.choice.addItem(f"{row['title']} · {row['employer']} · {STAGES[row['stage']]}", row['id'])
            if selected:
                self.choice.setCurrentIndex(max(0, self.choice.findData(selected)))
        self._selected()

    def _selected(self):
        ident = self.choice.currentData()
        try:
            self.entry = self.service.get(self.account, ident) if ident else None
        except (OSError, ValueError, sqlite3.Error) as error:
            self.entry = None
            self.status.setText(str(error)[:400])
        row = self.entry
        stage = row['stage'] if row else ''
        self.stage.clear()
        for next_stage in TRANSITIONS.get(stage, ()):
            self.stage.addItem(STAGES[next_stage], next_stage)
        self.verify.setEnabled(stage in {'discovered', 'verified', 'prepared'})
        self.draft.setEnabled(stage in {'verified', 'prepared'})
        self.page.setEnabled(bool(row))
        self.files.setEnabled(bool(row))
        self.move.setEnabled(self.stage.count() > 0)
        self.employment.setVisible(stage == 'accepted')
        if not row:
            self.preview.setPlainText('Add an opening to start tracking its evidence and application status.')
            return
        self.employment.setText('Open employment account' if row['employment_account'] else 'Create employment account…')
        text = [row['title'] + ' · ' + row['employer'], row['direct_url'], STAGES[stage], '']
        text.extend(label + ': ' + row['evidence'][key] for key, label in EVIDENCE.items() if key in row['evidence'])
        text.extend(('', 'Status history'))
        text.extend(f"{event['occurred']} · {STAGES[event['stage']]} · {event['detail']}" for event in row['history'])
        self.preview.setPlainText('\n'.join(text))

    def _edit(self, title, fields, save, *, evidence=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(550, 470 if evidence else 270)
        layout = QVBoxLayout(dialog)
        content = QWidget()
        form = QFormLayout(content)
        if evidence:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(content)
            layout.addWidget(scroll, 1)
        else:
            layout.addWidget(content)
        editors = []
        for label, initial, multiline in fields:
            field = QPlainTextEdit(initial) if multiline else QLineEdit(initial)
            if multiline:
                field.setMaximumHeight(80)
            form.addRow(label, field)
            editors.append(field)
        confirmed = QCheckBox('I checked the employer, current opening, and application route.') if evidence else None
        if confirmed is not None:
            form.addRow(confirmed)
        error = QLabel()
        error.setTextFormat(Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        layout.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        result = []

        def apply():
            values = [field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text() for field in editors]
            try:
                result.append(save(values, confirmed.isChecked() if confirmed is not None else False))
            except (OSError, ValueError, sqlite3.Error) as exc:
                error.setText(str(exc)[:400])
                return
            dialog.accept()

        buttons.accepted.connect(apply)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                return True, result[0]
            return False, None
        finally:
            buttons.accepted.disconnect(apply)
            dialog.deleteLater()

    def _add(self):
        fields = [('Employer', '', False), ('Job title', '', False), ('Direct application URL', '', False)]
        saved, ident = self._edit('Add job opening', fields, lambda values, _: self.service.add(self.account, *values))
        if saved:
            self._reload(ident)

    def _verify(self):
        row = self.entry
        fields = [(label, row['evidence'].get(key, ''), True) for key, label in EVIDENCE.items()]
        saved, _ = self._edit('Review opening evidence', fields, lambda values, confirmed: self.service.verify(
            self.account, row['id'], revision=row['revision'], evidence=dict(zip(EVIDENCE, values)), confirmed=confirmed),
            evidence=True)
        if saved:
            self._reload(row['id'])

    def _move(self):
        row, stage = self.entry, self.stage.currentData()
        if row and stage:
            saved, _ = self._edit('Record ' + STAGES[stage], [('Observed update', '', True)], lambda values, _: (
                self.service.move(self.account, row['id'], revision=row['revision'], stage=stage, detail=values[0])))
            if saved:
                self._reload(row['id'])

    def _employment(self):
        row = self.entry
        if row['employment_account']:
            self.employment_selected.emit(row['employment_account'])
            return
        fields = [('Employment account name', row['employer'] + ' · ' + row['title'], False),
                  ('Accepted responsibilities', '', True)]
        saved, account = self._edit('Create employment account', fields, lambda values, _: (
            self.service.create_employment(self.account, row['id'], revision=row['revision'],
                                           title=values[0], purpose=values[1])))
        if saved:
            self.employment_selected.emit(account)

    def _draft(self):
        row = self.entry
        preview = f"{row['title']} at {row['employer']}\n" + '\n'.join(
            EVIDENCE[key] + ': ' + row['evidence'][key]
            for key in ('qualifications', 'responsibilities', 'ai_policy'))
        excerpt = review_excerpt(self, preview + '\n\nExperience and qualifications I can share:\n',
                                 accessible_name='Reviewed application drafting facts')
        if excerpt:
            self.draft_requested.emit(excerpt)

    def _open_page(self):
        if self.entry and not QDesktopServices.openUrl(QUrl(self.entry['direct_url'])):
            self.status.setText('The application page could not be opened.')

    def _open_files(self):
        if not self.entry:
            return
        try:
            folder = self.service.files(self.account, self.entry['id'])
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.status.setText('The private application folder could not be opened.')
