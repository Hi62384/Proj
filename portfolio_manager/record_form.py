"""Owner-entered evidence editor shared by account workflows."""
import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget)


def edit_record(parent, title, fields, save, *, confirmation=None, scroll=False, multiline_height=80, executor=None):
    class SaveDialog(QDialog):
        pending = False
        def reject(self):
            if not self.pending:
                super().reject()
        def closeEvent(self, event):
            if self.pending:
                event.ignore()
            else:
                super().closeEvent(event)
    dialog = SaveDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(550, 470 if scroll else 270)
    layout = QVBoxLayout(dialog)
    content = QWidget()
    form = QFormLayout(content)
    if scroll:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(content)
        layout.addWidget(area, 1)
    else:
        layout.addWidget(content)
    editors = []
    for label, initial, multiline in fields:
        field = QPlainTextEdit(initial) if multiline else QLineEdit(initial)
        if multiline:
            field.setMaximumHeight(multiline_height)
        form.addRow(label, field)
        editors.append(field)
    confirmed = QCheckBox(confirmation) if confirmation else None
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

    timer = QTimer(dialog)
    timer.setInterval(100)
    pending = []

    def poll():
        if not pending or not pending[0].done():
            return
        future = pending.pop()
        timer.stop()
        dialog.pending = False
        buttons.setEnabled(True)
        try:
            result.append(future.result())
        except Exception as exc:
            error.setText(str(exc)[:400] or 'Save failed.')
            return
        dialog.accept()

    timer.timeout.connect(poll)

    def apply():
        if dialog.pending:
            return
        values = [field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text() for field in editors]
        checked = confirmed.isChecked() if confirmed is not None else False
        if executor is not None:
            dialog.pending = True
            buttons.setEnabled(False)
            error.setText('Saving…')
            try:
                pending.append(executor.submit(save, values, checked))
            except RuntimeError as exc:
                dialog.pending = False
                buttons.setEnabled(True)
                error.setText(str(exc)[:400] or 'Save could not start.')
                return
            timer.start()
            return
        try:
            result.append(save(values, checked))
        except (OSError, ValueError, sqlite3.Error) as exc:
            error.setText(str(exc)[:400])
            return
        dialog.accept()

    buttons.accepted.connect(apply)
    try:
        return (True, result[0]) if dialog.exec() == QDialog.DialogCode.Accepted and result else (False, None)
    finally:
        buttons.accepted.disconnect(apply)
        dialog.deleteLater()
