"""Shared attachment-aware composer for the Chat and Create tabs."""
from pathlib import Path
import shutil

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Signal, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from .chat_artifacts import SUPPORTED, IMAGE_TYPES, MAX_FILES, MAX_FILE


class AttachmentEdit(QPlainTextEdit):
    attachment_pasted = Signal(object)

    def canInsertFromMimeData(self, source):
        return source.hasImage() or source.hasUrls() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if source.hasUrls():
            local = [url.toLocalFile() for url in source.urls() if url.isLocalFile()]
            if local:
                self.attachment_pasted.emit([{'name': Path(path).name, 'path': path} for path in local])
                return
        if source.hasImage():
            image = source.imageData()
            if isinstance(image, QPixmap):
                image = image.toImage()
            if isinstance(image, QImage) and not image.isNull():
                if image.width() > 2048 or image.height() > 2048:
                    image = image.scaled(2048, 2048, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                data = QByteArray()
                buffer = QBuffer(data)
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                image.save(buffer, 'PNG')
                self.attachment_pasted.emit([{'name': 'Screenshot.png', 'data': bytes(data)}])
                return
        super().insertFromMimeData(source)


class ChatAttachments(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.pending = []
        self.scope = None
        self.drafts = {}
        self.saved = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.list = QListWidget()
        self.list.setAccessibleName('Pending attachments')
        self.list.setIconSize(QSize(36, 36))
        self.list.setMaximumHeight(100)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        self.attach = QPushButton('Attach files…')
        self.attach.setToolTip('Attach documents or images. Pasting screenshots and dropping files into the message also works.')
        self.attach.clicked.connect(self._choose)
        self.remove = QPushButton('Remove')
        self.remove.clicked.connect(self._remove)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        row.addWidget(self.attach)
        row.addWidget(self.remove)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(self.notice)
        saved_row = QHBoxLayout()
        self.files = QComboBox()
        self.files.setAccessibleName('Saved chat attachments')
        self.files.setMinimumContentsLength(10)
        self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.download = QPushButton('Save attachment…')
        self.download.clicked.connect(self._save_file)
        saved_row.addWidget(self.files, 1)
        saved_row.addWidget(self.download)
        layout.addLayout(saved_row)
        editor.attachment_pasted.connect(self.add)
        self._render()
        self.set_saved([])

    def set_scope(self, scope):
        if scope == self.scope:
            return
        if self.scope:
            self.drafts[self.scope] = self.pending
        self.scope = scope
        self.pending = self.drafts.pop(scope, [])
        self.notice.clear()
        self.set_saved([])
        self._render()

    def _choose(self):
        files, _ = QFileDialog.getOpenFileNames(self, 'Attach files', '',
            'Supported files (' + ' '.join('*' + ext for ext in sorted(SUPPORTED)) + ');;All files (*)')
        self.add([{'name': Path(path).name, 'path': path} for path in files])

    def add(self, items):
        for item in items:
            try:
                if len(self.pending) >= MAX_FILES:
                    raise ValueError('Attach at most eight files.')
                if Path(item['name']).suffix.lower() not in SUPPORTED:
                    raise ValueError('Unsupported attachment type: ' + item['name'])
                size = len(item['data']) if 'data' in item else Path(item['path']).stat().st_size
                if size > MAX_FILE:
                    raise ValueError('Each attachment must be at most 8 MiB.')
                self.pending.append(item)
                self.notice.clear()
            except (OSError, ValueError) as error:
                self.notice.setText(str(error))
                break
        self._render()

    def _remove(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.pending):
            self.pending.pop(index)
        self._render()

    def clear(self):
        self.pending = []
        self._render()

    def _render(self):
        self.list.clear()
        for entry in self.pending:
            item = QListWidgetItem(entry['name'])
            if Path(entry['name']).suffix.lower() in IMAGE_TYPES:
                if 'data' in entry:
                    image = QImage.fromData(entry['data'])
                else:
                    # Do not decode arbitrary full-size files just to show a thumbnail.
                    from PySide6.QtGui import QImageReader
                    reader = QImageReader(entry['path'])
                    size = reader.size()
                    size.scale(36, 36, Qt.AspectRatioMode.KeepAspectRatio)
                    reader.setScaledSize(size)
                    image = reader.read()
                if not image.isNull():
                    item.setIcon(QIcon(QPixmap.fromImage(image)))
            self.list.addItem(item)
        self.list.setVisible(bool(self.pending))
        self.remove.setVisible(bool(self.pending))

    def set_saved(self, entries):
        if entries == self.saved:
            return
        self.saved = entries
        self.files.clear()
        for entry in entries:
            self.files.addItem(entry['direction'] + ' · ' + entry['name'], entry['path'])
        self.files.setVisible(bool(entries))
        self.download.setVisible(bool(entries))

    def _save_file(self):
        index = self.files.currentIndex()
        if not 0 <= index < len(self.saved):
            return
        item = self.saved[index]
        target, _ = QFileDialog.getSaveFileName(self, 'Save attachment', item['name'])
        if not target:
            return
        try:
            from business_portfolio.tools.build_browser import linked_input
            path = Path(item['path'])
            if not path.is_file() or any(linked_input(p) for p in (path, *path.parents)):
                raise ValueError('The saved attachment is unavailable.')
            shutil.copyfile(path, target)
            self.notice.setText('Attachment saved.')
        except (OSError, ValueError) as error:
            self.notice.setText(str(error))
