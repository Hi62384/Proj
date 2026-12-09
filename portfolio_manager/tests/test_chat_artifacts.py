"""Chat attachments and project work are scoped, recoverable, and bounded."""
import io
from pathlib import Path
import threading
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from portfolio_manager.accounts import Accounts
from portfolio_manager.chat_artifacts import ChatArtifacts, capture_inputs, record_chat_root
from portfolio_manager.chat_work import ProjectChatWork
from portfolio_manager.conversations import Conversations
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record


class ChatArtifactTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / 'repo'
        legacy = _record(self.repo, 'TEST-001')
        folder = legacy.parent.parent / 'test-001'
        (folder / 'work').mkdir(parents=True)
        legacy.rename(folder / 'project.md')
        self.selection = (folder / 'project.md').relative_to(self.repo).as_posix()
        self.other = _record(self.repo, 'TEST-002')
        self.coordinator = Coordinator(self.repo, self.root / 'state' / 'state.sqlite3')
        self.turn = 'a' * 32

    def test_inputs_are_copied_and_digest_checked(self):
        from PIL import Image
        buffer = io.BytesIO()
        Image.new('RGB', (20, 12), 'blue').save(buffer, format='PNG')
        source = self.root / 'input.txt'
        source.write_text('Review this attachment', encoding='utf-8')
        entries = capture_inputs(self.coordinator, self.selection, self.turn, [
            {'name': 'input.txt', 'path': str(source)}, {'name': 'Screenshot.png', 'data': buffer.getvalue()}])
        artifacts = ChatArtifacts(self.coordinator, self.selection, self.turn, entries)
        self.assertEqual(record_chat_root(self.coordinator, self.selection), (self.repo / self.selection).parent / '.chat')
        source.write_text('External edit', encoding='utf-8')
        items = artifacts.input_items()
        self.assertIn('Review this attachment', items[0]['text'])
        self.assertEqual(items[-1]['type'], 'image')
        self.assertTrue(items[-1]['url'].startswith('data:image/'))
        with self.assertRaises(ValueError):
            ChatArtifacts(self.coordinator, self.other.relative_to(self.repo).as_posix(), self.turn, entries).input_items()
        artifacts.output({'name': 'reply.md', 'content': 'A local answer'})
        output = next(f for f in artifacts.files() if f['direction'] == 'Codex')
        self.assertEqual(Path(output['path']).read_text(encoding='utf-8'), 'A local answer')
        with self.assertRaises(ValueError):
            artifacts.output({'name': '../escape.md', 'content': 'not allowed'})
        with self.assertRaises(ValueError):
            artifacts.output({'name': 'reply.md', 'content': 'overwrite'})
        Path(artifacts.files()[0]['path']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            artifacts.input_items()

    def test_unsupported_and_sensitive_inputs_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            capture_inputs(self.coordinator, self.selection, self.turn, [{'name': 'program.exe', 'data': b'program'}])
        entries = capture_inputs(self.coordinator, self.selection, self.turn, [
            {'name': 'notes.txt', 'data': b'-----BEGIN PRIVATE KEY-----\nexample'}])
        with self.assertRaises(ValueError):
            ChatArtifacts(self.coordinator, self.selection, self.turn, entries).input_items()

    def test_franchise_attachment_capture_does_not_reenter_write_transaction(self):
        ident = Accounts(self.coordinator).create('N-demo', 'Fixture account')
        selection = ident.replace('-', ':', 1)
        def fake_native(chat, thread, prompt, stop, emit, save, **options):
            self.assertFalse(options['project_work'])
            artifacts = ChatArtifacts(self.coordinator, options['selection'], options['turn_id'], options['attachments'])
            self.assertIn('File content', artifacts.input_items()[0]['text'])
            save('fixture-thread')
            return {'summary': 'Read it'}
        service = Conversations(self.coordinator, None, native_turn=fake_native, artifact_turn=fake_native)
        self.addCleanup(service.executor.shutdown, wait=True)
        self.addCleanup(service.close)
        scope = service.scope(selection)
        chat = service.create(selection, 'Research')
        service.send(chat, scope, '', attachments=[{'name': 'note.txt', 'data': b'File content'}])
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            row = service.messages(chat, scope)[-1]
            if row['status'] not in {'running', 'queued'}:
                self.assertEqual(row['status'], 'complete', row['detail'])
                self.assertEqual(row['reply'], 'Read it')
                return
            time.sleep(.03)
        self.fail('Attachment turn did not settle.')

    def test_project_work_is_local_hash_checked_and_recoverable(self):
        staging = self.root / 'staging'
        staging.mkdir()
        stop = threading.Event()
        work = ProjectChatWork(self.coordinator, self.selection, stop, staging)
        original = (self.repo / self.selection).read_bytes()
        def call(op, path='', content='', sha=''):
            return work.call(dict(operation=op, path=path, content=content, sha256=sha))
        self.assertFalse(call('read', 'sample.py')['exists'])
        first = call('write', 'sample.py', 'value = 1\n', 'new')
        self.assertIn('sample.py', call('list')['paths'])
        self.assertEqual(call('read', 'sample.py')['sha256'], first['sha256'])
        with self.assertRaises(ValueError):
            call('write', 'sample.py', 'stale', 'new')
        call('write', 'sample.py', 'value = 2\n', first['sha256'])
        self.assertTrue(any(p.read_bytes() == b'value = 1\n' for p in (staging / 'backups').iterdir()))
        with self.assertRaises(ValueError):
            call('write', '../project.md', 'invalid', 'new')
        with self.assertRaises(ValueError):
            call('write', 'PROJECT.md', 'invalid', 'new')
        call('write', 'test_sample.py', 'def test_example():\n    assert True\n', 'new')
        self.assertIn('PASS', call('check', 'sample.py')['result'])
        def verifier(_, workspace, stopped):
            self.assertEqual(workspace.scope.test_paths, ('source/test_sample.py',))
            self.assertEqual((workspace.root / 'source' / 'sample.py').read_text(encoding='utf-8'), 'value = 2\n')
            self.assertFalse((workspace.root / 'project.md').exists())
            return 1
        with patch('portfolio_manager.chat_work.BubblewrapVerifier.run', autospec=True, side_effect=verifier):
            self.assertEqual(call('test')['tests_run'], 1)
        self.assertEqual((self.repo / self.selection).read_bytes(), original)
        self.assertFalse((self.other.parent / 'sample.py').exists())
        stop.set()
        with self.assertRaises(InterruptedError):
            call('write', 'late.txt', 'not allowed', 'new')


try:
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, 'PySide6 is required')
class ClipboardAttachmentTests(unittest.TestCase):
    def test_image_paste_and_file_drop_remain_attachments_not_text(self):
        from portfolio_manager.chat_input import AttachmentEdit, ChatAttachments
        app = QApplication.instance() or QApplication([])
        editor = AttachmentEdit()
        attachments = ChatAttachments(editor)
        attachments.set_scope('first')
        mime = QMimeData()
        image = QImage(16, 16, QImage.Format.Format_RGB32)
        image.fill(0xff336699)
        mime.setImageData(image)
        self.assertTrue(editor.canInsertFromMimeData(mime))
        editor.insertFromMimeData(mime)
        self.assertEqual(attachments.pending[0]['name'], 'Screenshot.png')
        self.assertEqual(editor.toPlainText(), '')
        with TemporaryDirectory() as temp:
            file = Path(temp) / 'notes.txt'
            file.write_text('Notes', encoding='utf-8')
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(file))])
            editor.insertFromMimeData(mime)
            self.assertEqual(len(attachments.pending), 2)
            attachments.set_scope('second')
            self.assertEqual(attachments.pending, [])
            attachments.set_scope('first')
            self.assertEqual(len(attachments.pending), 2)
            attachments.list.setCurrentRow(0)
            attachments._remove()
            self.assertEqual(attachments.pending[0]['name'], 'notes.txt')
        attachments.close()
        editor.close()


QT_PROCESS_ISOLATION = True
