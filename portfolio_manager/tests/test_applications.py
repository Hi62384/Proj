"""The owner reviews applications, records external effects, and links accepted work."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from portfolio_manager.applications import EMPLOYMENT_NICHE, EVIDENCE
from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_runner import _record


def employment_fixture(repo):
    _record(repo, 'FAKE-001')
    root = repo / 'business_portfolio' / 'niches'
    ident = 'N-test-remote-employment'
    for path, key, parent, title in (
            ('paid-work', 'N-test-paid-work', None, 'Paid Work'),
            (EMPLOYMENT_NICHE, ident, 'N-test-paid-work', 'Remote Employment')):
        folder = root / path
        folder.mkdir()
        data = dict(id=key, title=title, path=path, parent=parent, priority=2, working=False)
        (folder / 'NICHE.json').write_text(json.dumps(data), encoding='utf-8')
    return ident


def verify_fixture(service, account, ident):
    row = service.get(account, ident)
    service.verify(account, ident, revision=row['revision'],
                   evidence={key: 'Fixture evidence for ' + label for key, label in EVIDENCE.items()},
                   confirmed=True)


def move_fixture(service, account, ident, stage):
    row = service.get(account, ident)
    service.move(account, ident, revision=row['revision'], stage=stage, detail='Fixture confirmation for ' + stage)


class ApplicationTests(unittest.TestCase):
    def test_job_research_handoff_resumes_without_repeating_research_or_duplicate_leads(self):
        from portfolio_manager.research import ResearchJobs
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            niche = employment_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            jobs = ResearchJobs(host.coordinator, lambda *args: None)
            try:
                account = host.income_accounts.create(niche, 'Search')
                selection = account.replace('-', ':', 1)
                finding = {'employer': 'Fixture', 'title': 'Role',
                           'direct_url': 'https://jobs.example.invalid/role', 'evidence': {'hours': 'Flexible'}}
                report = 'Inspected https://example.test/fresh\n```json\n' + json.dumps([finding]) + '\n```'
                with patch.object(jobs, '_enqueue'), patch.object(jobs, '_pass', side_effect=[
                        ({'kind': 'result', 'summary': 'Draft'}, ['https://example.test/initial']),
                        ({'kind': 'result', 'summary': report}, ['https://example.test/fresh'])]), \
                     patch.object(jobs, '_apply_review', side_effect=InterruptedError('Stopped before save')):
                    ident = jobs.start_account(selection, 'business_portfolio/niches/' + EMPLOYMENT_NICHE,
                                               review_only=True, report_kind='job_openings')
                    jobs._run(ident, Event())
                self.assertEqual(jobs.latest(selection)['stage'], 'apply')
                self.assertEqual(jobs.latest(selection)['status'], 'interrupted')
                with patch.object(jobs, '_pass', side_effect=AssertionError('Must not repeat research')):
                    jobs._run(ident, Event())
                    jobs._run(ident, Event())
                self.assertEqual(jobs.latest(selection)['status'], 'complete')
                rows = host.applications.list(account)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]['stage'], 'discovered')
                self.assertEqual(host.applications.get(account, rows[0]['id'])['evidence']['hours'], 'Flexible')
                with patch.object(jobs, '_enqueue'):
                    bad = jobs.start_account(selection, 'business_portfolio/niches/' + EMPLOYMENT_NICHE,
                                             review_only=True, report_kind='job_openings')
                jobs._apply_review(bad, {'report_kind': 'job_openings', 'account_id': account},
                                   'No structured findings.', Event())
                self.assertIn('findings were not imported', jobs.run_status(bad)['detail'])
                self.assertEqual(len(host.applications.list(account)), 1)
            finally:
                jobs.close(); jobs.executor.shutdown(wait=True); host.close()

    def test_import_is_atomic_unverified_and_preserves_existing_applications(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            niche = employment_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            try:
                account = host.income_accounts.create(niche, 'Search')
                other = host.income_accounts.create(niche, 'Other search')
                service = host.applications
                finding = {'employer': 'Employer', 'title': 'Role',
                           'direct_url': 'https://jobs.example.invalid/role',
                           'evidence': {'hours': 'Reported flexible hours'}}
                with self.assertRaises(ValueError):
                    service.import_findings(account, [finding, {**finding, 'direct_url': 'http://unsafe.invalid/'}])
                self.assertEqual(service.list(account), [])
                imported, = service.import_findings(account, [finding])
                entry = service.get(account, imported['id'])
                self.assertEqual(entry['stage'], 'discovered')
                self.assertEqual(entry['evidence']['hours'], 'Reported flexible hours')
                self.assertIn('unverified', entry['history'][0]['detail'])
                duplicate, = service.import_findings(account, [{**finding, 'evidence': {'hours': 'Changed'}}])
                self.assertFalse(duplicate['created'])
                self.assertEqual(service.get(account, imported['id'])['evidence']['hours'], 'Reported flexible hours')
                separate, = service.import_findings(other, [finding])
                self.assertNotEqual(separate['id'], imported['id'])
                with self.assertRaisesRegex(ValueError, 'duplicate'):
                    service.import_findings(account, [finding, finding])
            finally:
                host.close()

    def test_acceptance_creates_one_distinct_private_employment_account(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = employment_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            try:
                account = host.income_accounts.create(niche, 'Job search')
                other = host.income_accounts.create(niche, 'Different search')
                ledger = host.applications
                ident = ledger.add(account, 'Fixture employer', 'Support engineer',
                                   'https://jobs.example.invalid:443/open/1#info')
                self.assertEqual(ledger.add(account, 'Other title', 'Duplicate',
                                            'https://JOBS.example.invalid/open/1'), ident)
                with self.assertRaisesRegex(ValueError, 'credentials'):
                    ledger.add(account, 'Fixture', 'Job', 'https://secret@jobs.example.invalid/open/2')
                with self.assertRaisesRegex(ValueError, 'selected account'):
                    ledger.get(other, ident)
                with self.assertRaisesRegex(ValueError, 'available from'):
                    move_fixture(ledger, account, ident, 'applied')
                with self.assertRaisesRegex(ValueError, 'Confirm'):
                    ledger.verify(account, ident, revision=0, evidence={}, confirmed=False)
                verify_fixture(ledger, account, ident)
                with self.assertRaisesRegex(ValueError, 'changed'):
                    ledger.move(account, ident, revision=0, stage='prepared', detail='Stale')
                for stage in ('prepared', 'applied', 'awaiting', 'interviewing'):
                    move_fixture(ledger, account, ident, stage)
                revision = ledger.get(account, ident)['revision']
                with self.assertRaisesRegex(ValueError, 'accepted'):
                    ledger.create_employment(account, ident, revision=revision,
                                             title='Fixture employer', purpose='Confidential responsibility')
                move_fixture(ledger, account, ident, 'accepted')
                row = ledger.get(account, ident)
                accepted = ledger.create_employment(account, ident, revision=row['revision'],
                                                     title='Fixture employer', purpose='Confidential responsibility')
                self.assertEqual(ledger.create_employment(account, ident, revision=row['revision'],
                                                          title='Repeat', purpose='Repeat'), accepted)
                self.assertNotEqual(accepted, account)
                self.assertEqual(len(host.income_accounts.list()), 3)
                self.assertEqual(host.income_accounts.get(accepted)['status'], 'active')
                info = host.context_info({'selection': accepted.replace('-', ':', 1)})
                self.assertEqual(info['kind'], 'employment_account')
                self.assertNotIn('Confidential responsibility', str(info))
                with self.assertRaisesRegex(ValueError, 'job-search account'):
                    ledger.add(accepted, 'Fixture employer', 'Job', 'https://jobs.example.invalid/open/3')
                self.assertFalse(ledger.files(account, ident).is_relative_to(repo))
                self.assertEqual([entry['stage'] for entry in ledger.get(account, ident)['history']],
                                 ['discovered', 'verified', 'prepared', 'applied', 'awaiting',
                                  'interviewing', 'accepted', 'accepted'])
            finally:
                host.close()
