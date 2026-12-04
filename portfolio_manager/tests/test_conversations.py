from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest

from portfolio_manager.accounts import Accounts
from portfolio_manager.conversations import Conversations
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.research import ResearchJobs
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

    def service(self, turn, *, native_turn=None):
        service = Conversations(self.coordinator, turn, native_turn=native_turn)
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

    def test_private_project_conversations_persist_without_automatic_private_disclosure(self):
        from portfolio_manager.communications import Communications
        from portfolio_manager.private_projects import PrivateProjects
        account = Accounts(self.coordinator).create('N-demo', 'Private account', 'Sensitive purpose')
        inbox = Communications(self.coordinator)
        self.addCleanup(inbox.executor.shutdown, wait=True)
        self.addCleanup(inbox.close)
        PrivateProjects(self.coordinator)
        ident = 'a' * 32
        with self.coordinator._database(write=True) as db:
            db.execute('''INSERT INTO private_account_projects
                (id,account_id,thread_key,title,due_date,state,notes,source_version)
                VALUES (?,?,NULL,?,?,?,?,?)''',
                       (ident, account, 'Secret client', '2030-01-01', 'working', 'Confidential notes', 'fixture'))
        prompts = []
        def turn(ident, stage, prompt, stop, emit, save):
            prompts.append(prompt)
            return {'summary': 'Planning response'}
        service = self.service(turn)
        selection = 'private-project:' + ident
        scope = service.scope(selection)
        chat = service.create(selection, 'Execution planning')
        service.send(chat, scope, 'Review the permitted task description I provide.')
        self.wait_for(service, chat, scope, 'complete')
        self.assertNotIn('Secret client', prompts[0])
        self.assertNotIn('Confidential notes', prompts[0])
        self.assertNotIn('Sensitive purpose', prompts[0])
        self.assertNotIn('2030-01-01', prompts[0])
        self.assertIn('not included automatically', prompts[0])
        self.assertEqual(service.list('account:' + account), [])
        restored = self.service(turn)
        self.assertEqual(restored.list(scope)[0]['id'], chat)
        self.assertEqual(restored.messages(chat, scope)[0]['reply'], 'Planning response')

    def test_native_followups_reuse_saved_thread_and_rebuild_requires_owner_request(self):
        calls = []

        def legacy(ident, stage, prompt, stop, emit, save):
            save('legacy-run-without-persistent-home')
            return {'summary': 'Legacy reply'}

        def native(conversation, thread, prompt, stop, emit, save):
            calls.append((conversation, thread, prompt))
            if len(calls) == 3:
                raise ValueError('Saved Codex thread is unavailable.')
            save(thread or ('native-rebuilt' if len(calls) == 4 else 'native-first'))
            return {'summary': 'Useful reply'}

        service = self.service(legacy)
        scope = service.scope(self.project)
        ident = service.create(self.project, 'Research')
        service.send(ident, scope, 'Legacy question')
        self.wait_for(service, ident, scope, 'complete')
        service.close()
        service.executor.shutdown(wait=True)
        service = self.service(legacy, native_turn=native)
        service.send(ident, scope, 'First upgraded question')
        self.wait_for(service, ident, scope, 'complete')
        service.close()
        service.executor.shutdown(wait=True)
        service = self.service(legacy, native_turn=native)
        service.send(ident, scope, 'Native follow-up')
        self.wait_for(service, ident, scope, 'complete')
        self.assertEqual(calls[0][:2], (ident, None))
        self.assertIn('Legacy question', calls[0][2])
        self.assertEqual(calls[1][:2], (ident, 'native-first'))
        self.assertNotIn('Legacy question', calls[1][2])
        self.assertNotIn('First upgraded question', calls[1][2])
        service.send(ident, scope, 'Interrupted follow-up')
        self.wait_for(service, ident, scope, 'failed')
        self.assertTrue(service.can_rebuild(ident, scope))
        self.assertFalse(service.can_rebuild(ident, service.scope(self.other)))
        service.rebuild_session(ident, scope)
        self.assertEqual(len(calls), 3)
        service.resume(ident, scope)
        saved = self.wait_for(service, ident, scope, 'complete')
        self.assertEqual(calls[3][:2], (ident, None))
        self.assertIn('Native follow-up', calls[3][2])
        self.assertEqual(saved[-1]['runtime_thread'], 'native-rebuilt')
        self.assertEqual(len(saved), 4)

    def test_interrupted_first_native_turn_resumes_the_same_thread_after_restart(self):
        calls = []
        started = threading.Event()

        def native(conversation, thread, prompt, stop, emit, save):
            calls.append((conversation, thread, prompt))
            save(thread or 'first-native-thread')
            if len(calls) == 1:
                started.set()
                if not stop.wait(5):
                    raise TimeoutError('The first turn was not stopped.')
                raise InterruptedError('Stopped after native thread creation.')
            return {'summary': 'Recovered first reply'}

        account = Accounts(self.coordinator).create('N-demo', 'Fixture franchise')
        selection = account.replace('-', ':', 1)
        service = self.service(lambda *_: self.fail('Legacy path used'), native_turn=native)
        scope = service.scope(selection)
        chat = service.create(selection, 'Management')
        service.send(chat, scope, 'Review the public opportunity.')
        self.assertTrue(started.wait(5))
        self.assertEqual(service.messages(chat, scope)[0]['runtime_thread'], 'first-native-thread')
        service.stop(chat, scope)
        self.wait_for(service, chat, scope, 'interrupted')
        self.assertTrue(service.can_rebuild(chat, scope))
        service.close()
        service.executor.shutdown(wait=True)

        restored = self.service(lambda *_: self.fail('Legacy path used'), native_turn=native)
        self.assertEqual(restored.list(scope)[0]['id'], chat)
        restored.resume(chat, scope)
        row, = self.wait_for(restored, chat, scope, 'complete')
        self.assertEqual(calls[0][:2], (chat, None))
        self.assertEqual(calls[1][:2], (chat, 'first-native-thread'))
        self.assertEqual(row['reply'], 'Recovered first reply')
        self.assertEqual(row['runtime_thread'], 'first-native-thread')
        self.assertEqual(len(restored.messages(chat, scope)), 1)

    def test_runtime_lease_rejects_a_second_owner_until_released(self):
        directory = self.repo.parent / 'disposable-conversation'
        directory.mkdir()
        with ResearchJobs._conversation_lease(directory):
            with self.assertRaisesRegex(ValueError, 'busy'):
                with ResearchJobs._conversation_lease(directory):
                    self.fail('A second owner opened the same native conversation.')
        with ResearchJobs._conversation_lease(directory):
            self.assertTrue((directory / 'session-lock.sqlite3').is_file())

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
                emit('CODEX_ACTIVITY', 'Searching public sources')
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
        self.assertEqual(service.messages(ident, scope)[0]['activity'], 'Searching public sources')
        service.stop(ident, scope)
        self.wait_for(service, ident, scope, 'interrupted')
        service.resume(ident, scope)
        row, = self.wait_for(service, ident, scope, 'complete')
        self.assertEqual(calls, [row['id'], row['id']])
        self.assertEqual(row['reply'], 'Resumed reply')
