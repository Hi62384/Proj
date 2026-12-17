import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from portfolio_manager.accounts import Accounts
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.franchise_tasks import FranchiseTasks, FranchiseTaskRunner
from portfolio_manager.tests.test_runner import _record


class FranchiseTaskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        repo = root / 'repo'
        repo.mkdir()
        _record(repo, 'DEMO-099')
        self.coordinator = Coordinator(repo, root / 'private' / 'coordinator.sqlite3')
        self.account = Accounts(self.coordinator).create('N-demo', 'Franchise')
        self.tasks = FranchiseTasks(self.coordinator)

    def report(self, title='Research notes', delivery='local', due=2):
        return json.dumps(dict(report='Verified findings', tasks=[dict(
            title=title, description='Prepare a checked local summary.',
            acceptance=['Provide the actual summary'], outputs=['deliverables/summary.md'],
            deadline_days=due, delivery=delivery)]))

    def test_prior_foreign_keys_migrate_with_history(self):
        root = Path(self.tmp.name)
        coordinator = Coordinator(self.coordinator.repo, root/'legacy'/'state.sqlite')
        account = Accounts(coordinator).create('N-demo','Original')
        with self.coordinator._database() as original, coordinator._database(write=True) as db:
            for table in ('franchise_tasks','franchise_task_queue','franchise_task_turns'):
                sql = original.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()[0]
                db.execute(sql.replace('account_id TEXT NOT NULL,','account_id TEXT NOT NULL REFERENCES income_accounts(id),')
                              .replace('account_id TEXT PRIMARY KEY,','account_id TEXT PRIMARY KEY REFERENCES income_accounts(id),'))
            ident = 'a'*32
            db.execute("""INSERT INTO franchise_tasks
                (id,account_id,title,title_key,plan,due_date,created_at,origin,phase,status,updated_at)
                VALUES (?,?,'Task','task','{}','2030-01-01','now','x','work','queued','now')""",(ident,account))
            db.execute("INSERT INTO franchise_task_turns VALUES ('turn',?,'work','','','x','result','now')",(ident,))
        migrated = FranchiseTasks(coordinator)
        self.assertEqual(migrated.history(account,ident)[0]['response'],'result')
        with coordinator._database() as db:
            self.assertEqual(list(db.execute('PRAGMA foreign_key_check')),[])

    def test_dedup_due_order_and_recovery(self):
        first, = self.tasks.import_report(self.account, 'r1', self.report(due=3), 21)
        second, = self.tasks.import_report(self.account, 'r2', self.report('Earlier', due=1), 21)
        self.assertEqual(self.tasks.import_report(self.account, 'r3', self.report(due=3), 21), [])
        self.tasks.begin(self.account)
        claim = self.tasks.claim(self.account)
        self.assertEqual(claim['id'], second)
        with self.assertRaises(ValueError):
            self.tasks.claim(self.account)
        self.tasks.recover()
        self.assertEqual(self.tasks.get(self.account, second)['status'], 'interrupted')
        self.assertEqual(self.tasks.queue_status(self.account)['status'], 'paused')
        self.assertEqual(self.tasks.get(self.account, first)['status'], 'queued')

    def test_verified_work_and_local_handoff_retain_files(self):
        ident, = self.tasks.import_report(self.account, 'r1', self.report(), 21)
        def turn(task, stage, instructions, model, effort, stop, manifest=None):
            path = self.tasks.folder(self.account, ident) / 'deliverables/summary.md'
            if stage == 'work':
                path.parent.mkdir(exist_ok=True)
                path.write_text('Actual summary', encoding='utf-8')
                return dict(kind='result', summary='Prepared')
            self.assertTrue(manifest)
            return dict(kind='result', summary=json.dumps(dict(
                verdict='GO', checked=['Provide the actual summary'], report='Checked actual summary')))
        runner = FranchiseTaskRunner(self.tasks, turn=turn)
        self.addCleanup(runner.close)
        runner.start(self.account)
        with runner.lock:
            active = runner.active.get(self.account)
        if active:
            active[0].join(5)
        self.assertEqual(self.tasks.list(self.account), [])
        self.assertEqual(self.tasks.get(self.account, ident)['status'], 'absorbed')
        self.assertTrue((self.tasks.folder(self.account, ident) / 'deliverables/summary.md').is_file())
        with self.coordinator._database() as db:
            count = db.execute("SELECT COUNT(*) FROM income_account_history WHERE kind='task_completed'").fetchone()[0]
        self.assertEqual(count, 1)

    def test_missing_output_and_external_delivery_do_not_complete(self):
        ident, = self.tasks.import_report(self.account, 'r1', self.report(delivery='external'), 21)
        self.tasks.begin(self.account)
        task = self.tasks.claim(self.account)
        with self.assertRaises(ValueError):
            self.tasks.advance(task, {}, 'Unverified')
        path = self.tasks.folder(self.account, ident) / 'deliverables/summary.md'
        path.parent.mkdir()
        path.write_text('Actual summary', encoding='utf-8')
        task = self.tasks.advance(task, self.tasks.manifest(task), 'Verified')
        with self.assertRaisesRegex(ValueError, 'External delivery'):
            self.tasks.complete_local(task)
        self.tasks.release(task, 'blocked', 'External delivery needs review')
        self.assertEqual(self.tasks.get(self.account, ident)['phase'], 'release')
        self.assertEqual(self.tasks.get(self.account, ident)['status'], 'blocked')

    def test_external_delivery_requires_observed_result_and_absorbs_once(self):
        from portfolio_manager.delivery_verification import verify_delivery
        data = json.loads(self.report(delivery='external'))
        target = dict(mode='public', platform='Example', host='example.org', criteria='Published report')
        data['tasks'][0]['delivery_target'] = target
        ident, = self.tasks.import_report(self.account, 'r1', json.dumps(data), 21)
        self.tasks.begin(self.account)
        task = self.tasks.claim(self.account)
        path = self.tasks.folder(self.account, ident) / 'deliverables/summary.md'
        path.parent.mkdir()
        path.write_text('Actual summary', encoding='utf-8')
        manifest = self.tasks.manifest(task)
        task = self.tasks.advance(task, manifest, 'Verified')
        url = 'https://example.org/reports/actual'
        def review(prompt, emit, private):
            self.assertFalse(private)
            emit('RESEARCH_SOURCE_OPENED', url)
            return dict(kind='result', summary=json.dumps(dict(verdict='GO', url=url, report='Verified actual report')))
        args = dict(identity='franchise-task:' + ident, target=target, title=task['title'],
                    manifest=manifest, criteria=['Provide the actual summary'], instructions=url, stop=threading.Event())
        with self.assertRaises(ValueError):
            verify_delivery(**args, turn=lambda *_: dict(kind='result', summary=json.dumps(
                dict(verdict='GO', url=url, report='Unobserved claim'))))
        receipt = verify_delivery(**args, turn=review)
        with self.assertRaises(ValueError):
            self.tasks.complete_external(task, dict(receipt, identity='franchise-task:other'))
        self.tasks.complete_external(task, receipt)
        self.assertEqual(self.tasks.get(self.account, ident)['status'], 'absorbed')
        with self.assertRaises(ValueError):
            self.tasks.complete_external(task, receipt)
        with self.coordinator._database() as db:
            events = db.execute("SELECT payload FROM income_account_history WHERE kind='task_completed'").fetchall()
        self.assertEqual(len(events), 1)
        self.assertEqual(json.loads(events[0]['payload'])['receipt']['url'], url)

    def test_real_deadlines_dependencies_and_cycles(self):
        data = json.loads(self.report('Parent'))
        parent = data['tasks'][0]
        child = dict(parent, title='Child', deadline='2000-01-01', dependencies=['Parent'])
        data['tasks'].append(child)
        first, second = self.tasks.import_report(self.account, 'r1', json.dumps(data), 21)
        self.assertEqual(self.tasks.list(self.account)[0]['id'], second)
        self.assertEqual(self.tasks.get(self.account, second)['due_date'], '2000-01-01')
        self.tasks.begin(self.account)
        with self.assertRaisesRegex(ValueError, 'dependencies'):
            self.tasks.claim(self.account, second)
        claim = self.tasks.claim(self.account)
        self.assertEqual(claim['id'], first)
        path = self.tasks.folder(self.account, first) / 'deliverables/summary.md'
        path.parent.mkdir()
        path.write_text('Actual summary', encoding='utf-8')
        self.tasks.complete_local(self.tasks.advance(claim, self.tasks.manifest(claim), 'Verified'))
        self.assertEqual(self.tasks.claim(self.account)['id'], second)
        data['tasks'] = [dict(parent, title='A', dependencies=['B']),
                         dict(parent, title='B', dependencies=['A'])]
        with self.assertRaisesRegex(ValueError, 'cycle'):
            self.tasks.import_report(self.account, 'r2', json.dumps(data), 21)
        self.assertEqual(len(self.tasks.list(self.account, completed=True)), 2)

    def test_invalid_paths_and_cross_franchise_scope(self):
        data = json.loads(self.report())
        data['tasks'][0]['outputs'] = ['deliverables/../secret.md']
        with self.assertRaises(ValueError):
            self.tasks.import_report(self.account, 'r1', json.dumps(data), 21)
        ident, = self.tasks.import_report(self.account, 'r1', self.report(), 21)
        other = Accounts(self.coordinator).create('N-demo', 'Other franchise')
        with self.assertRaises(ValueError):
            self.tasks.folder(other, ident)

    def test_private_task_selection_and_attachment_history(self):
        from portfolio_manager.workspace import ChatWorkspaces
        from portfolio_manager.chat_attachments import file_attachment
        task, = self.tasks.import_report(self.account, 'r1', self.report(), 21)
        workspaces = ChatWorkspaces(self.coordinator)
        client = 'a' * 32
        space = workspaces.attach(client)
        selection = 'franchise-task:' + task
        with self.assertRaises(ValueError):
            workspaces.select(space['id'], selection, client=client)
        self.assertEqual(workspaces.select(space['id'], selection)['selection'], selection)
        self.tasks.begin(self.account)
        claimed = self.tasks.claim(self.account, task)
        self.tasks.request(claimed, 'Use this file', 'fixture-model', 'low',
                           [dict(name='notes.txt',kind='text',data='Task input')])
        context, instructions, entries = self.tasks.retained_inputs(claimed)
        self.assertEqual(instructions, 'Use this file')
        self.assertEqual(entries[0]['data'], 'Task input')
        self.assertEqual(self.tasks.history(self.account, task)[0]['attachment_names'], ['notes.txt'])
        path = self.tasks.folder(self.account, task) / 'deliverables/summary.md'
        path.parent.mkdir()
        path.write_text('Actual summary', encoding='utf-8')
        self.tasks.complete_local(self.tasks.advance(claimed, self.tasks.manifest(claimed), 'Verified actual summary'))
        self.assertEqual(workspaces.get(space['id'])['selection'], self.account.replace('-', ':', 1))
        self.assertEqual(self.tasks.list_all(), [])
        self.assertTrue(path.is_file())


    def test_code_task_runs_host_tests_before_independent_acceptance(self):
        from unittest.mock import Mock
        data = json.loads(self.report('Code'))
        data['tasks'][0]['outputs'] = ['deliverables/actual.py', 'deliverables/test_actual.py']
        data['tasks'][0]['tests'] = []
        with self.assertRaisesRegex(ValueError, 'require declared executable tests'):
            self.tasks.import_report(self.account, 'bad', json.dumps(data), 21)
        data['tasks'][0]['tests'] = ['deliverables/test_actual.py']
        ident, = self.tasks.import_report(self.account, 'good', json.dumps(data), 21)
        stages = []
        def turn(task, stage, instructions, model, effort, stop, manifest=None):
            stages.append(stage)
            if stage == 'work':
                root = self.tasks.folder(self.account, ident) / 'deliverables'
                root.mkdir(exist_ok=True)
                (root/'actual.py').write_text('def value(): return 42\n', encoding='utf-8')
                (root/'test_actual.py').write_text('import unittest\n', encoding='utf-8')
                return dict(kind='result', summary='Prepared actual test fixture')
            self.assertIn('Host ran 1 successful executable checks', instructions)
            return dict(kind='result', summary=json.dumps(dict(
                verdict='GO', checked=['Provide the actual summary'], report='Independent fixture review')))
        verifier = Mock()
        verifier.run.return_value = 0
        runner = FranchiseTaskRunner(self.tasks, turn=turn, verifier=verifier)
        self.addCleanup(runner.close)
        def execute():
            runner.start(self.account, ident=ident)
            with runner.lock:
                active = runner.active.get(self.account)
            if active:
                active[0].join(5)
        execute()
        self.assertEqual(self.tasks.get(self.account, ident)['status'], 'blocked')
        self.assertEqual(stages, ['work'])
        verifier.run.return_value = 1
        execute()
        self.assertEqual(self.tasks.get(self.account, ident)['status'], 'absorbed')
        self.assertEqual(stages, ['work','work','verify'])
        self.assertEqual(verifier.run.call_count, 2)
