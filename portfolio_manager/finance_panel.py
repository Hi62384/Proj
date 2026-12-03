"""Owner-entered private financial evidence and selected-scope performance."""
from datetime import date
import sqlite3
from uuid import uuid4

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTabWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .finances import EARNED, EFFORT, EVENTS, SUMMARY, format_amount


class LedgerEntryDialog(QDialog):
    def __init__(self, parent, scope):
        super().__init__(parent)
        self.setWindowTitle('Record private ledger entry')
        layout = QFormLayout(self)
        title = QLabel(scope)
        title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addRow(title)
        self.kind = QComboBox()
        for key, label in EVENTS.items():
            self.kind.addItem(label, key)
        layout.addRow('Event', self.kind)
        self.occurred = QLineEdit(date.today().isoformat())
        layout.addRow('Date (YYYY-MM-DD)', self.occurred)
        self.amount = QLineEdit()
        layout.addRow('Amount or units', self.amount)
        self.currency = QLineEdit('CAD')
        self.currency.setMaxLength(3)
        layout.addRow('Currency', self.currency)
        self.cadence = QComboBox()
        self.cadence.addItem('One-time', 'one_time')
        self.cadence.addItem('Recurring', 'recurring')
        layout.addRow('Earned income frequency', self.cadence)
        self.reference = QLineEdit('manual-' + uuid4().hex)
        self.reference.setMaxLength(160)
        layout.addRow('Event reference', self.reference)
        self.invoice_ref = QLineEdit()
        self.invoice_ref.setMaxLength(160)
        layout.addRow('Original invoice reference', self.invoice_ref)
        self.note = QLineEdit()
        self.note.setMaxLength(350)
        layout.addRow('Private note', self.note)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        layout.addRow(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.rejected.connect(self.reject)
        layout.addRow(self.buttons)
        self.kind.currentIndexChanged.connect(self._update_fields)
        self._update_fields()

    def _update_fields(self):
        kind = self.kind.currentData()
        self.currency.setEnabled(kind not in EFFORT)
        self.cadence.setEnabled(kind in EARNED)
        self.invoice_ref.setEnabled(kind in {'payment', 'invoice_credit'})

    def values(self):
        return {'kind': self.kind.currentData(), 'reference': self.reference.text(),
                'occurred': self.occurred.text(), 'amount': self.amount.text(),
                'currency': self.currency.text().strip().upper(), 'cadence': self.cadence.currentData(),
                'invoice_ref': self.invoice_ref.text() if self.invoice_ref.isEnabled() else '',
                'note': self.note.text()}


class FinancePanel(QWidget):
    def __init__(self, ledger, executor):
        super().__init__()
        self.ledger = ledger
        self.executor = executor
        self.selection = None
        self.pending = None
        self.scope_title = ''
        self.dialog = None
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        self.title = QLabel('Financial performance')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        actions.addWidget(self.title, 1)
        self.refresh_button = QPushButton('Refresh')
        self.refresh_button.clicked.connect(self.refresh)
        actions.addWidget(self.refresh_button)
        self.add = QPushButton('Record entry…')
        self.add.clicked.connect(self._add)
        actions.addWidget(self.add)
        self.void = QPushButton('Void entry…')
        self.void.clicked.connect(self._void)
        actions.addWidget(self.void)
        layout.addLayout(actions)
        self.tabs = QTabWidget()
        self.summary = self._table()
        self.rows = self._table()
        self.rows.itemSelectionChanged.connect(self._state)
        self.tabs.addTab(self.summary, 'Performance')
        self.tabs.addTab(self.rows, 'Recent entries')
        self.tabs.currentChanged.connect(self._state)
        layout.addWidget(self.tabs, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._poll)
        self._state()

    @staticmethod
    def _table():
        table = QTableWidget()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def set_selection(self, selection):
        if selection != self.selection:
            self.selection = selection
            self.scope_title = ''
            self.title.setText('Financial performance')
            self.summary.setRowCount(0)
            self.rows.setRowCount(0)
            self.refresh()

    def _state(self):
        free = self.pending is None and self.dialog is None and self.ledger.available
        self.refresh_button.setEnabled(free and self.selection is not None)
        self.add.setEnabled(free and bool(self.scope_title))
        self.void.setEnabled(free and self.tabs.currentWidget() is self.rows and bool(self._selected_entry()))

    def _selected_entry(self):
        item = self.rows.item(self.rows.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _start(self, operation, *args, **kwargs):
        self.pending = (self.selection, operation, self.executor.submit(
            getattr(self.ledger, operation), self.selection, *args, **kwargs))
        self.timer.start()
        self._state()

    def refresh(self):
        if not self.ledger.available:
            self.status.setText('Financial tracking requires private controller state outside the checkout.')
        elif self.selection is not None and self.pending is None:
            self.status.setText('Loading ledger…')
            self._start('report')

    def _add(self):
        dialog = LedgerEntryDialog(self, self.scope_title)
        self.dialog = (self.selection, dialog)
        dialog.finished.connect(lambda _: self._finish_dialog(dialog))
        # Validate the entry asynchronously and keep its fields available on failure.
        dialog.buttons.accepted.connect(self._submit_entry)
        dialog.open()
        self._state()

    def _finish_dialog(self, dialog):
        if self.dialog is not None and self.dialog[1] is dialog:
            self.dialog = None
        dialog.deleteLater()
        self._state()

    def _submit_entry(self):
        selection, dialog = self.dialog
        if selection != self.selection:
            dialog.reject()
        elif self.pending is None:
            dialog.setEnabled(False)
            self._start('record', **dialog.values())

    def _void(self):
        entry, selection = self._selected_entry(), self.selection
        if not entry:
            return
        answer = QMessageBox.question(self, 'Void ledger entry',
                                      'Remove the selected entry from totals and retain its audit record?')
        if answer == QMessageBox.StandardButton.Yes and selection == self.selection and self.pending is None:
            self._start('void', entry['kind'], entry['reference'])

    def _poll(self):
        selection, operation, future = self.pending
        if not future.done():
            return
        self.timer.stop()
        self.pending = None
        try:
            result = future.result()
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
            self.status.setText(str(error)[:400])
            if self.dialog is not None:
                dialog = self.dialog[1]
                dialog.setEnabled(True)
                dialog.error.setText(str(error)[:400])
        else:
            if operation == 'report' and selection == self.selection:
                self._display(result)
            elif operation == 'record' and self.dialog is not None:
                self.dialog[1].accept()
        if selection != self.selection or (operation in {'record', 'void'} and future.exception() is None):
            self.refresh()
        self._state()

    @staticmethod
    def _fill(table, headers, rows):
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                table.setItem(i, j, QTableWidgetItem(value))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    def _display(self, result):
        self.scope_title = result['title']
        self.title.setText('Financial performance · ' + self.scope_title)
        currencies = sorted(result['amounts'])
        totals = [(label, *(format_amount(result['amounts'][code].get(key, 0)) for code in currencies))
                  for key, label in SUMMARY.items()]
        self._fill(self.summary, ['Metric', *currencies], totals)
        self._fill(self.rows, ['Date', 'Entry', 'Amount', 'Reference', 'Note'], [
            (row['date'], EVENTS[row['kind']] + (' · Voided' if row['voided_at'] else ''),
             (row['currency'] + ' ' + format_amount(row['units'])).strip(), row['reference'], row['note'])
            for row in result['rows']
        ])
        for index, row in enumerate(result['rows']):
            if row['voided_at'] is None:
                self.rows.item(index, 0).setData(Qt.ItemDataRole.UserRole, row)
        effort = result['effort']
        monthly = result.get('recurring_last_month')
        lines = []
        if monthly:
            cad = format_amount(monthly['amounts'].get('CAD', 0))
            lines.append(f"{monthly['month']} recurring earned income: CAD {cad} gross (milestone: CAD 150/month). "
                         'Sustainability and expenses require separate review; other currencies are not converted.')
        if effort:
            lines.append('Owner-recorded effort · ' + ' · '.join(f'{EVENTS[key]} {value:,}'
                                                                for key, value in effort.items()))
        usage = result['measured_ai']
        if usage['turns']:
            lines.append(f"Managed Codex · {usage['input_tokens']:,} input tokens · "
                         f"{usage['output_tokens']:,} output tokens")
        self.status.setText('\n'.join(lines) or ('No ledger entries in this scope.' if not result['rows'] else ''))
