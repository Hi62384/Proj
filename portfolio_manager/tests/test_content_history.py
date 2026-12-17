"""Production scope, publication evidence, and observed performance."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from business_portfolio.tools.build_browser import parse_project
from portfolio_manager.content_history import CONTENT_PATH
from portfolio_manager.integration import ManagerHost
from portfolio_manager.management_evidence import build_evidence
from portfolio_manager.project_lifecycle import set_phase
from portfolio_manager.project_management import create_project
from portfolio_manager.tests.test_runner import _record


def content_fixture(repo):
    _record(repo, 'FAKE-001')
    path = repo / 'business_portfolio' / 'niches' / CONTENT_PATH
    path.mkdir()
    niche = 'N-test-content'
    (path / 'NICHE.json').write_text(json.dumps(
        dict(id=niche, path=CONTENT_PATH, title='Audience & Content', parent=None, priority=1, working=False)),
        encoding='utf-8')
    return niche


def receipt_fixture(host, account):
    ident = 'MEDIA-001'
    url = 'https://example.invalid/publication/1'
    host.income_accounts.record_event(account, 'completed:' + ident, 'project_completed',
        dict(id=ident, title='Fixture publication', income_model='content', completed_at='2026-01-05T12:00:00Z',
             description='Fixture completion', outcome_evidence={'path': 'work/publication.md'},
             other_links=[url], sale_links=[], marketing_links=['https://example.invalid/promo']))
    return ident, url


class ContentHistoryTests(unittest.TestCase):
    def test_observations_and_receipts_are_scoped_and_not_counted_twice(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = content_fixture(repo)
            host = ManagerHost(repo, root / 'state')
            try:
                owner = host.income_accounts.create(niche, 'Fixture channel')
                other = host.income_accounts.create(niche, 'Second channel')
                history = host.content_history
                project, url = receipt_fixture(host, owner)
                facts = dict(title='Fixture video', method='Original edited video', source='work/script.md')
                with self.assertRaisesRegex(ValueError, 'owned by this account'):
                    history.save_piece(other, **facts, project_id=project)
                piece = history.save_piece(owner, **facts, project_id=project)
                with self.assertRaisesRegex(ValueError, 'observed'):
                    history.publish(owner, piece, platform='Video', url=url,
                                    published_on='2026-01-01', evidence='Fixture manual')
                with self.assertRaisesRegex(ValueError, 'linked completion'):
                    history.publish(owner, piece, platform='Video', url='https://example.invalid/promo',
                                    published_on='2026-01-01', evidence='A marketing link', receipt=True)
                first = history.publish(owner, piece, platform='Video', url=url, published_on='2026-01-01',
                                        evidence='Verified completion fixture', receipt=True)
                self.assertEqual(history.publish(owner, piece, platform='video', url=url + '#watch',
                    published_on='2026-01-01', evidence='Retry', receipt=True), first)
                second = history.publish(owner, piece, platform='Video', url='https://example.invalid/publication/2',
                                         published_on='2026-01-02', evidence='Owner reviewed', confirmed=True)
                history.observe(owner, first, observed_on='2026-01-05',
                                metrics={'views': 500, 'clicks': 2}, evidence='First dashboard reading')
                history.observe(owner, first, observed_on='2026-01-06',
                                metrics={'views': 800}, evidence='Later dashboard reading')
                history.observe(owner, second, observed_on='2026-01-07',
                                metrics={'views': 10, 'interactions': 1}, evidence='Second upload dashboard')
                with self.assertRaisesRegex(ValueError, 'date'):
                    history.observe(owner, second, observed_on='2026-01-01', metrics={'views': 5}, evidence='Stale')
                with self.assertRaisesRegex(ValueError, 'this account'):
                    history.observe(other, first, observed_on='2026-01-07', metrics={'views': 7}, evidence='Other')
                aggregate, = history.summary(owner)
                self.assertEqual(aggregate['metrics'], {'views': 810, 'interactions': 1})
                self.assertEqual(aggregate['observations'], {'views': 2, 'interactions': 1})
                self.assertIsNone(aggregate['monetization'])
                self.assertEqual(len(history.observations(owner, first)), 2)
                self.assertEqual(history.observations(other, first), [])
                history.monetization(owner, platform='video', status='eligible', observed_on='2026-01-07',
                                     evidence='Program dashboard fixture')
                self.assertEqual(history.summary(owner)[0]['monetization']['status'], 'eligible')
                self.assertEqual(history.summary(other), [])
                self.assertEqual(host.finances.report('.')['amounts'], {})
                host.finances.record(owner.replace('-', ':', 1), kind='revenue', reference='Private invoice fixture',
                                     occurred='2026-01-07', amount='8765.43', note='Private business detail')
                with host.coordinator._database(write=True) as db:
                    db.execute('INSERT INTO income_messages VALUES (?,?,?,?,?,?,?,?,?)',
                               (owner, 'message-1', 'thread-1', 'Secret subject', 'Private sender',
                                '2001-01-01', 'Private message', '2001-01-01', 0))
                    db.execute('INSERT INTO income_assignments VALUES (?,?,?,?,?,?)',
                               (owner, 'thread-1', 'Private task', '2001-01-01', 'message-1', '2001-01-01'))
                    db.execute('INSERT INTO income_messages VALUES (?,?,?,?,?,?,?,?,?)',
                               (owner, 'message-2', 'thread-2', 'Other secret', 'Private sender',
                                '2001-01-01', 'Private message', '2001-01-01', 1))
                    db.execute('INSERT INTO income_assignments VALUES (?,?,?,?,?,?)',
                               (owner, 'thread-2', 'Another task', None, 'message-2', '2001-01-01'))
                    db.execute('''INSERT INTO private_account_projects
                        (id,account_id,thread_key,title,due_date,state,notes,source_version)
                        VALUES (?,?,?,?,?,?,?,?)''',
                               ('private-1', owner, 'thread-1', 'Private task', '2001-01-01',
                                'working', 'Private notes', 'fixture'))
                evidence = build_evidence(host, owner)
                self.assertEqual(evidence['history'], {'completed_projects': 1})
                self.assertEqual(evidence['completed_work'], {'items': [{'id': 'MEDIA-001',
                    'title': 'Fixture publication', 'description': 'Fixture completion'}]})
                self.assertEqual(evidence['commitments'], {'unreviewed_messages': 1, 'open_private_projects': 1,
                    'overdue_private_projects': 1, 'assignments_without_project': 1})
                self.assertEqual(evidence['open_work'], {'items': [{'title': 'Private task', 'state': 'working',
                                                                      'due': '2001-01-01'}], 'omitted': 0})
                self.assertEqual(evidence['content']['publications_with_comparable_metrics'], 1)
                self.assertEqual(evidence['content']['publications_with_metric_growth'], 1)
                self.assertEqual(evidence['finances']['operating_contribution'], 'positive')
                self.assertFalse(evidence['finances']['received_payment_recorded'])
                self.assertEqual(build_evidence(host, other)['history'], {'completed_projects': 0})
                self.assertNotIn('completed_work', build_evidence(host, other))
                self.assertEqual(build_evidence(host, other)['commitments']['open_private_projects'], 0)
                exported = json.dumps({key: value for key, value in evidence.items() if key != 'open_work'})
                for private in ('8765', '810', 'Private invoice fixture', 'Private business detail',
                                'First dashboard reading', 'Secret subject', 'Private sender', 'Private message',
                                'Private task', 'Private notes', '2001-01-01', url, owner):
                    self.assertNotIn(private, exported)

                host.schedules.set_manager(owner, True)
                host.schedules.configure(owner, 'content', hours=168, enabled=True)
                host.schedules.run_now(owner, 'content')
                host.schedules.tick()
                result = host.schedules.settings(owner)[1]['content']
                self.assertEqual(result['status'], 'complete')
                self.assertEqual(json.loads(result['report'])[0]['metrics']['views'], 810)
            finally:
                host.close()

    def test_production_link_survives_actual_content_project_absorption(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = content_fixture(repo)
            template = repo / 'business_portfolio' / 'tools' / 'browser_template.html'
            template.parent.mkdir()
            template.write_bytes((Path(__file__).resolve().parents[2] /
                                  'business_portfolio/tools/browser_template.html').read_bytes())
            host = ManagerHost(repo, root / 'state')
            try:
                account = host.income_accounts.create(niche, 'Fixture channel')
                project = create_project(repo, 'business_portfolio/niches/' + CONTENT_PATH, 'Initial video',
                                         accounts=host.income_accounts, account_id=account)
                history = host.content_history
                piece = history.save_piece(account, title='Initial video', method='Original video',
                                           source='work/script.md', project_id=project['id'])
                path = repo / project['path']
                metadata, body = parse_project(path.read_text(encoding='utf-8'))
                metadata.update(project_phase='working_phase_4', draft=False)
                path.write_text('---\n' + json.dumps(metadata) + '\n---\n' + body, encoding='utf-8')
                (path.parent / 'work' / 'evidence.txt').write_text('Sanitized fixture publication review.', encoding='utf-8')
                url = 'https://example.invalid/published'
                set_phase(repo, project['path'], 'complete', actor='codex', evidence='Fixture outcome reviewed',
                          description='Fixture publication', other_urls=[url], outcome_evidence='work/evidence.txt',
                          accounts=host.income_accounts)
                self.assertFalse(path.exists())
                receipt, = history.receipts(account)
                publication = history.publish(account, piece, platform='Fixture platform', url=url,
                                             published_on=min(date.today().isoformat(), receipt['completed_at'][:10]),
                                             evidence='Verified fixture receipt', receipt=True)
                entry, = history.entries(account)
                self.assertEqual(entry['project_id'], project['id'])
                self.assertEqual(entry['publications'][0]['id'], publication)
            finally:
                host.close()
