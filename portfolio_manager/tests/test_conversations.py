from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest

from portfolio_manager.accounts import Accounts
from portfolio_manager.conversations import Conversations
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.tests.test_runner import _record


class ConversationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.repo = root / 'repo'
        self.project = _record(self.repo, 'TEST-001').relative_to(self.repo).as_posix()
        self.other = _record(self.repo, 'TEST-002').relative_to(self.repo).as_posix()
        self.coordinator = Coordinator(self.repo, root / 'state.sqlite3')

    def service(self, turn):
        service = Conversations(self.coordinator, turn)
        self.addCleanup(lambda: service.executor.shutdown(wait=True))
        self.addCleanup(service.close)
        return service

    def wait_for(self, service, ident, scope, status):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            messages = service.messages(ident, scope)
            if messages and messages[-1]['status'] == status:
                return messages
            time.sleep(.03)
        self.fail(f'Conversation did not reach {status}. Last turn: {messages[-1:]!r}')

    def test_history_is_scoped_and_reconnects_in_new_controller(self):
        prompts = []
        def turn(ident, stage, prompt, stop, emit, save):
            prompts.append(prompt)
            save('remote-thread-' + str(len(prompts)))
            return {'summary': 'Useful answer'}
        service = self.service(turn)
        scope = service.scope(self.project)
        ident = service.create(self.project, 'Research')
        second = service.create(self.project, 'Verification')
        other_scope = service.scope(self.other)
        with self.assertRaisesRegex(ValueError, 'workspace'):
            service.send(ident, other_scope, 'Invalid cross-record question')
        self.assertEqual(service.messages(ident, other_scope), [])
        service.send(ident, scope, 'First question')
        first, = self.wait_for(service, ident, scope, 'complete')
        self.assertEqual(first['runtime_thread'], 'remote-thread-1')
        self.assertEqual(service.messages(second, scope), [])
        self.assertNotIn('TEST-002', prompts[0])
        service.close()
        service.executor.shutdown(wait=True)
        restored = self.service(turn)
        restored.send(ident, scope, 'Follow-up')
        self.assertEqual(len(self.wait_for(restored, ident, scope, 'complete')), 2)
        self.assertIn('First question', prompts[1])
        self.assertIn('Useful answer', prompts[1])

    def test_stop_and_retry_preserve_one_turn_and_account_privacy(self):
        account = Accounts(self.coordinator).create('N-demo', 'Account', 'Private reference')
        selection = account.replace('-', ':', 1)
        started = threading.Event()
        calls = []
        def turn(ident, stage, prompt, stop, emit, save):
            self.assertNotIn('Private reference', prompt)
            calls.append(ident)
            if len(calls) == 1:
                emit('CODEX_PROGRESS', 'Partial reply')
                started.set()
                if stop.wait(5):
                    raise InterruptedError('Stopped')
                raise TimeoutError('Cancellation was not received.')
            return {'summary': 'Resumed reply'}
        service = self.service(turn)
        scope = service.scope(selection)
        ident = service.create(selection, 'Management')
        service.send(ident, scope, 'What should I review next?')
        self.assertTrue(started.wait(5))
        self.assertEqual(service.messages(ident, scope)[0]['progress'], 'Partial reply')
        service.stop(ident, scope)
        self.wait_for(service, ident, scope, 'interrupted')
        service.resume(ident, scope)
        row, = self.wait_for(service, ident, scope, 'complete')
        self.assertEqual(calls, [row['id'], row['id']])
        self.assertEqual(row['reply'], 'Resumed reply')
