"""Local opportunity review, agreement recording, and delivery tracking."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3

from PySide6.QtCore import Qt, QSignalBlocker, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel,
                               QPlainTextEdit, QPushButton, QVBoxLayout)

from .contracts import EVIDENCE, KINDS, STAGES, parse_findings
from .excerpt_dialog import review_excerpt
from .record_form import edit_record


class ContractsDialog(QDialog):
    research_requested = Signal()
    proposal_requested = Signal(str)
    delivery_selected = Signal(str)

    def __init__(self, parent, service, account, research=None):
        super().__init__(parent)
        self.service, self.account, self.research = service, account, research
        self.entry = None
        self._report_dialog = None
        self._report_future = None
        self._report_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='contract-research')
        self._report_timer = QTimer(self)
        self._report_timer.setInterval(100)
        self._report_timer.timeout.connect(self._finish_research_load)
        self.finished.connect(self._close_research)
        self.setWindowTitle('Contracts and business opportunities')
        self.resize(720, 550)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        layout.addLayout(top)
        self._button(top, 'Find opportunities with Codex…', lambda: self.research_requested.emit())
        if research is not None:
            self._button(top, 'View latest research…', self._view_research)
        self._button(top, 'Import findings…', self._import_findings)
        self._button(top, 'Add opportunity…', self._add)
        self._button(top, 'Refresh', self._reload)
        self.choice = QComboBox()
        self.choice.setAccessibleName('Contract opportunity')
        self.choice.setMinimumContentsLength(18)
        self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.currentIndexChanged.connect(self._selected)
        layout.addWidget(self.choice)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Opportunity evidence and terms')
        layout.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.review = self._button(actions, 'Review evidence…', self._review)
        self.draft = self._button(actions, 'Draft proposal…', self._draft)
        self.prepared = self._button(actions, 'Mark proposal prepared', lambda: self._move('proposal'))
        self.agree = self._button(actions, 'Record agreement…', self._agree)
        deliveries = QHBoxLayout()
        layout.addLayout(deliveries)
        self.delivery = QComboBox()
        self.delivery.setAccessibleName('Existing delivery projects')
        self.delivery.setMinimumContentsLength(12)
        self.delivery.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        deliveries.addWidget(self.delivery, 1)
        self.open_delivery = self._button(deliveries, 'Open delivery', self._open)
        self.add_delivery = self._button(deliveries, 'New delivery project…', self._create_delivery)
        self.close_opportunity = self._button(deliveries, 'Close opportunity', self._toggle_closed)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._reload()

    @staticmethod
    def _button(layout, label, handler):
        button = QPushButton(label)
        button.clicked.connect(handler)
        layout.addWidget(button)
        return button

    def _reload(self, selected=None):
        selected = self.choice.currentData() if selected is None or isinstance(selected, bool) else selected
        try:
            rows = self.service.list(self.account)
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            rows = []
        with QSignalBlocker(self.choice):
            self.choice.clear()
            for row in rows:
                self.choice.addItem(f"{row['title']} · {row['customer']} · {STAGES[row['stage']]}", row['id'])
            if selected:
                self.choice.setCurrentIndex(max(0, self.choice.findData(selected)))
        self._selected()

    def _selected(self):
        ident = self.choice.currentData()
        try:
            self.entry = self.service.get(self.account, ident) if ident else None
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            self.entry = None
        row = self.entry
        stage = row['stage'] if row else ''
        self.review.setEnabled(stage in {'discovered', 'reviewed', 'proposal'})
        self.draft.setEnabled(stage in {'reviewed', 'proposal'})
        self.prepared.setEnabled(stage == 'reviewed')
        self.agree.setEnabled(stage in {'reviewed', 'proposal'})
        self.close_opportunity.setEnabled(stage in {'discovered', 'reviewed', 'proposal', 'closed'})
        self.close_opportunity.setText('Reopen opportunity' if stage == 'closed' else 'Close opportunity')
        self.add_delivery.setEnabled(stage == 'agreed')
        self.delivery.clear()
        for project in row['deliveries'] if row else ():
            self.delivery.addItem(f"{project['title']} · {project['state'].title()}", project['project_id'])
        self.open_delivery.setEnabled(self.delivery.count() > 0)
        if not row:
            self.preview.setPlainText('Add an opportunity to record its scope, evidence, and status.')
            return
        lines = [row['title'] + ' · ' + row['customer'], KINDS[row['kind']] + ' · ' + STAGES[stage], row['source']]
        if stage == 'discovered':
            lines.append('Unverified lead: review the source and evidence before relying on these claims.')
        lines.extend(label + ': ' + row['evidence'][key] for key, label in EVIDENCE.items() if key in row['evidence'])
        agreement = row['agreement']
        if agreement:
            lines.extend(('', 'Agreed compensation', agreement['currency'] + ' ' + agreement['amount'],
                          agreement['terms'], agreement['scope'], agreement['reference']))
        self.preview.setPlainText('\n'.join(lines))

    def _close_research(self, _result):
        self._report_timer.stop()
        self._report_future = None
        if self._report_dialog is not None:
            self._report_dialog.reject()
        self._report_pool.shutdown(wait=False, cancel_futures=True)

    def _view_research(self):
        if self._report_dialog is not None:
            self._report_dialog.raise_()
            self._report_dialog.activateWindow()
            return
        if self._report_future is not None:
            return
        self.status.setText('Loading saved research…')
        self._report_future = self._report_pool.submit(self.research.latest_completed_report,
                                                       self.account.replace('-', ':', 1))
        self._report_timer.start()

    def _finish_research_load(self):
        if self._report_future is None or not self._report_future.done():
            return
        future, self._report_future = self._report_future, None
        self._report_timer.stop()
        try:
            row = future.result()
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        if not row or not row.get('report'):
            self.status.setText('No completed research report is available for this account.')
            return
        self.status.clear()
        dialog = QDialog(self)
        dialog.setWindowTitle('Latest account research')
        dialog.resize(700, 500)
        layout = QVBoxLayout(dialog)
        status = QLabel('Research status: ' + str(row.get('status') or 'unknown') +
                        ' · Updated: ' + str(row.get('updated_at') or 'unknown') +
                        '\nReview source evidence and current availability before relying on findings.')
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setWordWrap(True)
        layout.addWidget(status)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setAccessibleName('Saved account research report')
        text.setPlainText(row['report'])
        layout.addWidget(text)
        review = QPushButton('Review findings for import…')
        review.clicked.connect(lambda: self._import_findings(row['report']))
        layout.addWidget(review)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self._report_dialog = dialog
        dialog.finished.connect(lambda _: setattr(self, '_report_dialog', None))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def _import_findings(self, initial=''):
        if not isinstance(initial, str):
            initial = ''
        def save(values, _):
            return self.service.import_findings(self.account, parse_findings(values[0]))
        fields = [('Research report or JSON array of findings', initial, True)]
        saved, results = edit_record(self, 'Import unverified findings', fields, save, scroll=True, multiline_height=300, executor=self._report_pool)
        if saved:
            self._reload(results[0]['id'] if results else None)
            created = sum(result['created'] for result in results)
            existing = len(results) - created
            message = f'{created} new findings saved as unverified.'
            if existing:
                message += f' {existing} existing opportunities were unchanged; new evidence was not merged.'
            self.status.setText(message)

    def _add(self):
        labels = {label: key for key, label in KINDS.items()}
        selected, accepted = QInputDialog.getItem(self, 'Opportunity type', 'Type of opportunity',
                                                 list(labels), editable=False)
        if not accepted:
            return
        fields = [('Title', '', False), ('Customer or business', '', False), ('Posting or source URL', '', False)]
        saved, ident = edit_record(self, 'Add opportunity', fields, lambda values, _: self.service.add(
            self.account, kind=labels[selected], title=values[0], customer=values[1], source=values[2]))
        if saved:
            self._reload(ident)

    def _review(self):
        row = self.entry
        fields = [(label, row['evidence'].get(key, ''), True) for key, label in EVIDENCE.items()]
        saved, _ = edit_record(self, 'Review opportunity', fields, lambda values, _: self.service.review(
            self.account, row['id'], revision=row['revision'], evidence=dict(zip(EVIDENCE, values))), scroll=True)
        if saved:
            self._reload(row['id'])

    def _move(self, stage):
        row = self.entry
        try:
            self.service.move(self.account, row['id'], revision=row['revision'], stage=stage)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
        else:
            self._reload(row['id'])

    def _toggle_closed(self):
        if self.entry:
            self._move('discovered' if self.entry['stage'] == 'closed' else 'closed')

    def _agree(self):
        row = self.entry
        fields = [('Agreement evidence or reference', '', True), ('Agreed scope', row['evidence']['scope'], True),
                  ('Agreed compensation', '', False), ('Currency', 'CAD', False),
                  ('Payment units, timing, and conditions', '', True)]
        saved, _ = edit_record(self, 'Record agreement', fields, lambda values, confirmed: self.service.agree(
            self.account, row['id'], revision=row['revision'], reference=values[0], scope=values[1],
            amount=values[2].strip(), currency=values[3].strip().upper(), terms=values[4], confirmed=confirmed),
            confirmation='I confirmed a real paying agreement and its terms.', scroll=True)
        if saved:
            self._reload(row['id'])

    def _create_delivery(self):
        row = self.entry
        fields = [('Delivery title', '', False), ('Due date (YYYY-MM-DD, optional)', '', False),
                  ('Agreed deliverable and acceptance criteria', '', True)]
        saved, project = edit_record(self, 'Create private delivery project', fields,
                                     lambda values, _: self.service.create_delivery(
            self.account, row['id'], revision=row['revision'], title=values[0], due=values[1].strip(), scope=values[2]))
        if saved:
            self.delivery_selected.emit(project)

    def _open(self):
        if self.delivery.currentData():
            self.delivery_selected.emit(self.delivery.currentData())

    def _draft(self):
        row = self.entry
        preview = '\n'.join([row['title'], 'Customer: ' + row['customer'],
                             'Source: ' + (row['source'] or 'Not provided'),
                             'Tracker stage: ' + STAGES[row['stage']],
                             *(label + ': ' + row['evidence'].get(key, 'Unknown')
                               for key, label in EVIDENCE.items())])
        excerpt = review_excerpt(self, preview, accessible_name='Approved contract proposal facts')
        if excerpt:
            self.proposal_requested.emit(excerpt)
