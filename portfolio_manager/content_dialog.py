"""Owner review of content production, publication evidence, and analytics."""
from datetime import date
import re
import sqlite3

from PySide6.QtCore import Qt, QSignalBlocker, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel,
                               QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from .content_history import METRICS, MONETIZATION
from .excerpt_dialog import review_excerpt
from .record_form import edit_record


def performance_text(platforms):
    if not platforms:
        return 'Record publications or observed program status to start tracking performance.'
    sections = []
    for row in platforms:
        status = row['monetization']
        heading = f"{row['label']} · {row['publications']} recorded publications"
        lines = [heading, 'Monetization · ' + (MONETIZATION[status['status']] if status else 'Unverified')]
        if status:
            lines.append(status['observed_on'] + ' · ' + status['evidence'])
        if row['metrics']:
            for key, label in METRICS.items():
                if key in row['metrics']:
                    lines.append(f"{label}  {row['metrics'][key]:,} · {row['observations'][key]} publications with data")
        else:
            lines.append('No measured counters.')
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)


class ContentDialog(QDialog):
    research_requested = Signal()
    finances_requested = Signal()
    analysis_requested = Signal(str)

    def __init__(self, parent, history, account):
        super().__init__(parent)
        self.history, self.account = history, account
        self.setWindowTitle('Content history')
        self.resize(740, 570)
        self.pieces = {}
        layout = QVBoxLayout(self)
        commands = QHBoxLayout()
        layout.addLayout(commands)
        self._button(commands, 'Research channel with Codex…', lambda: self.research_requested.emit())
        self._button(commands, 'Financial performance', lambda: self.finances_requested.emit())
        self._button(commands, 'Refresh', self.reload)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        history_tab = QWidget()
        work = QVBoxLayout(history_tab)
        production = QHBoxLayout()
        work.addLayout(production)
        self.choice = self._choice('Content entry')
        self.choice.currentIndexChanged.connect(self._show_piece)
        production.addWidget(self.choice, 1)
        self._button(production, 'Add production entry…', lambda: self._edit_piece())
        self.edit = self._button(production, 'Edit…', lambda: self._edit_piece(self._piece()))
        self.record = self._preview('Production notes and source reference')
        self.record.setMaximumHeight(118)
        work.addWidget(self.record)
        publications = QHBoxLayout()
        work.addLayout(publications)
        self.publication = self._choice('Publication')
        self.publication.currentIndexChanged.connect(self._show_publication)
        publications.addWidget(self.publication, 1)
        self.publish = self._button(publications, 'Record publication…', lambda: self._record_publication())
        self.receipt = self._button(publications, 'Use completion receipt…', self._from_receipt)
        actions = QHBoxLayout()
        work.addLayout(actions)
        self.link = self._button(actions, 'Open public page', self._open_page)
        self.observe = self._button(actions, 'Record analytics…', self._observe)
        self.details = self._preview('Publication evidence and analytics history')
        work.addWidget(self.details, 1)
        self.tabs.addTab(history_tab, 'Content and publications')
        performance = QWidget()
        summary = QVBoxLayout(performance)
        summary.addWidget(QLabel('Totals use the most recent observation for each publication.'))
        self._button(summary, 'Record monetization status…', self._monetization)
        self._button(summary, 'Analyze results with Codex…', self._analyze)
        self.summary = self._preview('Performance by platform')
        summary.addWidget(self.summary, 1)
        self.tabs.addTab(performance, 'Platform performance')
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        self.reload()

    @staticmethod
    def _button(layout, label, action):
        button = QPushButton(label)
        button.clicked.connect(action)
        layout.addWidget(button)
        return button

    @staticmethod
    def _preview(label):
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setAccessibleName(label)
        return preview

    @staticmethod
    def _choice(label):
        choice = QComboBox()
        choice.setAccessibleName(label)
        choice.setMinimumContentsLength(15)
        choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        return choice

    def reload(self, ident=None, publication=None):
        ident = self.choice.currentData() if ident is None or isinstance(ident, bool) else ident
        publication = publication or self.publication.currentData()
        try:
            self.pieces = {entry['id']: entry for entry in self.history.entries(self.account)}
            self.summary.setPlainText(performance_text(self.history.summary(self.account)))
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        with QSignalBlocker(self.choice):
            self.choice.clear()
            for piece in self.pieces.values():
                self.choice.addItem(piece['title'], piece['id'])
            if ident:
                self.choice.setCurrentIndex(max(0, self.choice.findData(ident)))
        self._show_piece(publication)

    def _piece(self):
        return self.pieces.get(self.choice.currentData())

    def _show_piece(self, selection=None):
        piece = self._piece()
        self.edit.setEnabled(bool(piece))
        self.publish.setEnabled(bool(piece))
        self.receipt.setEnabled(bool(piece and piece['project_id']))
        self.record.setPlainText('\n'.join((piece['title'], piece['method'], piece['source_ref'],
                                         'Project ' + piece['project_id'] if piece['project_id'] else ''))
                                 if piece else 'Add a production entry to start tracking content.')
        with QSignalBlocker(self.publication):
            self.publication.clear()
            if piece:
                for publication in piece['publications']:
                    self.publication.addItem(publication['platform'] + ' · ' + publication['published_on'],
                                             publication['id'])
            if isinstance(selection, str):
                self.publication.setCurrentIndex(max(0, self.publication.findData(selection)))
        self._show_publication()

    def _current_publication(self):
        piece = self._piece()
        ident = self.publication.currentData()
        return next((row for row in piece['publications'] if row['id'] == ident), None) if piece else None

    def _show_publication(self):
        row = self._current_publication()
        self.link.setEnabled(bool(row))
        self.observe.setEnabled(bool(row))
        if not row:
            self.details.clear()
            return
        lines = [row['url'], 'Published ' + row['published_on'],
                 'Verification · ' + row['provenance'] + ' · ' + row['verified_at'][:10], row['evidence']]
        try:
            observations = self.history.observations(self.account, row['id'])
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            observations = []
        for audit in observations:
            lines.extend(('', audit['observed_on'] + ' · ' + audit['evidence']))
            lines.extend(f'{METRICS[key]}  {value:,}' for key, value in audit['metrics'].items())
        self.details.setPlainText('\n'.join(lines))

    def _edit_piece(self, piece=None):
        row = piece or {}
        fields = [('Title', row.get('title', ''), False), ('Production method', row.get('method', ''), True),
                  ('Script, source, or planning reference', row.get('source_ref', ''), True),
                  ('Owned content project ID (optional)', row.get('project_id') or '', False)]
        saved, ident = edit_record(self, 'Edit production entry' if piece else 'Add production entry', fields,
                                   lambda values, _: self.history.save_piece(
            self.account, title=values[0], method=values[1], source=values[2], project_id=values[3].strip(),
            ident=row.get('id'), revision=row.get('revision')))
        if saved:
            self.reload(ident)

    def _record_publication(self, *, url='', receipt=False):
        piece = self._piece()
        if not piece:
            return
        fields = [('Platform', '', False), ('Direct public URL', url, False),
                  ('Actual publication date (YYYY-MM-DD)', '', False),
                  ('Publication evidence', '', True)]
        confirmation = None if receipt else 'I observed this published content at the specified URL.'
        saved, publication = edit_record(self, 'Record publication', fields, lambda values, confirmed:
            self.history.publish(self.account, piece['id'], platform=values[0], url=values[1],
                                 published_on=values[2].strip(), evidence=values[3], confirmed=confirmed,
                                 receipt=receipt), confirmation=confirmation)
        if saved:
            self.reload(piece['id'], publication)

    def _from_receipt(self):
        piece = self._piece()
        if not piece:
            return
        try:
            receipt = next((row for row in self.history.receipts(self.account) if row['id'] == piece['project_id']), None)
        except (ValueError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            return
        if not receipt:
            self.status.setText('Link this entry to a verified completed content project first.')
            return
        links = list(dict.fromkeys(receipt.get('other_links', []) + receipt.get('sale_links', [])))
        selected, accepted = QInputDialog.getItem(self, 'Choose published content', 'Public URL in the receipt',
                                                 links, editable=False)
        if accepted:
            self._record_publication(url=selected, receipt=True)

    def _open_page(self):
        row = self._current_publication()
        if row and not QDesktopServices.openUrl(QUrl(row['url'])):
            self.status.setText('The public page could not be opened.')

    def _observe(self):
        row = self._current_publication()
        if not row:
            return
        fields = [('Observation date (YYYY-MM-DD)', date.today().isoformat(), False)]
        fields.extend((label, '', False) for label in METRICS.values())
        fields.append(('Platform dashboard or export evidence', '', True))

        def save(values, _):
            counters = {}
            for key, raw in zip(METRICS, values[1:-1]):
                value = raw.strip()
                if value:
                    if not re.fullmatch(r'[0-9]{1,13}', value):
                        raise ValueError('Use whole-number counters and leave unavailable fields blank.')
                    counters[key] = int(value)
            self.history.observe(self.account, row['id'], observed_on=values[0].strip(),
                                 metrics=counters, evidence=values[-1])

        saved, _ = edit_record(self, 'Record measured analytics', fields, save, scroll=True)
        if saved:
            self.reload()

    def _monetization(self):
        states = {label: key for key, label in MONETIZATION.items() if key != 'unknown'}
        state, accepted = QInputDialog.getItem(self, 'Monetization', 'Observed program status',
                                              list(states), editable=False)
        if not accepted:
            return
        fields = [('Platform', '', False), ('Observation date (YYYY-MM-DD)', date.today().isoformat(), False),
                  ('Observed program evidence', '', True)]
        saved, _ = edit_record(self, 'Record monetization status', fields, lambda values, _:
            self.history.monetization(self.account, platform=values[0], status=states[state],
                                      observed_on=values[1].strip(), evidence=values[2]))
        if saved:
            self.reload()

    def _analyze(self):
        excerpt = review_excerpt(self, self.summary.toPlainText(), accessible_name='Reviewed content metrics')
        if excerpt:
            self.analysis_requested.emit(excerpt)
