"""Private assignment conversion, updates, and local work isolation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_manager.communications import _message
from portfolio_manager.finances import SCALE
from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_communications import FOLLOWUP, ORIGINAL
from portfolio_manager.tests.test_runner import _record


class PrivateProjectTests(unittest.TestCase):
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
