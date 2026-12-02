"""Owner review before transferring private account text to Codex."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout


def review_excerpt(parent, text, *, accessible_name):
    dialog = QDialog(parent)
    dialog.setWindowTitle('Review excerpt before sending to Codex')
    layout = QVBoxLayout(dialog)
    label = QLabel('Remove any personal or confidential information before sending.')
    label.setWordWrap(True)
    layout.addWidget(label)
    editor = QPlainTextEdit(text[:9000])
    editor.setAccessibleName(accessible_name)
    layout.addWidget(editor)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Send excerpt to Codex')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return editor.toPlainText().strip()[:9000]
    finally:
        dialog.deleteLater()
    return None
