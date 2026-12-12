"""Owner controls for Portfolio Manager dispatch limits."""
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                               QLabel, QSpinBox)

from .resources import GRAPHICAL_LIMITS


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
        if current.get('host_available_mib') is None:
            message = 'Host memory telemetry unavailable; configured concurrency limits still apply.'
        else:
            message = (f"Host available RAM: {current['host_available_mib']:,} / {current['host_total_mib']:,} MiB · "
                       f"Lowest sampled: {current['lowest_available_mib']:,} MiB · "
                       f"Peak managed AI turns: {current['peak_active_ai']}")
            if current['memory_pressure']:
                message += ' · Low-memory admission pause'
        memory = QLabel(message)
        memory.setWordWrap(True)
        layout.addRow(memory)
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
        controls = [
            ('ai_turns', 'Concurrent managed AI turns', 1, 32),
            ('max_workers', 'Registered project workers', 1, 32),
            ('browser_sessions', 'Open account browsers', 1, 8),
            ('timeout_retries', 'Automatic retries per task after timeout', 0, 100),
            ('repair_retries', 'Automatic private draft test repairs', 0, 100),
            ('memory_floor_mib', 'Minimum available host RAM (MiB)', 0, 32768),
        ]
        controls.extend((key, label, lower, upper) for key, (lower, upper, _, label) in GRAPHICAL_LIMITS.items())
        for key, label, lower, upper in controls:
            field = QSpinBox()
            field.setRange(lower, upper)
            field.setValue(current[key])
            self.inputs[key] = field
            layout.addRow(label, field)
        self.reduced = QCheckBox('Reduce background activity while gaming')
        self.reduced.setChecked(current['reduced'])
        layout.addRow(self.reduced)
        note = QLabel('Reduced activity admits one AI turn, one account browser and one graphical worker at a time. '
                      'It lowers scheduling priority for new graphical workers and checks the idle project queue less often. '
                      'Graphical limits apply at launch. Address space includes reserved and mapped memory. '
                      'The RAM floor pauses new managed AI turns and browser/graphical launches, not existing work. '
                      'Zero disables the RAM floor; the displayed values are host-wide, not per-model usage. '
                      'Timeout retries require changed local drafts; test repairs also stop when drafts repeat or the limit is reached.')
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
