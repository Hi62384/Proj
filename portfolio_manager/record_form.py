"""Owner-entered evidence editor shared by account workflows."""
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget)


def edit_record(parent, title, fields, save, *, confirmation=None, scroll=False, multiline_height=80):
    dialog = QDialog(parent)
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
        return (True, result[0]) if dialog.exec() == QDialog.DialogCode.Accepted and result else (False, None)
    finally:
        buttons.accepted.disconnect(apply)
        dialog.deleteLater()
