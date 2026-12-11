from contextlib import closing, contextmanager
import hashlib
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock
import tempfile
import unittest
from pathlib import Path

from portfolio_manager.public_execution import validate_targets, verify_result, read_receipt


class PublicTargetTests(unittest.TestCase):
    def setUp(self):
        self.target = dict(platform='Example Store', host='example.org', criteria='Public product page is accessible')
        self.claim = dict(project_id='P-001', task_id='release-01', record_sha256='a'*64,
                          task=dict(id='release-01', verification=dict(kind='public_target',
                          phase='working_phase_3', target=self.target, record_sha256='a'*64)))
        self.url = 'https://example.org/products/actual-product'
        self.response = dict(kind='result', summary=json.dumps({'url': self.url}))

    def test_requires_all_target_fields(self):
        self.assertEqual(validate_targets({'release': [self.target], 'marketing': [self.target]})['release'], [self.target])
        for bad in ({'release': [self.target], 'marketing': []},
                    {'release': [dict(self.target, host='127.0.0.1')], 'marketing': [self.target]}):
            with self.assertRaises(ValueError):
                validate_targets(bad)

    def test_requires_exact_direct_open(self):
        def verdict(prompt, emit):
            emit('RESEARCH_SOURCE_OPENED', 'https://example.org/other')
            return dict(kind='result', summary=json.dumps(dict(verdict='GO', url=self.url, report='Looks good')))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                verify_result(self.claim, self.response, verdict, tmp)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_verified_result_bound_to_target_and_project(self):
        def verdict(prompt, emit):
            emit('RESEARCH_SOURCE_OPENED', self.url)
            return dict(kind='result', summary=json.dumps(dict(verdict='GO', url=self.url, report='Public listing matches project.')))
        with tempfile.TemporaryDirectory() as tmp:
            result = verify_result(self.claim, self.response, verdict, tmp)
            self.assertEqual(result['kind'], 'verified_public_target')
            self.assertEqual(read_receipt(result['path'], 'P-001', self.claim['task'])['url'], self.url)
            with self.assertRaises(ValueError):
                read_receipt(result['path'], 'OTHER-001', self.claim['task'])

    def test_wrong_host_and_homepage_are_not_evidence(self):
        for url in ('https://example.org/', 'https://example.org.evil.com/product',
                    'https://example.org/product?token=secret'):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                verify_result(self.claim, dict(summary=json.dumps({'url':url})), lambda *_: None, tmp)

    def test_verified_software_delivery_allows_empty_source_and_rejects_tampering(self):
        from portfolio_manager.delivery_context import _public_delivery_scope
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            project = root / 'project'
            work = project / 'work'
            work.mkdir(parents=True)
            package = work / 'package.zip'
            package.write_bytes(b'PK verified software package')
            empty = work / '__init__.py'
            empty.write_bytes(b'')
            sha = lambda data: hashlib.sha256(data).hexdigest()
            files = {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in (package, empty)}
            db_path = root / 'private' / 'state.sqlite3'
            run = db_path.parent / 'worker-runs' / 'P-001' / 'fixture'
            run.mkdir(parents=True)
            candidate = run / 'verified-development.json'
            candidate.write_text(json.dumps({'candidate': files, 'original': {'PROJECT.md': 'record'}}), encoding='utf-8')
            candidate_sha = sha(candidate.read_bytes())
            review = run / 'independent-review.json'
            review.write_text(json.dumps(dict(project_id='P-001', record_sha256='record',
                candidate_sha256=candidate_sha, files=files, report='Verified fixture.')), encoding='utf-8')
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute('CREATE TABLE history (project_id TEXT, kind TEXT, detail TEXT)')
                db.execute('INSERT INTO history VALUES (?, ?, ?)', ('P-001', 'verified_phase_2', json.dumps(dict(
                    evidence=dict(path=str(candidate), sha256=candidate_sha, independent_review=sha(review.read_bytes()))))))
            @contextmanager
            def database():
                with closing(sqlite3.connect(db_path)) as db:
                    db.row_factory = sqlite3.Row
                    yield db
            coordinator = SimpleNamespace(db_path=db_path, _database=database,
                                          control=lambda: {'stopped': False, 'emergency': False})
            host = SimpleNamespace(repo=root, coordinator=coordinator)
            meta = dict(id='P-001', title='Product', execution_targets={'release': [self.target], 'marketing': [self.target]},
                        phase_history=[dict(**{'from': 'working_phase_2', 'to': 'working_phase_3'},
                            evidence='Integrated Phase 2: independently reviewed, executable tests passed, candidate SHA-256 ' + candidate_sha)])
            args = (host, project / 'project.md', meta, 'working_phase_3', 'project-P-001', {'milestones': []}, {'content_sha256': 'a'*64})
            scope = _public_delivery_scope(*args)
            self.assertEqual([item['name'] for item in scope['files']], ['package.zip'])
            empty.write_bytes(b'changed after verification')
            with self.assertRaisesRegex(ValueError, 'build has changed'):
                _public_delivery_scope(*args)

    def test_legacy_partial_release_reconciles_before_phase_advancement(self):
        from portfolio_manager.project_work import ProjectWork
        from business_portfolio.tools.project_workflow import phase_of
        from business_portfolio.tools.income_models import PRODUCT
        from unittest.mock import patch
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = SimpleNamespace(repo=root, coordinator=Mock(), research=Mock(), workspace_lock=threading.RLock())
            host.coordinator.advance_integrated_build.return_value = False
            host.coordinator.advance_public_phase.side_effect = AssertionError('Must migrate first')
            host.research.latest.return_value = None
            path = root / 'project.md'
            meta = dict(id='P-001', workflow_version=3, project_phase='working_phase_4',
                        execution_targets={'release': [self.target, dict(self.target, platform='Other')], 'marketing': [self.target]},
                        verified_public_results={'release': [{'platform': self.target['platform']}]})
            work = ProjectWork(host)
            with patch.object(work, '_project', return_value=(path, meta)), patch('business_portfolio.tools.income_models.income_model', return_value=PRODUCT):
                self.assertEqual(phase_of(meta), 'working_phase_4')
                result = work.start(str(path))
            self.assertIn('Reconstructing', result)
            host.research.start_plan_upgrade.assert_called_once()
            host.coordinator.advance_public_phase.assert_not_called()
