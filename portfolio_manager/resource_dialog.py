"""Owner controls for Portfolio Manager dispatch limits."""
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QSpinBox)


class ResourceDialog(QDialog):
    def __init__(self, parent, resources, browsers, finances=None):
        super().__init__(parent)
        self.resources = resources
        self.setWindowTitle('Portfolio Manager resource limits')
        layout = QFormLayout(self)
        current = resources.snapshot()
        activity = QLabel(f"{current['active_ai']} AI turns active · {current['waiting_ai']} waiting · "
                          f'{browsers.session_count()} account browser slots in use')
        activity.setWordWrap(True)
        layout.addRow(activity)
        if finances:
            try:
                usage = finances.usage_today()
            except (OSError, sqlite3.Error):
                usage = None
            if usage is None:
                message = 'Managed Codex token usage is unavailable.'
            elif usage['turns']:
                message = (f"Managed Codex today (UTC) · {usage['input_tokens']:,} input tokens · "
                           f"{usage['output_tokens']:,} output tokens")
            else:
                message = 'No managed Codex token usage recorded today (UTC).'
            tokens = QLabel(message)
            tokens.setWordWrap(True)
            layout.addRow(tokens)
        self.inputs = {}
        for key, label, upper in (
                ('ai_turns', 'Concurrent managed AI turns', 32),
                ('max_workers', 'Registered project workers', 32),
                ('browser_sessions', 'Open account browsers', 8),
                ('graphical_sessions', 'Concurrent graphical workers', 4)):
            field = QSpinBox()
            field.setRange(1, upper)
            field.setValue(current[key])
            self.inputs[key] = field
            layout.addRow(label, field)
        self.reduced = QCheckBox('Reduce background activity while gaming')
        self.reduced.setChecked(current['reduced'])
        layout.addRow(self.reduced)
        note = QLabel('Reduced activity admits one AI turn, one account browser and one graphical worker at a time. '
                      'It also checks the idle project queue less often. Active work can finish.')
        note.setWordWrap(True)
        layout.addRow(note)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        layout.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.save)
        layout.addRow(buttons)

    def save(self):
        values = {key: field.value() for key, field in self.inputs.items()}
        try:
            self.resources.update(**values, reduced=self.reduced.isChecked())
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            self.error.setText(str(error)[:400])
        else:
            self.accept()
