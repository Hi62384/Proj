"""Shared read-only Markdown transcript for the Work and Create New workspaces."""
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextDocument, QTextDocumentFragment, QFont
from PySide6.QtWidgets import QTextBrowser

from .theme import GOLD, MUTED


class _SafeDocument(QTextDocument):
    def loadResource(self, kind, name):
        # Model replies are untrusted. No embedded file/network resource loading.
        return None


class ChatTranscript(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDocument(_SafeDocument(self))
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.setStyleSheet('QTextBrowser { padding: 10px; }')
        self._messages = None

    def loadResource(self, kind, name):
        return None

    def clear(self):
        self._messages = None
        super().clear()

    def render_messages(self, messages):
        messages = tuple(messages)
        if messages == self._messages:
            return
        scroll = self.verticalScrollBar()
        previous, at_end = scroll.value(), scroll.value() >= scroll.maximum() - 8
        self.document().clear()
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for index, (role, body, markdown) in enumerate(messages):
            if index:
                cursor.insertBlock()
                cursor.insertBlock()
            heading = QTextCharFormat()
            heading.setFontWeight(QFont.Weight.DemiBold)
            heading.setForeground(QColor(GOLD if role == 'You' else MUTED))
            cursor.insertText(role, heading)
            cursor.insertBlock()
            if markdown:
                fragment = _SafeDocument()
                fragment.setMarkdown(body, QTextDocument.MarkdownFeature.MarkdownDialectGitHub |
                                     QTextDocument.MarkdownFeature.MarkdownNoHTML)
                cursor.insertFragment(QTextDocumentFragment(fragment))
            else:
                cursor.insertText(body, QTextCharFormat())
        cursor.endEditBlock()
        self._messages = messages
        scroll.setValue(scroll.maximum() if at_end else min(previous, scroll.maximum()))
