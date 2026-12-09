"""Attachment regressions without network or hosted inference."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_manager.chat_attachments import (attachment_context, checked_attachments,
                                                file_attachment, image_attachment, image_inputs)

QT_PROCESS_ISOLATION = True


class AttachmentTests(unittest.TestCase):
    def test_text_and_image_import_and_limits(self):
        from PIL import Image
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'notes.txt'
            path.write_text('Fixture text', encoding='utf-8')
            text = file_attachment(path)
            self.assertEqual(text['data'], 'Fixture text')
            png = io.BytesIO()
            Image.new('RGBA', (20, 10), (0, 0, 0, 100)).save(png, format='PNG')
            image = image_attachment('fixture.png', png.getvalue())
            self.assertEqual(attachment_context([text, image]),
                             [{'name': 'notes.txt', 'kind': 'text', 'text': 'Fixture text'},
                              {'name': 'fixture.png', 'kind': 'image'}])
            self.assertTrue(image_inputs([text, image])[0]['url'].startswith('data:image/'))
            with self.assertRaisesRegex(ValueError, 'up to'):
                checked_attachments([text] * 7)
            with self.assertRaises(ValueError):
                checked_attachments([dict(name='secret.txt', kind='text', data='-----BEGIN PRIVATE KEY-----')])
            with self.assertRaises(ValueError):
                checked_attachments([dict(name='../../private.txt', kind='text', data='contents')])

    def test_clipboard_and_file_drop_are_real_attachments_and_clear(self):
        from PySide6.QtCore import QMimeData, QUrl
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from portfolio_manager.attachment_composer import AttachmentComposer
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'notes.txt'
            path.write_text('Fixture text', encoding='utf-8')
            composer = AttachmentComposer()
            urls = QMimeData()
            urls.setUrls([QUrl.fromLocalFile(str(path))])
            composer.editor.insertFromMimeData(urls)
            self.assertEqual(composer.entries()[0]['data'], 'Fixture text')
            image = QImage(12, 8, QImage.Format.Format_RGB32)
            image.fill(0xffaabbcc)
            mime = QMimeData()
            mime.setImageData(image)
            composer.editor.insertFromMimeData(mime)
            self.assertEqual([entry['kind'] for entry in composer.entries()], ['text', 'image'])
            self.assertEqual(composer.editor.toPlainText(), '')
            composer.files.setCurrentIndex(0)
            composer.remove.click()
            self.assertEqual([entry['kind'] for entry in composer.entries()], ['image'])
            plain = QMimeData()
            plain.setText('Normal paste')
            composer.editor.insertFromMimeData(plain)
            self.assertEqual(composer.editor.toPlainText(), 'Normal paste')
            composer.clear()
            self.assertEqual(composer.entries(), [])
            self.assertEqual(composer.editor.toPlainText(), '')
            composer.close()
