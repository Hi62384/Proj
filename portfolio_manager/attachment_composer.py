"""Shared file picker, drop target, clipboard images, and per-draft attachment list."""
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from .chat_attachments import MAX_FILES, MAX_FILE_BYTES, checked_attachments, file_attachment, image_attachment


class AttachmentEditor(QPlainTextEdit):
    def __init__(self, composer):
        super().__init__(composer)
        self.composer = composer
        self.setAcceptDrops(True)

    def canInsertFromMimeData(self, source):
        return (source.hasImage() or (source.hasUrls() and all(url.isLocalFile() for url in source.urls()))
                or super().canInsertFromMimeData(source))

    def insertFromMimeData(self, source):
        if source.hasUrls() and all(url.isLocalFile() for url in source.urls()):
            self.composer.add_files([url.toLocalFile() for url in source.urls()])
        elif source.hasImage():
            self.composer.add_image(source.imageData())
        else:
            super().insertFromMimeData(source)


class AttachmentComposer(QWidget):
    def __init__(self):
        super().__init__()
        self._entries = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.editor = AttachmentEditor(self)
        layout.addWidget(self.editor)
        row = QHBoxLayout()
        self.attach = QPushButton('Attach files…')
        self.attach.setToolTip('Choose files or paste/drop an image into the message. Files are sent only when you send.')
        self.attach.clicked.connect(self._choose)
        row.addWidget(self.attach)
        self.files = QComboBox()
        self.files.setAccessibleName('Message attachments')
        self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.files.setMinimumContentsLength(10)
        row.addWidget(self.files, 1)
        self.remove = QPushButton('Remove')
        self.remove.clicked.connect(self._remove)
        row.addWidget(self.remove)
        layout.addLayout(row)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.hide()
        layout.addWidget(self.error)
        self._refresh()

    def entries(self):
        return [dict(entry) for entry in self._entries]

    def set_entries(self, entries):
        self._entries = checked_attachments(entries)
        self._refresh()
        self.error.hide()

    def clear(self):
        self.editor.clear()
        self.set_entries([])

    def _refresh(self):
        self.files.clear()
        for entry in self._entries:
            self.files.addItem(entry['name'])
        self.files.setVisible(bool(self._entries))
        self.remove.setVisible(bool(self._entries))
        self.attach.setText(f'Attach files… ({len(self._entries)})' if self._entries else 'Attach files…')

    def _append(self, entries):
        self._entries = checked_attachments(self._entries + entries)
        self._refresh()
        if self._entries:
            self.files.setCurrentIndex(len(self._entries) - 1)
        self.error.hide()

    def _fail(self, error):
        self.error.setText(str(error)[:500])
        self.error.show()

    def _choose(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Attach files to this message', '',
            'All files (*);;Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;Documents (*.txt *.md *.pdf *.docx *.xlsx *.csv *.json)')
        if paths:
            self.add_files(paths)

    def add_files(self, paths):
        try:
            if len(paths) + len(self._entries) > MAX_FILES:
                raise ValueError(f'Attach up to {MAX_FILES} files per message.')
            self._append([file_attachment(path) for path in paths])
        except (OSError, ValueError) as error:
            self._fail(error)

    def add_image(self, image):
        try:
            if isinstance(image, QPixmap):
                image = image.toImage()
            if not isinstance(image, QImage) or image.isNull():
                raise ValueError('Clipboard does not contain a readable image.')
            if len(self._entries) >= MAX_FILES:
                raise ValueError(f'Attach up to {MAX_FILES} files per message.')
            image = image.scaled(2048, 2048, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation) if max(image.width(), image.height()) > 2048 else image
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(buffer, 'PNG'):
                raise ValueError('Could not encode clipboard image.')
            raw = bytes(buffer.data())
            buffer.close()
            if len(raw) > MAX_FILE_BYTES:
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if not image.save(buffer, 'JPEG', 90):
                    raise ValueError('Could not encode clipboard image.')
                raw = bytes(buffer.data())
                buffer.close()
            name = f'Pasted image {len(self._entries) + 1}.png'
            self._append([image_attachment(name, raw)])
        except (OSError, ValueError) as error:
            self._fail(error)

    def _remove(self):
        index = self.files.currentIndex()
        if 0 <= index < len(self._entries):
            del self._entries[index]
            self._refresh()
            self.error.hide()
