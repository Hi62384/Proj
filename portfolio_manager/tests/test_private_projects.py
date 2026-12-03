"""Private assignment conversion, updates, and local work isolation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from unittest.mock import patch

from portfolio_manager.communications import _message
from portfolio_manager.finances import SCALE
from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_communications import FOLLOWUP, ORIGINAL
from portfolio_manager.tests.test_runner import _record


class PrivateProjectTests(unittest.TestCase):
    def test_missing_assignment_deadline_uses_configured_planning_date_and_cannot_be_cleared(self):
        from datetime import datetime, timedelta, timezone

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            (repo / 'business_portfolio/.research_prompt_days').write_text('9', encoding='utf-8')
            host = ManagerHost(repo, root / 'state')
            self.addCleanup(host.close)
            owner = host.income_accounts.create('N-demo', 'Fixture')
            original = _message(ORIGINAL, 'private-source', '1:1')
            host.communications.fetcher = lambda *args: [original]
            host.communications.check(owner, 'mail.example.test', 'owner@example.test',
                                      'INBOX', 'synthetic').result(timeout=5)
            ident = host.communications.save_assignment(owner, original[0], 'Undated assignment', '',
                                                        create_project=True)
            current = host.private_projects.get(ident)
            expected = (datetime.now(timezone.utc).date() + timedelta(days=9)).isoformat()
            self.assertEqual(current['due_date'], expected)
            self.assertEqual(current['deadline_source'], 'planning')
            self.assertEqual(current['deadline_timezone'], 'UTC')
            self.assertIsNone(current['latest_due'])
            child = host.private_projects.create_child(ident, 'Planned follow-up')
            self.assertEqual(host.private_projects.get(child)['due_date'], expected)
            self.assertEqual(host.private_projects.get(child)['deadline_source'], 'planning')
            with self.assertRaisesRegex(ValueError, 'cannot be cleared'):
                host.private_projects.save(ident, revision=0, title=current['title'], due='',
                                           state='planned', notes='Still waiting for external date')
            self.assertEqual(host.private_projects.get(ident)['revision'], 0)
            host.private_projects.save(ident, revision=0, title=current['title'], due='2030-05-01',
                                       state='planned', notes='Owner planning date')
            self.assertEqual(host.private_projects.get(ident)['deadline_source'], 'owner')

    def test_private_subprojects_and_franchises_survive_parent_completion(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            host = ManagerHost(repo, root / 'state')
            try:
                owner = host.income_accounts.create('N-demo', 'Fixture')
                parent = 'a' * 32
                with host.coordinator._database(write=True) as db:
                    host.private_projects._insert(db, owner, None, 'Seed project', '2030-04-01', 'owner-created')
                    parent = db.execute('SELECT id FROM private_account_projects').fetchone()['id']
                child = host.private_projects.create_child(parent, 'Child', due='2030-04-01', notes='Private idea')
                franchise = host.income_accounts.create('N-demo', 'Continuing operation', parent_id=parent)
                with self.assertRaisesRegex(ValueError, 'Finish active subprojects'):
                    host.private_projects.save(parent, revision=0, title='Seed project', due='2030-04-01',
                                               state='complete', notes='Evidence')
                host.private_projects.save(child, revision=0, title='Child', due='2030-04-01',
                                           state='complete', notes='Child evidence')
                continuing = host.private_projects.create_child(parent, 'Follow-up', due='2030-04-01')
                host.private_projects.save(continuing, revision=0, title='Follow-up', due='2030-04-01',
                                           state='working', notes='Continue separately', continues_after_parent=True)
                host.private_projects.save(parent, revision=0, title='Seed project', due='2030-04-01',
                                           state='complete', notes='Parent evidence')
                self.assertEqual(host.income_accounts.get(franchise)['parent_id'], owner)
                outcomes = {row['id']: row for row in host.income_accounts.completed_private_projects(owner)}
                self.assertEqual(outcomes[parent]['completed_children'][0]['id'], child)
                self.assertEqual(outcomes[child]['notes'], 'Child evidence')
                self.assertEqual(outcomes[parent]['project_relocations'][0]['id'], continuing)
                self.assertIsNone(host.private_projects.get(continuing)['parent_id'])
                host.private_projects.save(child, revision=1, title='Child', due='2030-04-01',
                                           state='working', notes='Follow-up')
                self.assertIsNone(host.private_projects.get(child)['parent_id'])
            finally:
                host.close()

    def test_controller_restart_recovers_interrupted_file_move(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            host = ManagerHost(repo, root / 'state')
            owner = host.income_accounts.create('N-demo', 'Fixture')
            ident = 'a' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,'Fixture',NULL,'working','evidence','fixture')''', (ident, owner))
            folder = host.private_projects.work_folder(ident)
            (folder / 'artifact.txt').write_text('Keep this evidence', encoding='utf-8')
            with host.coordinator._database(write=True) as db:
                db.execute("UPDATE private_account_projects SET state='complete' WHERE id=?", (ident,))
            host.close()
            reopened = ManagerHost(repo, root / 'state')
            try:
                recovered = reopened.private_projects.work_folder(ident)
                self.assertEqual(recovered.parent.name, 'private-project-recovery')
                self.assertFalse(folder.exists())
                self.assertEqual((recovered / 'artifact.txt').read_text(encoding='utf-8'), 'Keep this evidence')
                self.assertEqual(len(reopened.income_accounts.completed_private_projects(owner)), 1)
            finally:
                reopened.close()

    def test_followup_preserves_one_project_and_requires_acknowledgment(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            host = ManagerHost(repo, root / 'state')
            self.addCleanup(host.close)
            self.addCleanup(host.communications.executor.shutdown, wait=True)
            owner = host.income_accounts.create('N-demo', 'Owner')
            other = host.income_accounts.create('N-demo', 'Other')
            original = _message(ORIGINAL, 'private-source', '1:1')
            followup = _message(FOLLOWUP, 'private-source', '1:2')
            host.communications.fetcher = lambda *args: [original, followup]
            host.communications.check(owner, 'mail.example.test', 'owner@example.test',
                                      'INBOX', 'synthetic').result(timeout=5)
            host.communications.save_assignment(owner, original[0], 'Private internal code', '2030-04-01')
            store = host.private_projects
            proposal = store.proposal(owner, original[0])
            ident = store.create(owner, proposal['thread_key'], expected=proposal['version'], title='Reviewed title')
            self.assertEqual(store.create(owner, proposal['thread_key'], expected=proposal['version'],
                                          title='Another title'), ident)
            host.communications.save_assignment(owner, followup[0], 'Changed assignment', '2030-04-03')
            current = store.get(ident)
            self.assertEqual(current['due_date'], '2030-04-01')
            self.assertNotEqual(current['source_version'], current['latest_version'])
            with self.assertRaisesRegex(ValueError, 'assignment changed'):
                store.create(owner, proposal['thread_key'], expected=proposal['version'], title='Stale')
            with self.assertRaisesRegex(ValueError, 'selected message'):
                store.proposal(other, original[0])
            store.save(ident, title='Reviewed title', due=current['due_date'], state='working',
                       notes='Confidential work', revision=current['revision'], accept_assignment=current['latest_version'])
            with self.assertRaisesRegex(ValueError, 'project changed'):
                store.save(ident, title='Stale edit', due=None, state='review', notes='Conflict', revision=0)
            row = store.get(ident)
            self.assertEqual(row['due_date'], '2030-04-03')
            self.assertEqual(row['notes'], 'Confidential work')
            self.assertEqual(row['source_version'], row['latest_version'])
            files = store.work_folder(ident)
            self.assertFalse(files.is_relative_to(repo))
            (files / 'deliverable.txt').write_text('Local fixture', encoding='utf-8')
            self.assertEqual(store.work_folder(ident), files)

            workspace = host.workspace('a' * 32, {})
            selection = 'private-project:' + ident
            selected = host.select(workspace['id'], selection)
            self.assertNotIn('Confidential work', str(host.context_info(selected)))
            self.assertNotIn('Reviewed title', str(host.context_info(selected)))
            with self.assertRaisesRegex(ValueError, 'local Portfolio Manager'):
                host.workspace('a' * 32, {'path': selection})
            host.finances.record(selection, kind='invoice', reference='private/001', occurred='2030-04-03', amount='90')
            self.assertEqual(host.finances.report(owner.replace('-', ':', 1))['amounts']['CAD']['outstanding'], 90 * SCALE)
            self.assertEqual(set(host.coordinator._catalog()[0]), {'FAKE-001'})
            self.assertEqual(len(store.list()), 1)
            current = store.get(ident)
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_draft_jobs(id,project_id,task,status,detail,result,sha256,updated_at,context)
                    VALUES ('fixture-job',?,'task','queued','',NULL,NULL,'now','')''', (ident,))
            with self.assertRaisesRegex(ValueError, 'Stop the private draft'):
                store.save(ident, title='Reviewed title', due=current['due_date'], state='complete',
                           notes='Evidence', revision=current['revision'])
            with host.coordinator._database(write=True) as db:
                db.execute("DELETE FROM private_draft_jobs WHERE id='fixture-job'")
            with host.coordinator._database(write=True) as db:
                db.execute('''CREATE TRIGGER test_block_completion BEFORE INSERT ON income_account_history
                    WHEN NEW.kind='private_project_completed' BEGIN SELECT RAISE(ABORT, 'fixture failure'); END''')
            with self.assertRaises(sqlite3.IntegrityError):
                store.save(ident, title='Reviewed title', due=current['due_date'], state='complete',
                           notes='Delivered with owner-reviewed evidence', revision=current['revision'])
            self.assertEqual(store.get(ident)['state'], 'working')
            with host.coordinator._database(write=True) as db:
                db.execute('DROP TRIGGER test_block_completion')
            with patch('portfolio_manager.private_projects.os.rename', side_effect=OSError('fixture interruption')):
                saved = store.save(ident, title='Reviewed title', due=current['due_date'], state='complete',
                                   notes='Delivered with owner-reviewed evidence', revision=current['revision'])
            self.assertTrue(saved['files_pending'])
            self.assertEqual((files / 'deliverable.txt').read_text(), 'Local fixture')
            recovery = files.parent.parent / 'private-project-recovery' / ident
            recovery.mkdir()
            with self.assertRaisesRegex(ValueError, 'Both active and retained'):
                store.work_folder(ident)
            recovery.rmdir()
            store.recover_files()
            self.assertEqual(store.work_folder(ident), recovery)
            completed, = host.income_accounts.completed_private_projects(owner)
            self.assertEqual((completed['id'], completed['notes']), (ident, 'Delivered with owner-reviewed evidence'))
            self.assertEqual(host.income_accounts.completed_private_projects(other), [])
            with self.assertRaisesRegex(ValueError, 'Reopen this private project'):
                host.private_drafts.start(ident, 'Draft a summary')
            self.assertEqual((recovery / 'deliverable.txt').read_text(), 'Local fixture')
            current = store.get(ident)
            store.save(ident, title='Reviewed title', due=current['due_date'], state='working',
                       notes=current['notes'], revision=current['revision'])
            self.assertEqual(store.work_folder(ident), files)
            self.assertEqual((files / 'deliverable.txt').read_text(), 'Local fixture')
            self.assertEqual(host.income_accounts.completed_private_projects(owner), [])
            current = store.get(ident)
            store.save(ident, title='Reviewed title', due=current['due_date'], state='complete',
                       notes='Updated completion evidence', revision=current['revision'])
            self.assertEqual(host.income_accounts.completed_private_projects(owner)[0]['notes'], 'Updated completion evidence')
            with host.coordinator._database() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM income_account_history WHERE account_id=? AND kind='private_project_completed'",
                                            (owner,)).fetchone()[0], 2)
            with host.coordinator._database(write=True) as db:
                db.execute("DELETE FROM income_account_history WHERE account_id=? AND kind='private_project_completed'", (owner,))
            from portfolio_manager.private_projects import PrivateProjects
            PrivateProjects(host.coordinator)
            migrated, = host.income_accounts.completed_private_projects(owner)
            self.assertFalse(migrated['completion_time_known'])
            PrivateProjects(host.coordinator)
            self.assertEqual(len(host.income_accounts.completed_private_projects(owner)), 1)
