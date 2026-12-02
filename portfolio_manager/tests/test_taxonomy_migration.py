from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from business_portfolio.tools import build_browser
from portfolio_manager.integration import ManagerHost
from portfolio_manager.taxonomy_migration import CROSSWALK, apply, plan, rollback
from portfolio_manager.tests.test_runner import _record


class TaxonomyMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / 'repo'
        prior = _record(self.repo, 'GAME-001')
        self.portfolio = self.repo / 'business_portfolio'
        template = self.portfolio / 'tools/browser_template.html'
        template.parent.mkdir()
        source = Path(__file__).resolve().parents[2] / 'business_portfolio/tools/browser_template.html'
        template.write_bytes(source.read_bytes())
        old_niche = prior.parent.parent
        niche = old_niche.with_name('digital-products')
        old_niche.rename(niche)
        metadata = niche / 'NICHE.json'
        data = json.loads(metadata.read_text(encoding='utf-8'))
        data.update(path='digital-products', working=True)
        metadata.write_text(json.dumps(data), encoding='utf-8')
        legacy = niche / 'projects' / prior.name
        meta, body = build_browser.parse_project(legacy.read_text(encoding='utf-8'))
        meta['niche_path'] = 'digital-products'
        self.record = niche / 'game-001-example' / 'project.md'
        self.artifact = self.record.parent / 'work' / '.fixture' / 'artifact.bin'
        self.artifact.parent.mkdir(parents=True)
        self.artifact.write_bytes(b'\x00\x17')
        self.record.write_text('---\n' + json.dumps(meta) + '\n---\n\n' + body, encoding='utf-8')
        legacy.unlink()
        legacy.parent.rmdir()

    def test_dry_run_apply_reconnect_and_rollback(self):
        original = self.record.read_bytes()
        path = self.record.relative_to(self.repo).as_posix()
        host = ManagerHost(self.repo, self.repo / 'state')
        self.addCleanup(host.close)
        workspace = host.workspace('a' * 32, {'path': path})
        report = plan(self.portfolio)
        self.assertEqual(len(report['niches']), 24)
        self.assertEqual(self.record.read_bytes(), original)
        run = apply(self.portfolio)
        self.assertFalse(self.record.exists())
        catalog = build_browser.load_portfolio(self.portfolio)
        project, = catalog['records']
        self.assertEqual((project['id'], project['niche_path']), ('GAME-001', 'functional-products'))
        new_artifact = self.portfolio / project['path'].rsplit('/', 1)[0] / 'work/.fixture/artifact.bin'
        self.assertEqual(new_artifact.read_bytes(), b'\x00\x17')
        self.assertEqual(host.get_workspace(workspace['id'])['selection'], 'business_portfolio/' + project['path'])
        self.assertTrue((self.portfolio / CROSSWALK).is_file())
        rollback(self.portfolio, run)
        self.assertEqual(self.record.read_bytes(), original)
        self.assertEqual(self.artifact.read_bytes(), b'\x00\x17')
        self.assertFalse((self.portfolio / CROSSWALK).exists())

    def test_rollback_refuses_to_overwrite_new_work(self):
        run = apply(self.portfolio)
        moved = next(iter(build_browser.load_portfolio(self.portfolio)['records']))
        artifact = (self.portfolio / moved['path']).parent / 'work/new-note.txt'
        artifact.write_text('New work after migration', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'active tree has changed'):
            rollback(self.portfolio, run)
        self.assertEqual(artifact.read_text(encoding='utf-8'), 'New work after migration')
        self.assertTrue((run / 'original').is_dir())

    def test_unknown_inputs_and_failed_validation_preserve_the_live_tree(self):
        extra = self.record.parent.parent / 'unclassified.md'
        extra.write_text('Preserve this', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Unmapped files'):
            apply(self.portfolio)
        self.assertEqual(extra.read_text(encoding='utf-8'), 'Preserve this')
        extra.unlink()
        load = build_browser.load_portfolio
        with patch.object(build_browser, 'load_portfolio', side_effect=[load(self.portfolio), ValueError('Injected')]):
            with self.assertRaisesRegex(ValueError, 'Injected'):
                apply(self.portfolio)
        self.assertTrue(self.record.is_file())
        self.assertFalse((self.portfolio / CROSSWALK).exists())
