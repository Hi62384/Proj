"""Paid agreement gates, private delivery projects, and legacy mailbox migration."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from portfolio_manager.accounts import Accounts
from portfolio_manager.communications import Communications
from portfolio_manager.contracts import EVIDENCE, parse_findings
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.finances import SCALE
from portfolio_manager.integration import ManagerHost
from portfolio_manager.private_projects import PrivateProjects
from portfolio_manager.tests.test_runner import _record


def contract_fixture(repo):
    _record(repo, 'FAKE-001')
    ident = 'N-test-contracts'
    path = 'paid-work/freelancing-and-contracts'
    root = repo / 'business_portfolio' / 'niches'
    for relative, key, parent in (('paid-work', 'N-test-paid-work', None), (path, ident, 'N-test-paid-work')):
        folder = root / relative
        folder.mkdir()
        (folder / 'NICHE.json').write_text(json.dumps(dict(id=key, path=relative, title=key,
                                                          parent=parent, priority=1, working=False)), encoding='utf-8')
    return ident


def agreed_fixture(host, account):
    contracts = host.contracts
    ident = contracts.add(account, kind='fixed', title='Review fixture', customer='Fixture customer',
                          source='https://example.invalid/contract')
    contracts.review(account, ident, revision=0, evidence={key: 'Fixture ' + label for key, label in EVIDENCE.items()})
    contracts.agree(account, ident, revision=1, reference='Owner verified signed fixture',
                    scope='Build two agreed reports', amount='95', currency='CAD',
                    terms='Per report, due on acceptance', confirmed=True)
    return contracts.get(account, ident)


class ContractTests(unittest.TestCase):
    def test_research_handoff_recovers_and_does_not_change_agreement(self):
        from portfolio_manager.research import ResearchJobs
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            niche = contract_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            jobs = ResearchJobs(host.coordinator, lambda *args: None)
            try:
                account = host.income_accounts.create(niche, 'Contracts')
                agreed = agreed_fixture(host, account)
                selection = account.replace('-', ':', 1)
                findings = [
                    {'kind': 'fixed', 'title': 'Different title', 'customer': 'Customer',
                     'source': 'https://example.invalid/contract', 'evidence': {'scope': 'Conflicting claim'}},
                    {'kind': 'fixed', 'title': 'New lead', 'customer': 'Another customer',
                     'source': 'https://example.invalid/new', 'evidence': {'scope': 'Reported scope'}}]
                report = 'Inspected https://example.test/fresh\n```json\n' + json.dumps(findings) + '\n```'
                with patch.object(jobs, '_enqueue'), patch.object(jobs, '_pass', side_effect=[
                        ({'kind': 'result', 'summary': 'Draft'}, ['https://example.test/initial']),
                        ({'kind': 'result', 'summary': report}, ['https://example.test/fresh'])]), \
                     patch.object(jobs, '_apply_review', side_effect=InterruptedError('Stopped')):
                    ident = jobs.start_account(selection, 'business_portfolio/niches/paid-work/freelancing-and-contracts',
                                               review_only=True, report_kind='contract_opportunities')
                    jobs._run(ident, Event())
                self.assertEqual(jobs.latest(selection)['stage'], 'apply')
                with patch.object(jobs, '_pass', side_effect=AssertionError('Must not repeat research')):
                    jobs._run(ident, Event())
                    jobs._run(ident, Event())
                self.assertEqual(jobs.latest(selection)['status'], 'complete')
                rows = host.contracts.list(account)
                self.assertEqual(len(rows), 2)
                new = next(row for row in rows if row['id'] != agreed['id'])
                self.assertEqual(new['stage'], 'discovered')
                self.assertEqual(host.contracts.get(account, agreed['id'])['agreement'], agreed['agreement'])
                self.assertEqual(host.contracts.get(account, agreed['id'])['evidence'], agreed['evidence'])
            finally:
                jobs.close(); jobs.executor.shutdown(wait=True); host.close()

    def test_findings_parser_accepts_one_fenced_array_and_rejects_ambiguity(self):
        report = 'Findings and evidence\n\n```json\n[{"kind":"fixed"}]\n```\n'
        self.assertEqual(parse_findings(report), [{'kind': 'fixed'}])
        self.assertEqual(parse_findings('[1]'), [1])
        with self.assertRaisesRegex(ValueError, 'multiple JSON blocks'):
            parse_findings(report + report)
        with self.assertRaisesRegex(ValueError, 'JSON array'):
            parse_findings('{}')

    def test_findings_import_is_atomic_idempotent_and_unverified(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            try:
                account = host.income_accounts.create(niche, 'Fixture contracts')
                finding = {'kind': 'fixed', 'title': 'Fixture', 'customer': 'Customer',
                           'source': 'https://example.invalid/listing', 'evidence': {'scope': 'Reported scope'}}
                invalid = {**finding, 'source': ''}
                with self.assertRaises(ValueError):
                    host.contracts.import_findings(account, [finding, invalid])
                self.assertEqual(host.contracts.list(account), [])
                result = host.contracts.import_findings(account, [finding])
                self.assertTrue(result[0]['created'])
                row = host.contracts.get(account, result[0]['id'])
                self.assertEqual(row['stage'], 'discovered')
                self.assertEqual(row['evidence']['scope'], 'Reported scope')
                with self.assertRaisesRegex(ValueError, 'Review the opportunity'):
                    host.contracts.agree(account, row['id'], revision=row['revision'], reference='Unverified',
                                         scope='Reported scope', amount='100', currency='CAD', terms='Unknown', confirmed=True)
                with self.assertRaisesRegex(ValueError, 'paying agreement'):
                    host.contracts.create_delivery(account, row['id'], revision=row['revision'],
                                                   title='Delivery', scope='Scope', due=None)
                changed = {**finding, 'evidence': {'scope': 'Conflicting new claim'}}
                self.assertFalse(host.contracts.import_findings(account, [changed])[0]['created'])
                self.assertEqual(host.contracts.get(account, result[0]['id'])['evidence']['scope'], 'Reported scope')
                with self.assertRaisesRegex(ValueError, 'duplicate opportunities'):
                    host.contracts.import_findings(account, [finding, changed])
                with self.assertRaises(ValueError):
                    host.contracts.import_findings(account, [finding, {**finding, 'kind': 'invalid'}])
                self.assertEqual(host.contracts.get(account, result[0]['id'])['evidence']['scope'], 'Reported scope')
                self.assertEqual(len(host.contracts.list(account)), 1)
                other = host.income_accounts.create(niche, 'Other contracts')
                other_result = host.contracts.import_findings(other, [changed])
                self.assertTrue(other_result[0]['created'])
                self.assertNotEqual(other_result[0]['id'], result[0]['id'])
                self.assertEqual(host.contracts.get(account, result[0]['id'])['evidence']['scope'], 'Reported scope')
                self.assertEqual(host.contracts.get(other, other_result[0]['id'])['evidence']['scope'], 'Conflicting new claim')
            finally:
                host.close()

    def test_paid_agreement_delivery_acceptance_and_financial_attribution(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            try:
                account = host.income_accounts.create(niche, 'Fixture contracts')
                other = host.income_accounts.create(niche, 'Other')
                contracts = host.contracts
                ident = contracts.add(account, kind='fixed', title='Review fixture', customer='Fixture customer',
                                      source='https://example.invalid/contract')
                with self.assertRaisesRegex(ValueError, 'paying agreement'):
                    contracts.create_delivery(account, ident, revision=0, title='Report', scope='Agreed report', due=None)
                with self.assertRaisesRegex(ValueError, 'selected account'):
                    contracts.get(other, ident)
                with self.assertRaisesRegex(ValueError, 'paying agreement'):
                    contracts.agree(account, ident, revision=0, reference='Fixture', scope='Report',
                                    amount='95', currency='CAD', terms='On acceptance', confirmed=False)
                with self.assertRaisesRegex(ValueError, 'positive'):
                    contracts.agree(account, ident, revision=0, reference='Fixture', scope='Report',
                                    amount='0', currency='CAD', terms='On acceptance', confirmed=True)
                direct = contracts.add(account, kind='direct', title='Audit', customer='Same business',
                                       source='https://example.invalid/')
                self.assertNotEqual(contracts.add(account, kind='direct', title='Repair', customer='Same business',
                                                  source='https://example.invalid/'), direct)
                contracts.move(account, direct, revision=0, stage='closed')
                contracts.move(account, direct, revision=1, stage='discovered')
                self.assertEqual(contracts.get(account, direct)['stage'], 'discovered')
                row = agreed_fixture(host, account)
                self.assertEqual(row['id'], ident)
                self.assertEqual(host.finances.report(account.replace('-', ':', 1))['amounts'], {})
                first = contracts.create_delivery(account, ident, revision=row['revision'], title='Report',
                                                  scope='Agreed report', due='2030-01-30')
                self.assertEqual(contracts.create_delivery(account, ident, revision=row['revision'], title='Report',
                                                            scope='Agreed report', due='2030-01-30'), first)
                second = contracts.create_delivery(account, ident, revision=row['revision'], title='Appendix',
                                                   scope='Agreed appendix', due=None)
                self.assertNotEqual(first, second)
                self.assertEqual(len(contracts.get(account, ident)['deliveries']), 2)
                private = host.private_projects
                row = private.get(first)
                self.assertEqual(row['delivery']['scope'], 'Agreed report')
                fields = dict(title=row['title'], due=row['due_date'], notes='Deliverable evidence', state='complete')
                with self.assertRaisesRegex(ValueError, 'customer acceptance'):
                    private.save(first, revision=row['revision'], **fields)
                contracts.record_acceptance(first, revision=row['revision'], evidence='Customer acceptance fixture',
                                            feedback='Approved fixture')
                with self.assertRaisesRegex(ValueError, 'project changed'):
                    private.save(first, revision=row['revision'], **fields)
                private.save(first, revision=private.get(first)['revision'], **fields)
                self.assertEqual(private.get(first)['state'], 'complete')
                self.assertFalse(private.work_folder(first).is_relative_to(repo))
                selection = 'private-project:' + first
                host.finances.record(selection, kind='invoice', amount='95', reference='inv-fixture', occurred='2030-01-30')
                host.finances.record(account.replace('-', ':', 1), kind='payment', amount='30', reference='pay-fixture',
                                     invoice_ref='inv-fixture', occurred='2030-02-01')
                totals = host.finances.report(selection)['amounts']['CAD']
                self.assertEqual(totals['outstanding'], 65 * SCALE)
                self.assertEqual(totals['payment'], 30 * SCALE)
                self.assertEqual(set(host.coordinator._catalog()[0]), {'FAKE-001'})
            finally:
                host.close()

    def test_legacy_mailbox_project_migrates_without_losing_identity_or_scope(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            accounts = Accounts(coordinator)
            ident = accounts.create('N-demo', 'Fixture mailbox')
            inbox = Communications(coordinator, lambda *args: [])
            try:
                project = 'a' * 32
                with coordinator._database(write=True) as db:
                    db.execute('INSERT INTO income_assignments VALUES (?,?,?,?,?,?)',
                               (ident, 'thread', 'Original assignment', '2030-01-29', 'message', 'timestamp'))
                    db.execute("""CREATE TABLE private_account_projects (
                        id TEXT PRIMARY KEY, account_id TEXT NOT NULL, thread_key TEXT NOT NULL,
                        title TEXT NOT NULL, due_date TEXT, state TEXT NOT NULL, notes TEXT NOT NULL,
                        source_version TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                        UNIQUE(account_id,thread_key),
                        FOREIGN KEY(account_id,thread_key) REFERENCES income_assignments(account_id,thread_key)
                    )""")
                    db.execute('INSERT INTO private_account_projects VALUES (?,?,?,?,?,?,?,?,?)',
                               (project, ident, 'thread', 'Private title', '2030-01-29', 'working',
                                'Keep my notes', 'prior', 5))
                store = PrivateProjects(coordinator)
                data = store.get(project)
                self.assertEqual((data['notes'], data['revision'], data['latest_title']),
                                 ('Keep my notes', 5, 'Original assignment'))
                self.assertEqual(PrivateProjects(coordinator).get(project), data)
                with coordinator._database() as db:
                    self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            finally:
                inbox.close()
