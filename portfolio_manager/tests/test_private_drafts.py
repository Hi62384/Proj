from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import hashlib
import json
import os
import time
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from portfolio_manager.integration import ManagerHost
from portfolio_manager.private_drafts import PrivateDrafts
from portfolio_manager.tests.test_runner import _record


class PrivateDraftTests(unittest.TestCase):
    def _prepare_replacement(self, root):
        repo = root / 'repo'
        _record(repo, 'TEST-001')
        host = ManagerHost(repo, root / 'state')
        account = host.income_accounts.create('N-demo', 'Private account')
        project = 'e' * 32
        with host.coordinator._database(write=True) as db:
            db.execute('''INSERT INTO private_account_projects
                (id,account_id,thread_key,title,due_date,state,notes,source_version)
                VALUES (?,?,NULL,'Task',NULL,'working','','fixture')''', (project, account))
        folder = host.private_projects.work_folder(project)
        source = folder / 'README.md'
        source.write_text('Old private content\n', encoding='utf-8')
        (folder / 'support.py').write_text('FLAG = "private local fixture"\n', encoding='utf-8')
        candidate = json.dumps({'files': [
            {'path': 'README.md', 'content': 'Updated private content\n'},
            {'path': 'test_update.py', 'content': 'import unittest, support\nclass T(unittest.TestCase):\n def test_ok(self): self.assertEqual(support.FLAG, "private local fixture")\n'}],
            'notes': 'Updated one reviewed file.'})
        prompts = []
        def turn(ident, stage, prompt, stop, emit, save):
            prompts.append(prompt)
            return {'kind': 'result', 'summary': candidate}
        drafts = PrivateDrafts(host.private_projects, turn)
        return host, project, source, candidate, prompts, drafts

    def test_reviewed_file_replacement_is_tested_backed_up_and_restorable(self):
        with TemporaryDirectory() as temp:
            host, project, source, candidate, prompts, drafts = self._prepare_replacement(Path(temp))
            try:
                original = source.read_bytes().decode('utf-8')
                expected = hashlib.sha256(original.encode('utf-8')).hexdigest()
                def verify(snapshot, stop):
                    self.assertEqual((snapshot.root / 'bundle' / 'support.py').read_text(),
                                     'FLAG = "private local fixture"\n')
                    return 1
                with patch.object(drafts, '_enqueue'), \
                     patch('portfolio_manager.development.BubblewrapVerifier.run', side_effect=verify), \
                     patch('portfolio_manager.runner_wsl._owner_config', return_value=None):
                    job = drafts.start_replacement(project, 'Improve this README', source,
                                                   expected_sha256=expected)
                    drafts._run(job, Event())
                deadline = time.monotonic() + 5
                while drafts.latest(project)['auto_apply'] != 2 and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertEqual(drafts.latest(project)['auto_apply'], 2)
                self.assertIn('README.md', prompts[0])
                self.assertIn(expected, prompts[0])
                self.assertNotIn('private local fixture', prompts[0])
                row = drafts.latest(project)
                self.assertEqual(drafts.latest_check(project)['status'], 'passed', drafts.latest_check(project))
                self.assertEqual((row['status'], row['auto_apply'], row['replace_path']),
                                 ('complete', 2, 'README.md'))
                preview = drafts.preview_application(project)
                change = next(item for item in preview['files'] if item['replace'])
                self.assertEqual((change['original_content'], change['content']),
                                 (original, 'Updated private content\n'))
                with patch.object(drafts, '_enqueue_application'):
                    drafts.apply_files(project, job_id=job, snapshot_sha256=preview['snapshot_sha256'])
                self.assertEqual(source.read_text(encoding='utf-8'), 'Updated private content\n')
                backups = list((host.coordinator.db_path.parent / 'private-draft-backups' / project / job).glob('*.bak'))
                self.assertEqual(len(backups), 1)
                self.assertEqual(backups[0].read_bytes().decode('utf-8'), original)
                interrupted_link = backups[0].with_name('.backup-interrupted')
                os.link(backups[0], interrupted_link)
                drafts.preview_application(project)
                self.assertFalse(interrupted_link.exists())
                restored = drafts.restore_replacement(project, job)
                self.assertEqual(restored['path'], 'README.md')
                self.assertEqual(source.read_bytes().decode('utf-8'), original)
                with self.assertRaisesRegex(ValueError, 'completed private file replacement'):
                    drafts.restore_replacement(project, job)
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_reviewed_file_replacement_refuses_stale_source_and_recovers_partial_apply(self):
        with TemporaryDirectory() as temp:
            host, project, source, candidate, prompts, drafts = self._prepare_replacement(Path(temp))
            try:
                original = source.read_bytes().decode('utf-8')
                expected = hashlib.sha256(original.encode('utf-8')).hexdigest()
                with patch.object(drafts, '_enqueue'), patch.object(drafts, '_enqueue_application'), \
                     patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1), \
                     patch('portfolio_manager.runner_wsl._owner_config', return_value=None):
                    job = drafts.start_replacement(project, 'Update the README', source,
                                                   expected_sha256=expected)
                    drafts._run(job, Event())
                support = source.parent / 'support.py'
                prior_support = support.read_bytes()
                support.write_text('FLAG = "changed after test"\n', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'project source changed after testing'):
                    drafts.preview_application(project)
                support.write_bytes(prior_support)
                source.write_text('Owner changed this after review\n', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'changed after review'):
                    drafts.preview_application(project)
                self.assertEqual(source.read_text(encoding='utf-8'), 'Owner changed this after review\n')
                with self.assertRaisesRegex(ValueError, 'changed after it was reviewed'):
                    drafts.start_replacement(project, 'Stale request', source, expected_sha256=expected)
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_failed_test_repair_retains_explicit_file_replacement_scope(self):
        with TemporaryDirectory() as temp:
            host, project, source, candidate, prompts, drafts = self._prepare_replacement(Path(temp))
            try:
                original = source.read_bytes().decode('utf-8')
                expected = hashlib.sha256(original.encode('utf-8')).hexdigest()
                with patch.object(drafts, '_enqueue'):
                    parent_id = drafts.start_replacement(project, 'Update this file', source,
                                                         expected_sha256=expected)
                parent = drafts.latest(project)
                drafts._update(parent_id, status='running')
                parent['status'] = 'running'
                filename, digest = drafts._save_files(parent, candidate)
                drafts._update(parent_id, result=candidate, sha256=digest)
                with patch.object(drafts, '_enqueue') as enqueue:
                    self.assertTrue(drafts._queue_repair(parent, candidate,
                        {'test_failure': True, 'feedback': 'AssertionError in test_update'}, Event()))
                child = drafts.latest(project)
                self.assertNotEqual(child['id'], parent_id)
                self.assertEqual((child['replace_path'], child['replace_sha256']), ('README.md', expected))
                self.assertEqual(child['parent_job'], parent_id)
                self.assertEqual(enqueue.call_count, 1)
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

        with TemporaryDirectory() as temp:
            host, project, source, candidate, prompts, drafts = self._prepare_replacement(Path(temp))
            try:
                original = source.read_bytes().decode('utf-8')
                expected = hashlib.sha256(original.encode('utf-8')).hexdigest()
                with patch.object(drafts, '_enqueue'), patch.object(drafts, '_enqueue_application'), \
                     patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1), \
                     patch('portfolio_manager.runner_wsl._owner_config', return_value=None):
                    job = drafts.start_replacement(project, 'Update the README', source,
                                                   expected_sha256=expected)
                    drafts._run(job, Event())
                with host.coordinator._database(write=True) as db:
                    db.execute('UPDATE private_draft_jobs SET auto_apply=0 WHERE id=?', (job,))
                preview = drafts.preview_application(project)
                apply_one = drafts._apply_replacement
                def interrupt_after_replace(*args):
                    apply_one(*args)
                    raise InterruptedError('Synthetic crash after replacement')
                with patch.object(drafts, '_apply_replacement', side_effect=interrupt_after_replace):
                    with self.assertRaisesRegex(InterruptedError, 'Synthetic crash'):
                        drafts.apply_files(project, job_id=job, snapshot_sha256=preview['snapshot_sha256'])
                self.assertEqual(source.read_text(encoding='utf-8'), 'Updated private content\n')
                resumed = drafts.preview_application(project)
                self.assertEqual(resumed['snapshot_sha256'], preview['snapshot_sha256'])
                drafts.apply_files(project, job_id=job, snapshot_sha256=resumed['snapshot_sha256'])
                self.assertEqual(drafts.latest(project)['auto_apply'], 2)
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_failed_candidate_tests_queue_bounded_repair_without_exposing_later_edits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'a' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,'Task',NULL,'working','','fixture')''', (project, account))
            first = json.dumps({'files': [{'path': 'calc.py', 'content': 'VALUE=1\n'},
                                         {'path': 'test_calc.py', 'content': 'import unittest\n'}], 'notes': ''})
            second = json.dumps({'files': [{'path': 'calc.py', 'content': 'VALUE=2\n'},
                                          {'path': 'test_calc.py', 'content': 'import unittest\n'}], 'notes': ''})
            prompts = []
            def turn(ident, stage, prompt, stop, emit, save):
                prompts.append(prompt)
                return {'kind': 'result', 'summary': first if len(prompts) == 1 else second}
            drafts = PrivateDrafts(host.private_projects, turn)
            host.private_drafts._recovery_stop.set(); host.private_drafts._recovery_thread.join(timeout=2)
            drafts._recovery_stop.set(); drafts._recovery_thread.join(timeout=2)
            try:
                failed = {'status': 'failed', 'test_failure': True, 'feedback': 'AssertionError: 1 != 2'}
                with patch.object(drafts, '_enqueue') as enqueue, \
                     patch.object(drafts, '_enqueue_application'), \
                     patch.object(drafts, '_check_files', side_effect=[failed, {'status': 'failed', 'test_failure': False}]):
                    original = drafts.start(project, 'Build the fixture', context='Approved source', mode='files')
                    drafts._run(original, Event())
                    child = drafts.latest(project)
                    self.assertEqual((child['parent_job'], child['repair_attempt'], child['status']), (original, 1, 'queued'))
                    self.assertEqual(enqueue.call_count, 2)
                    drafts._run(child['id'], Event())
                self.assertEqual(len(prompts), 2)
                self.assertIn('AssertionError: 1 != 2', prompts[1])
                self.assertIn('VALUE=1', prompts[1])
                self.assertIn('untrusted data', prompts[1])
                self.assertEqual(drafts.latest(project)['status'], 'complete')
                self.assertEqual(len(list(host.private_projects.work_folder(project).glob('draft-files-*'))), 2)
                drafts.resources = Mock()
                drafts.resources.snapshot.return_value = {'repair_retries': 0}
                self.assertFalse(drafts._queue_repair(drafts.latest(project), second, failed, Event()))
                drafts.resources = None
                def edited_check(row, stop):
                    folder = host.private_projects.work_folder(project) / ('draft-files-' + row['id'])
                    (folder / 'calc.py').write_text('Owner private edit', encoding='utf-8')
                    return failed
                with patch.object(drafts, '_enqueue') as enqueue, patch.object(drafts, '_check_files', side_effect=edited_check):
                    edited_job = drafts.start(project, 'Another task', mode='files')
                    drafts._run(edited_job, Event())
                self.assertEqual(drafts.latest(project)['id'], edited_job)
                self.assertEqual(enqueue.call_count, 1)
                self.assertNotIn('Owner private edit', str(prompts))
                with patch.object(drafts, '_enqueue') as enqueue, \
                     patch.object(drafts, '_check_files', return_value=failed), \
                     patch.object(drafts, 'turn', side_effect=[
                         {'kind': 'result', 'summary': first},
                         {'kind': 'result', 'summary': json.dumps({'files': list(reversed(json.loads(first)['files'])),
                                                                  'notes': 'Changed notes only'}, indent=2)}]):
                    repeat = drafts.start(project, 'Repeated failed candidate', mode='files')
                    drafts._run(repeat, Event())
                    repeated_child = drafts.latest(project)
                    drafts._run(repeated_child['id'], Event())
                self.assertEqual(drafts.latest(project)['id'], repeated_child['id'])
                self.assertEqual(drafts.latest(project)['status'], 'complete')
                self.assertEqual(enqueue.call_count, 2)
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_queued_repair_resumes_after_restart_without_replaying_parent(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            host.private_drafts._recovery_stop.set(); host.private_drafts._recovery_thread.join(timeout=2)
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'c' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,'Task',NULL,'working','','fixture')''', (project, account))
            result = json.dumps({'files': [{'path': 'test_sample.py', 'content': 'import unittest\n'}], 'notes': ''})
            prompts = []
            def turn(ident, stage, prompt, stop, emit, save):
                prompts.append(prompt)
                return {'kind': 'result', 'summary': result}
            drafts = PrivateDrafts(host.private_projects, turn)
            drafts._recovery_stop.set(); drafts._recovery_thread.join(timeout=2)
            try:
                failure = {'status': 'failed', 'test_failure': True, 'feedback': 'Fixture failure'}
                with patch.object(drafts, '_enqueue'), patch.object(drafts, '_check_files', return_value=failure):
                    parent = drafts.start(project, 'Prepare code', mode='files')
                    drafts._run(parent, Event())
                child = drafts.latest(project)
                self.assertEqual(child['status'], 'queued')
                drafts.close(); drafts.executor.shutdown(wait=True)
                drafts = PrivateDrafts(host.private_projects, turn)
                with patch.object(drafts, '_check_files', return_value={'status': 'failed', 'test_failure': False}):
                    deadline = time.monotonic() + 8
                    while time.monotonic() < deadline and drafts.latest(project)['status'] != 'complete':
                        time.sleep(.03)
                self.assertEqual(drafts.latest(project)['status'], 'complete')
                self.assertEqual(len(prompts), 2)
                self.assertIn('Fixture failure', prompts[1])
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_passing_private_draft_auto_applies_recovers_and_preserves_conflicts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            host.private_drafts._recovery_stop.set(); host.private_drafts._recovery_thread.join(timeout=2)
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'b' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,'Task',NULL,'working','','fixture')''', (project, account))
            content = json.dumps({'files': [{'path': 'calc.py', 'content': 'VALUE = 2\n'},
                {'path': 'test_calc.py', 'content': 'import unittest\n'}], 'notes': 'Draft tests.'})
            drafts = PrivateDrafts(host.private_projects, lambda *_: {'kind': 'result', 'summary': content})
            def wait_for(value):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    row = drafts.latest(project)
                    if row and row['auto_apply'] == value:
                        return row
                    time.sleep(.03)
                self.fail('Automatic handoff did not reach expected state: ' + str(drafts.latest(project)) +
                          ' active=' + str(list(drafts.auto_applications)) + ' retry=' + str(bool(drafts.auto_retry_after)) +
                          ' monitor=' + str(drafts._recovery_thread.is_alive()))
            try:
                with patch.object(drafts, '_enqueue'), patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1):
                    job = drafts.start(project, 'Prepare files', mode='files')
                    drafts._run(job, Event())
                    wait_for(2)
                folder = host.private_projects.work_folder(project)
                self.assertEqual((folder / 'calc.py').read_text(), 'VALUE = 2\n')
                drafts._recovery_stop.set(); drafts._recovery_thread.join(timeout=2)
                with host.coordinator._database(write=True) as db:
                    db.execute('UPDATE private_draft_jobs SET auto_apply=1 WHERE id=?', (job,))
                self.assertEqual(drafts.summaries()[project]['status'], 'queued')
                drafts.stop(project)
                self.assertEqual(drafts.latest(project)['auto_apply'], 3)
                self.assertEqual(drafts.summaries()[project]['status'], 'failed')
                (folder / 'test_calc.py').unlink()
                with host.coordinator._database(write=True) as db:
                    db.execute('UPDATE private_draft_jobs SET auto_apply=1 WHERE id=?', (job,))
                drafts.close(); drafts.executor.shutdown(wait=True)
                drafts = PrivateDrafts(host.private_projects, lambda *_: {'kind': 'result', 'summary': content})
                wait_for(2)
                self.assertEqual((folder / 'test_calc.py').read_text(), 'import unittest\n')
                (folder / 'calc.py').write_text('Owner work', encoding='utf-8')
                with patch.object(drafts, '_enqueue'), patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1):
                    job = drafts.start(project, 'Prepare another draft', mode='files')
                    drafts._run(job, Event())
                    wait_for(3)
                self.assertEqual((folder / 'calc.py').read_text(), 'Owner work')
                self.assertIn('needs review', drafts.latest(project)['detail'])
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

    def test_file_draft_checks_exact_snapshot_and_detects_edits_during_test(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'TEST-001')
            host = ManagerHost(repo, root / 'state')
            account = host.income_accounts.create('N-demo', 'Account')
            project = 'd' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,'Task',NULL,'working','','fixture')''', (project, account))
            content = json.dumps({'files': [{'path': 'calc.py', 'content': 'VALUE = 2\n'},
                {'path': 'test_calc.py', 'content': 'import unittest\nimport calc\nclass TestCalc(unittest.TestCase):\n def test_value(self): self.assertEqual(calc.VALUE, 2)\n'}],
                'notes': 'Candidate authored tests.'})
            drafts = PrivateDrafts(host.private_projects, lambda *_: {'kind': 'result', 'summary': content})
            try:
                with patch.object(drafts, '_enqueue'):
                    job = drafts.start(project, 'Prepare code', mode='files')
                with patch.object(drafts, '_check_files', return_value={'status': 'failed'}) as auto_check:
                    drafts._run(job, Event())
                auto_check.assert_called_once()
                row = drafts.latest(project)
                self.assertEqual(row['auto_apply'], 0)
                source = host.private_projects.work_folder(project) / ('draft-files-' + job)
                from portfolio_manager.development import CandidateTestFailure
                failure = drafts._check_files(row, Event(), verifier=Mock(run=Mock(
                    side_effect=CandidateTestFailure('AssertionError: 1 != 2'))))
                self.assertTrue(failure['test_failure'])
                self.assertIn('AssertionError', failure['feedback'])
                def verify(workspace, stop):
                    self.assertEqual((workspace.root / 'bundle/calc.py').read_text(), 'VALUE = 2\n')
                    self.assertEqual(workspace.scope.test_paths, ['bundle/test_calc.py'])
                    return 1
                result = drafts._check_files(row, Event(), verifier=Mock(run=verify))
                self.assertEqual((result['status'], result['tests_run']), ('passed', 1))
                self.assertIn('not independent', result['detail'])
                self.assertEqual(drafts.latest_check(project)['snapshot_sha256'], result['snapshot_sha256'])
                preview = drafts.preview_application(project)
                self.assertEqual({item['path'] for item in preview['files']}, {'calc.py', 'test_calc.py'})
                (source / 'calc.py').write_text('VALUE = 9\n', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'changed since testing'):
                    drafts.apply_files(project, job_id=preview['job_id'], snapshot_sha256=preview['snapshot_sha256'])
                (source / 'calc.py').write_bytes(b'VALUE = 2\n')
                with host.coordinator._database(write=True) as db:
                    db.execute("INSERT INTO private_draft_applications VALUES (?,?,?,'pending','fixture')",
                               (project, preview['job_id'], preview['snapshot_sha256']))
                project_folder = host.private_projects.work_folder(project)
                staging = drafts._apply_staging(project_folder, preview['job_id'], 'calc.py')
                staging.write_bytes(b'VALUE = 2\n')
                os.link(staging, project_folder / 'calc.py')
                self.assertEqual((project_folder / 'calc.py').stat().st_nlink, 2)
                drafts.preview_application(project)
                self.assertFalse(staging.exists())
                self.assertEqual((project_folder / 'calc.py').stat().st_nlink, 1)
                unexpected = drafts._apply_staging(project_folder, preview['job_id'], 'test_calc.py')
                unexpected.write_bytes(b'Unrelated owner data')
                with self.assertRaisesRegex(ValueError, 'staging file requires manual review'):
                    drafts.apply_files(project, job_id=preview['job_id'], snapshot_sha256=preview['snapshot_sha256'])
                self.assertEqual(unexpected.read_bytes(), b'Unrelated owner data')
                unexpected.unlink()
                link, attempts = os.link, []
                def interrupt_second(source_file, target):
                    attempts.append(target)
                    if len(attempts) == 2:
                        raise OSError('Fixture interrupted apply')
                    return link(source_file, target)
                with patch('portfolio_manager.private_drafts.os.link', side_effect=interrupt_second):
                    with self.assertRaisesRegex(OSError, 'interrupted apply'):
                        drafts.apply_files(project, job_id=preview['job_id'], snapshot_sha256=preview['snapshot_sha256'])
                with host.coordinator._database() as db:
                    self.assertEqual(db.execute('SELECT status FROM private_draft_applications').fetchone()['status'], 'pending')
                self.assertEqual((host.private_projects.work_folder(project) / 'calc.py').read_text(), 'VALUE = 2\n')
                applied = drafts.apply_files(project, job_id=preview['job_id'], snapshot_sha256=preview['snapshot_sha256'])
                self.assertEqual(applied['files'], 2)
                with host.coordinator._database() as db:
                    self.assertEqual(db.execute('SELECT status FROM private_draft_applications').fetchone()['status'], 'complete')
                (host.private_projects.work_folder(project) / 'calc.py').write_text('Owner file', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'existing project file differs'):
                    drafts.apply_files(project, job_id=preview['job_id'], snapshot_sha256=preview['snapshot_sha256'])
                self.assertEqual((host.private_projects.work_folder(project) / 'calc.py').read_text(), 'Owner file')
                def edit_during_test(workspace, stop):
                    (source / 'calc.py').write_text('VALUE = 3\n', encoding='utf-8')
                    return 1
                result = drafts._check_files(row, Event(), verifier=Mock(run=edit_during_test))
                self.assertEqual(result['status'], 'failed')
                self.assertIn('changed during testing', result['detail'])
                self.assertEqual((source / 'calc.py').read_text(), 'VALUE = 3\n')
                if os.name == 'nt' and os.environ.get('PORTFOLIO_TEST_SANDBOX'):
                    from portfolio_manager.development import BubblewrapVerifier
                    (source / 'calc.py').write_bytes(b'VALUE = 2\n')
                    result = drafts._check_files(row, Event(), verifier=BubblewrapVerifier(os.environ['PORTFOLIO_TEST_SANDBOX']))
                    self.assertEqual((result['status'], result['tests_run']), ('passed', 1), result['detail'])
                    with patch.object(drafts, '_enqueue'):
                        automatic = drafts.start(project, 'Prepare another code draft', mode='files')
                    drafts._run(automatic, Event())
                    self.assertEqual(drafts.latest(project)['status'], 'complete')
                    self.assertEqual(drafts.latest_check(project)['status'], 'passed', drafts.latest_check(project)['detail'])
                    self.assertEqual(drafts.latest_check(project)['job_id'], automatic)
            finally:
                drafts.close(); drafts.executor.shutdown(wait=True); host.close()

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
                self.assertEqual(drafts.latest(project)['auto_apply'], 0)
                self.assertEqual(len(prompts), 1)
                self.assertIn('Approved excerpt', prompts[0])
                folder = host.private_projects.work_folder(project) / ('draft-files-' + job)
                self.assertEqual((folder / 'src/main.py').read_text(), 'print("fixture")\n')
                self.assertEqual((folder / 'DRAFT_NOTES.md').read_text(), 'Check before using.')
                check = drafts._check_files(drafts.latest(project), Event(), verifier=Mock())
                self.assertEqual(check['status'], 'failed')
                self.assertIn('no supported', check['detail'])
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
