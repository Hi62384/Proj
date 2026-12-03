"""Preview and operate a project's private virtual display."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout)


class VirtualScreen(QLabel):
    clicked = Signal(int, int)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (pixmap := self.pixmap()) and not pixmap.isNull():
            x = int(event.position().x() * 800 / self.width())
            y = int(event.position().y() * 600 / self.height())
            self.clicked.emit(x, y)
        super().mousePressEvent(event)


class GraphicalDialog(QDialog):
    def __init__(self, parent, service, project, work):
        super().__init__(parent)
        self.service, self.project, self.work = service, project, work
        self.future = None
        self.was_active = False
        self.setWindowTitle(f'Graphical worker · {project}')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.application = QComboBox()
        self.application.addItem('Text viewer', ('text', 'Text documents (*.md *.txt)'))
        self.application.addItem('Blender', ('blender', 'Blender project (*.blend)'))
        actions.addWidget(self.application)
        self.open = QPushButton('Open project file…')
        self.open.clicked.connect(self.open_file)
        actions.addWidget(self.open)
        self.stop = QPushButton('Stop worker')
        self.stop.clicked.connect(self.stop_worker)
        actions.addWidget(self.stop)
        self.keys = QHBoxLayout()
        layout.addLayout(self.keys)
        self.key_buttons = []
        for key in ('Return', 'Escape', 'Tab', 'Left', 'Up', 'Down', 'Right'):
            button = QPushButton(key)
            button.clicked.connect(lambda _checked=False, value=key: self.command('key', key=value))
            self.keys.addWidget(button)
            self.key_buttons.append(button)
        keyboard = QHBoxLayout()
        layout.addLayout(keyboard)
        self.text = QLineEdit()
        self.text.setPlaceholderText('Type into the private display')
        self.text.setMaxLength(1000)
        self.text.returnPressed.connect(self.send_text)
        keyboard.addWidget(self.text, 1)
        self.type_text = QPushButton('Send text')
        self.type_text.clicked.connect(self.send_text)
        keyboard.addWidget(self.type_text)
        self.preview = VirtualScreen('The private display will appear here.')
        self.preview.setAccessibleName('Isolated graphical worker preview')
        self.preview.setFixedSize(600, 450)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.clicked.connect(lambda x, y: self.command('click', x=x, y=y))
        layout.addWidget(self.preview)
        self.status = QLabel('Choose a file from this project’s work folder.')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(750)
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        self.timer.start()

    def open_file(self):
        application, file_filter = self.application.currentData()
        path, _ = QFileDialog.getOpenFileName(self, 'Open a file in the private display', str(self.work), file_filter)
        if not path:
            return
        try:
            self.future = self.service.start(self.project, application, path)
            self.status.setText('Opening the private graphical display…')
        except (OSError, RuntimeError, ValueError) as error:
            self.status.setText(str(error)[:350])
        self.refresh()

    def stop_worker(self):
        self.service.stop(self.project)
        self.status.setText('Stopping the graphical worker…')

    def command(self, op, **args):
        if self.future is not None and not self.future.done():
            return False
        try:
            self.future = self.service.command(self.project, op, **args)
        except (OSError, RuntimeError, ValueError) as error:
            if op != 'screenshot':
                self.status.setText(str(error)[:350])
            return False
        return True

    def send_text(self):
        text = self.text.text()
        if text and (not text.isascii() or not text.isprintable()):
            self.status.setText('Enter printable ASCII characters for the virtual keyboard.')
        elif text and self.command('type', text=text):
            self.text.clear()

    def refresh(self):
        if self.future is not None and self.future.done():
            finished, self.future = self.future, None
            try:
                result = finished.result()
                if isinstance(result, bytes):
                    image = QPixmap()
                    if image.loadFromData(result, 'PNG'):
                        self.preview.setPixmap(image.scaled(self.preview.size(),
                                                           Qt.AspectRatioMode.KeepAspectRatio))
                elif result.get('ready'):
                    self.status.setText('Private display is running. Closing the preview leaves the worker open.')
            except (OSError, RuntimeError, ValueError) as error:
                self.status.setText(str(error)[:350])
        active = self.service.active(self.project)
        busy = self.service.busy(self.project)
        if self.was_active and not busy:
            self.preview.setText('The private display is closed.')
            self.status.setText('Graphical worker stopped.')
        self.was_active = active or self.was_active and busy
        self.open.setEnabled(not busy)
        self.application.setEnabled(not busy)
        self.stop.setEnabled(busy)
        self.text.setEnabled(active)
        self.type_text.setEnabled(active)
        for button in self.key_buttons:
            button.setEnabled(active)
        if active and self.future is None and self.isVisible():
            self.command('screenshot')
