from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import json
import os
import time
import unittest
from unittest.mock import patch

from portfolio_manager.integration import ManagerHost
from portfolio_manager.private_drafts import PrivateDrafts
from portfolio_manager.tests.test_runner import _record


class PrivateDraftTests(unittest.TestCase):
    def test_private_file_bundle_recovers_without_reinference_or_overwrite(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'f' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,'Task',NULL,'working','','fixture')''', (project, account))
            prompts = []
            result = json.dumps({'files': [{'path': 'src/main.py', 'content': 'print("fixture")\n'},
                                           {'path': 'README.md', 'content': 'Unverified fixture'}],
                                 'notes': 'Check before using.'})
            def turn(ident, stage, prompt, stop, emit, save):
                prompts.append(prompt)
                return {'kind': 'result', 'summary': result}
            drafts = PrivateDrafts(host.private_projects, turn)
            try:
                with patch.object(drafts, '_enqueue'):
                    job = drafts.start(project, 'Prepare a small program', context='Approved excerpt', mode='files')
                link, calls = os.link, []
                def interrupt_second(source, target):
                    calls.append(target)
                    if len(calls) == 2:
                        raise InterruptedError('Fixture interruption')
                    return link(source, target)
                with patch('portfolio_manager.private_drafts.os.link', side_effect=interrupt_second):
                    drafts._run(job, Event())
                self.assertEqual(drafts.latest(project)['status'], 'interrupted')
                partial = host.private_projects.work_folder(project) / ('draft-files-' + job)
                self.assertEqual((partial / 'DRAFT_NOTES.md').read_text(), 'Check before using.')
                drafts._run(job, Event())
                self.assertEqual(drafts.latest(project)['status'], 'complete')
                self.assertEqual(len(prompts), 1)
                self.assertIn('Approved excerpt', prompts[0])
                folder = host.private_projects.work_folder(project) / ('draft-files-' + job)
                self.assertEqual((folder / 'src/main.py').read_text(), 'print("fixture")\n')
                self.assertEqual((folder / 'DRAFT_NOTES.md').read_text(), 'Check before using.')
                (folder / 'src/main.py').write_text('Owner edit', encoding='utf-8')
                drafts._run(job, Event())
                self.assertEqual(drafts.latest(project)['status'], 'failed')
                self.assertEqual((folder / 'src/main.py').read_text(), 'Owner edit')
                invalid = json.dumps({'files': [{'path': '../outside.py', 'content': 'bad'}], 'notes': ''})
                with self.assertRaisesRegex(ValueError, 'outside the permitted scope'):
                    drafts._save_files({'id': 'c' * 32, 'project_id': project}, invalid)
                self.assertFalse((root / 'outside.py').exists())
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_reviewed_source_is_project_scoped_and_snapshotted_for_resume(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'e' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,?,NULL,'working','','fixture')''', (project, account, 'Task'))
            prompts = []
            def turn(ident, stage, prompt, stop, emit, save):
                prompts.append(prompt)
                return {'kind': 'result', 'summary': 'Revised draft'}
            drafts = PrivateDrafts(host.private_projects, turn)
            try:
                folder = host.private_projects.work_folder(project)
                source = folder / 'draft.md'
                source.write_text('Approved original', encoding='utf-8')
                outside = root / 'outside.txt'; outside.write_text('Not permitted', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'inside this private project'):
                    drafts.project_text(project, outside)
                excerpt = drafts.project_text(project, source)
                with patch.object(drafts, '_enqueue'):
                    job = drafts.start(project, 'Revise this', context=excerpt)
                source.write_text('Later private change', encoding='utf-8')
                drafts._run(job, Event())
                self.assertEqual(drafts.latest(project)['status'], 'complete')
                self.assertIn('Approved original', prompts[0])
                self.assertNotIn('Later private change', prompts[0])
                self.assertIn('untrusted data', prompts[0])
                self.assertEqual(source.read_text(encoding='utf-8'), 'Later private change')
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_private_draft_is_scoped_and_saved_once_after_interruption(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            account = host.income_accounts.create('N-demo', 'Private account', 'Secret account purpose')
            project = 'a' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,?,?,?,?,?)''',
                    (project, account, 'Private client', None, 'working', 'Secret project notes', 'fixture'))
            prompts = []
            def turn(ident, stage, prompt, stop, emit, save):
                prompts.append(prompt)
                return {'kind': 'result', 'summary': 'Useful local draft'}
            drafts = PrivateDrafts(host.private_projects, turn)
            try:
                with patch.object(drafts, '_enqueue'):
                    job = drafts.start(project, 'Prepare an approved short outline.')
                with patch.object(drafts, '_save', side_effect=InterruptedError('Fixture interruption')):
                    drafts._run(job, Event())
                row = drafts.latest(project)
                self.assertEqual(row['status'], 'interrupted')
                self.assertEqual(row['result'], 'Useful local draft')
                self.assertNotIn('Secret project notes', prompts[0])
                self.assertNotIn('Private client', prompts[0])
                self.assertNotIn('Secret account purpose', prompts[0])
                self.assertIn('approved short outline', prompts[0])
                drafts.close(); drafts.executor.shutdown(wait=True)
                drafts = PrivateDrafts(host.private_projects, turn)
                drafts.resume(project)
                deadline = time.monotonic() + 5
                while drafts.latest(project)['status'] in {'queued', 'running'} and time.monotonic() < deadline:
                    time.sleep(.02)
                drafts._run(job, Event())
                row = drafts.latest(project)
                self.assertEqual(row['status'], 'complete')
                self.assertEqual(len(prompts), 1)
                files = list(host.private_projects.work_folder(project).glob('draft-*.md'))
                self.assertEqual(len(files), 1)
                self.assertEqual(files[0].read_text(encoding='utf-8'), 'Useful local draft\n')
                self.assertFalse(files[0].is_relative_to(repo))
                files[0].write_text('Owner edits', encoding='utf-8')
                drafts._run(job, Event())
                self.assertEqual(drafts.latest(project)['status'], 'failed')
                self.assertEqual(files[0].read_text(encoding='utf-8'), 'Owner edits')
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_duplicate_live_job_and_cancel_are_scoped(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'b' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,?,NULL,'working','','fixture')''', (project, account, 'Task'))
            started = Event()
            def turn(ident, stage, prompt, stop, emit, save):
                started.set()
                stop.wait(5)
                raise InterruptedError('Stopped by owner')
            drafts = PrivateDrafts(host.private_projects, turn)
            try:
                drafts.start(project, 'Prepare a draft')
                self.assertTrue(started.wait(5))
                with self.assertRaisesRegex(ValueError, 'already has'):
                    drafts.start(project, 'Duplicate')
                drafts.stop(project)
                deadline = time.monotonic() + 5
                while drafts.latest(project)['status'] in {'queued', 'running'} and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertEqual(drafts.latest(project)['status'], 'interrupted')
                self.assertEqual(list(host.private_projects.work_folder(project).glob('draft-*.md')), [])
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()
