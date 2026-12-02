import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest

from business_portfolio.tools.build_browser import parse_project
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.project_management import create_project
from portfolio_manager.project_update import snapshot_sha256
from portfolio_manager.research import ResearchJobs, TEMPLATES
from portfolio_manager.tests.test_project_update import VERIFIED_BODY, verified_fields
from portfolio_manager.tests.test_runner import _record


class ResearchJobTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.repo = root / 'repo'
        _record(self.repo, 'TEST-001')
        source = Path(__file__).resolve().parents[2]
        template = self.repo / 'business_portfolio/tools/browser_template.html'
        template.parent.mkdir()
        template.write_bytes((source / 'business_portfolio/tools/browser_template.html').read_bytes())
        for name in TEMPLATES.values():
            (self.repo / name).write_bytes((source / name).read_bytes())
        self.project = create_project(self.repo, 'business_portfolio/niches/demo')
        self.path = self.repo / self.project['path']
        self.coordinator = Coordinator(self.repo, root / 'private/state.sqlite3')

    def jobs(self, turn):
        result = ResearchJobs(self.coordinator, turn)
        self.addCleanup(lambda: result.executor.shutdown(wait=True))
        self.addCleanup(result.close)
        return result

    def terminal(self, jobs, selection=None):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            row = jobs.latest(selection or self.project['path'])
            if row and row['status'] not in {'running', 'queued'}:
                return row
            time.sleep(.03)
        self.fail('Research job did not settle.')

    def result(self):
        raw = self.path.read_text(encoding='utf-8')
        meta, _ = parse_project(raw)
        meta.update(title='Verified tool', record_type='product_candidate', draft=False,
                    project_update_base_sha256=snapshot_sha256(raw))
        meta.update(verified_fields())
        return '---\n' + json.dumps(meta) + '\n---\n\n' + VERIFIED_BODY + '\nhttps://example.test/fresh'

    def test_resume_from_draft_and_advance_only_after_independent_review(self):
        report = self.result()
        original = self.path.read_bytes()
        called = []
        stop_b = threading.Event()

        def turn(ident, stage, prompt, stop, emit, save_thread):
            called.append(stage)
            save_thread('session-' + stage)
            if stage == '1a':
                emit('RESEARCH_SOURCE_OPENED', 'https://example.test/initial')
                return {'kind': 'result', 'summary': 'first draft'}
            self.assertIn('first draft', prompt)
            if not stop_b.is_set():
                stop_b.set()
                raise InterruptedError('Interrupted after draft')
            emit('RESEARCH_SOURCE_OPENED', 'https://example.test/fresh')
            return {'kind': 'result', 'summary': report}

        jobs = self.jobs(turn)
        ident = jobs.start_project(self.project['path'], budget='25.50', days=14)
        stopped = self.terminal(jobs)
        self.assertEqual(stopped['status'], 'interrupted')
        self.assertEqual(self.path.read_bytes(), original)
        jobs.resume(self.project['path'])
        self.assertEqual(self.terminal(jobs)['status'], 'complete')
        self.assertEqual(called, ['1a', '1b', '1b'])
        meta, _ = parse_project(self.path.read_text(encoding='utf-8'))
        self.assertEqual(meta['project_phase'], 'working_phase_2')
        self.assertEqual(meta['phase_history'][-1]['research_run_id'], ident)
        self.assertFalse(meta['execution_authorized'])

    def test_no_go_is_retained_without_modifying_project(self):
        original = self.path.read_bytes()
        jobs = self.jobs(lambda *args: {'kind': 'owner', 'summary': 'NO_GO: The free alternative meets the need.'})
        jobs.start_project(self.project['path'], instructions='Investigate a small utility.')
        row = self.terminal(jobs)
        self.assertEqual(row['status'], 'needs review')
        self.assertIn('NO_GO', row['report'])
        self.assertEqual(self.path.read_bytes(), original)

    def test_result_without_host_observed_page_open_is_not_imported(self):
        original = self.path.read_bytes()
        jobs = self.jobs(lambda *args: {'kind': 'result', 'summary': 'Unsubstantiated draft'})
        jobs.start_project(self.project['path'])
        row = self.terminal(jobs)
        self.assertEqual(row['status'], 'failed')
        self.assertIn('No direct page opens', row['detail'])
        self.assertEqual(self.path.read_bytes(), original)

    def test_portfolio_discovery_saves_report_without_creating_project(self):
        original = self.path.read_bytes()

        def turn(ident, stage, prompt, stop, emit, save_thread):
            self.assertIn('CAD 150/month sustainable income', prompt)
            self.assertIn('Entire portfolio', prompt)
            self.assertIn('report-only run', prompt)
            url = 'https://example.test/' + stage
            emit('RESEARCH_SOURCE_OPENED', url)
            return {'kind': 'result', 'summary': 'Opportunity evidence and tradeoffs: ' + url}

        jobs = self.jobs(turn)
        jobs.start_discovery('business_portfolio/niches')
        row = self.terminal(jobs, 'business_portfolio/niches')
        self.assertEqual(row['status'], 'complete')
        self.assertIn('https://example.test/1b', row['report'])
        self.assertEqual(self.path.read_bytes(), original)
