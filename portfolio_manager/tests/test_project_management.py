"""Exercise real niche/project creation, recoverable removal and rollback."""
import json
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from business_portfolio.tools import build_browser
from portfolio_manager.project_management import create_niche, create_project, delete_niche, delete_project, set_project_deadline
from portfolio_manager.tests.test_runner import _record


class ProjectManagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.existing = _record(self.repo, 'TEST-001')
        target = self.repo / 'business_portfolio/tools/browser_template.html'
        target.parent.mkdir(parents=True)
        template = Path(__file__).resolve().parents[2] / 'business_portfolio/tools/browser_template.html'
        target.write_bytes(template.read_bytes())
        self.selection = 'business_portfolio/niches/demo'
        self.portfolio = self.repo / 'business_portfolio'
        build_browser.build(self.portfolio)

    def test_discovery_reuses_only_the_intended_structural_parent(self):
        from dataclasses import replace
        from portfolio_manager.discovery import VerifiedProject
        from portfolio_manager.tests.test_project_update import VERIFIED_BODY, verified_fields

        first_parent = create_project(self.repo, self.selection, 'First content batch')
        second_parent = create_project(self.repo, self.selection, 'Second content batch')
        first_plan = VerifiedProject('first-child-key', 'fixture', 'demo', 'Publish', VERIFIED_BODY,
                                     7, '0', 'P2', verified_fields()['research_verification'], ('YouTube',))
        first = create_project(self.repo, self.selection, 'Publish', parent_project=first_parent['id'],
                               discovery=first_plan)
        second_plan = replace(first_plan, key='second-child-key')
        second = create_project(self.repo, self.selection, 'Publish', parent_project=second_parent['id'],
                                discovery=second_plan)
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(create_project(self.repo, self.selection, 'Publish', parent_project=second_parent['id'],
                                        discovery=second_plan)['id'], second['id'])
        with self.assertRaisesRegex(ValueError, 'active parent project'):
            create_project(self.repo, self.selection, 'Publish', parent_project='MISSING-999', discovery=first_plan)
        with self.assertRaisesRegex(ValueError, 'moved to another parent'):
            create_project(self.repo, self.selection, 'Publish', parent_project=second_parent['id'], discovery=first_plan)

    def test_deleting_finished_record_preserves_details_and_current_artifact_location(self):
        from portfolio_manager.project_lifecycle import set_phase, read_completions

        created = create_project(self.repo, self.selection, 'Finished example')
        path = self.repo / created['path']
        meta, body = build_browser.parse_project(path.read_text(encoding='utf-8'))
        meta.update(project_phase='working_phase_4', draft=False)
        path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
        (path.parent / 'work/deliverable.txt').write_text('Retained deliverable', encoding='utf-8')
        set_phase(self.repo, path, 'complete', actor='codex', evidence='Fixture evidence', description='Fixture',
                  sale_urls=['https://example.test/store'], marketing_urls=['https://example.test/promo'])
        completion = read_completions(self.repo)[0]
        with patch('portfolio_manager.project_management.build_browser.build', side_effect=RuntimeError('interrupted')):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                delete_project(self.repo, path)
        self.assertEqual(read_completions(self.repo)[0], completion)
        self.assertTrue(path.is_file())
        deleted = delete_project(self.repo, path)
        preserved = read_completions(self.repo)[0]
        self.assertEqual(preserved['completed_record'], completion['completed_record'])
        self.assertEqual(preserved['recovery_project'], deleted['trash_path'] + '/project.md')
        self.assertEqual((self.repo / preserved['artifact_directory'] / 'deliverable.txt').read_text(),
                         'Retained deliverable')

    def test_new_projects_are_distinct_phase1_placeholders_directly_under_niche(self):
        first = create_project(self.repo, self.selection)
        second = create_project(self.repo, self.selection)
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(first['title'], 'Empty project')
        self.assertNotIn('/projects/', first['path'])
        path = self.repo / first['path']
        meta, body = build_browser.parse_project(path.read_text(encoding='utf-8'))
        self.assertEqual(meta['project_phase'], 'working_phase_1')
        self.assertEqual(meta['source_ids'], [])
        self.assertTrue(meta['draft'])
        self.assertFalse(meta['execution_authorized'])
        self.assertEqual(meta['commercial_validation'], 'unvalidated')
        self.assertEqual(meta['delivery_window_days'], {'minimum': 2, 'maximum': 21})
        self.assertTrue((path.parent / 'work/.gitkeep').is_file())
        self.assertIn('## Phase 4 — Marketing execution', body)
        self.assertEqual(meta['workflow_version'], 3)
        self.assertIn('## Phase 1b verification', body)
        ids = {row['id'] for row in build_browser.load_portfolio(self.portfolio)['records']}
        self.assertEqual(ids, {'TEST-001', first['id'], second['id']})

    def test_niche_removal_preserves_finished_artifacts_evidence_and_rolls_back_receipts(self):
        from portfolio_manager.project_lifecycle import set_phase, read_completions

        niche = create_niche(self.repo, self.selection, 'Completed work')
        project = create_project(self.repo, niche['path'], 'Completed fixture')
        path = self.repo / project['path']
        meta, body = build_browser.parse_project(path.read_text(encoding='utf-8'))
        meta.update(project_phase='working_phase_4', draft=False)
        path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
        proof = path.parent / 'work/evidence.txt'
        proof.write_text('Verified local fixture evidence', encoding='utf-8')
        set_phase(self.repo, path, 'complete', actor='codex', evidence='Fixture evidence', description='Fixture',
                  sale_urls=['https://example.test/store'], marketing_urls=['https://example.test/promo'])
        receipt_path = self.portfolio / 'completed_projects' / (project['id'] + '.json')
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        receipt['outcome_evidence'] = {'path': proof.relative_to(self.repo).as_posix(),
                                     'sha256': hashlib.sha256(proof.read_bytes()).hexdigest()}
        receipt_path.write_text(json.dumps(receipt), encoding='utf-8')
        receipt_before = receipt_path.read_bytes()
        with patch('portfolio_manager.project_management.build_browser.build', side_effect=RuntimeError('interrupted')):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                delete_niche(self.repo, niche['path'])
        self.assertTrue(path.is_file())
        self.assertEqual(receipt_path.read_bytes(), receipt_before)
        deletion = delete_niche(self.repo, niche['path'])
        preserved, = read_completions(self.repo)
        self.assertEqual(preserved['completed_record'], receipt['completed_record'])
        self.assertEqual(preserved['source_project'], project['path'])
        self.assertEqual(preserved['outcome_evidence']['original_path'], proof.relative_to(self.repo).as_posix())
        restored = self.repo / preserved['outcome_evidence']['path']
        self.assertTrue(restored.is_relative_to(self.repo / deletion['trash_path']))
        self.assertEqual(restored.read_text(), 'Verified local fixture evidence')
        self.assertEqual(hashlib.sha256(restored.read_bytes()).hexdigest(), preserved['outcome_evidence']['sha256'])
        self.assertEqual(restored.parent, self.repo / preserved['artifact_directory'])
        self.assertTrue((self.repo / preserved['recovery_project']).is_file())

    def test_franchises_block_niche_deletion_and_moves_remain_within_their_niche(self):
        from portfolio_manager.accounts import Accounts
        from portfolio_manager.coordinator import Coordinator
        from portfolio_manager.project_management import move_project

        accounts = Accounts(Coordinator(self.repo))
        niche = create_niche(self.repo, self.selection, 'Another niche')
        owner = accounts.create('N-demo', 'Original operation')
        other = accounts.create(niche['id'], 'Other operation')
        project = create_project(self.repo, self.selection, 'Original project')
        path = self.repo / project['path']
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'between niches is not supported'):
            delete_niche(self.repo, self.selection, accounts=accounts)
        with self.assertRaisesRegex(ValueError, 'Invalid parent'):
            accounts.move(owner, other, expected_parent=None)
        with self.assertRaisesRegex(ValueError, 'Invalid parent'):
            move_project(self.repo, project['path'], other, accounts=accounts,
                         expected_sha256=hashlib.sha256(before).hexdigest())
        self.assertEqual(accounts.get(owner)['parent_id'], None)
        self.assertEqual(path.read_bytes(), before)
        self.assertTrue((self.repo / niche['path']).is_dir())

    def test_delete_project_preserves_work_and_reserves_its_id(self):
        project = create_project(self.repo, self.selection)
        record = self.repo / project['path']
        original = record.read_bytes()
        (record.parent / 'work/source.txt').write_bytes(b'preserved work')
        sibling = create_project(self.repo, self.selection)
        outcome = delete_project(self.repo, project['path'])
        self.assertFalse(record.parent.exists())
        backup = self.repo / outcome['trash_path']
        self.assertEqual((backup / 'project.md').read_bytes(), original)
        self.assertEqual((backup / 'work/source.txt').read_bytes(), b'preserved work')
        self.assertTrue((self.repo / sibling['path']).is_file())
        self.assertTrue(self.existing.is_file())
        self.assertNotIn(project['id'], {r['id'] for r in build_browser.load_portfolio(self.portfolio)['records']})
        successor = create_project(self.repo, self.selection)
        self.assertNotEqual(successor['id'], project['id'])

    def test_nested_creation_and_deadline_keep_canonical_work_intact(self):
        parent = create_project(self.repo, self.selection, 'Parent')
        child = create_project(self.repo, self.selection, 'Child', parent_project=parent['id'], window_days=7)
        path = self.repo / child['path']
        original = path.read_bytes()
        metadata, body = build_browser.parse_project(original.decode('utf-8'))
        self.assertEqual(metadata['parent_project'], parent['id'])
        self.assertEqual(metadata['delivery_window_days']['maximum'], 7)
        self.assertEqual(metadata['deadline_timezone'], 'UTC')
        with self.assertRaises(ValueError):
            create_project(self.repo, self.selection, 'Orphan', parent_project='MISSING-001')
        with self.assertRaises(ValueError):
            set_project_deadline(self.repo, path, '2030-03-04', expected_sha256='0' * 64)
        self.assertEqual(path.read_bytes(), original)
        set_project_deadline(self.repo, path, '2030-03-04', expected_sha256=hashlib.sha256(original).hexdigest())
        changed, changed_body = build_browser.parse_project(path.read_text(encoding='utf-8'))
        history = changed.pop('deadline_history')
        self.assertEqual(changed, dict(metadata, due_date='2030-03-04'))
        self.assertEqual(history[0]['previous_due_date'], metadata['due_date'])
        self.assertEqual((history[0]['due_date'], history[0]['actor'], history[0]['timezone']),
                         ('2030-03-04', 'owner', 'UTC'))
        self.assertEqual(changed_body, body)
        self.assertTrue((path.parent / 'work/.gitkeep').is_file())
        saved = path.read_bytes()
        set_project_deadline(self.repo, path, '2030-03-04', expected_sha256=hashlib.sha256(saved).hexdigest())
        repeated, _ = build_browser.parse_project(path.read_text(encoding='utf-8'))
        self.assertEqual(repeated['deadline_history'], history)
        saved = path.read_bytes()
        with patch('portfolio_manager.project_management.build_browser.build', side_effect=RuntimeError('fixture failure')):
            with self.assertRaisesRegex(RuntimeError, 'fixture failure'):
                set_project_deadline(self.repo, path, '2030-03-05', expected_sha256=hashlib.sha256(saved).hexdigest())
        self.assertEqual(path.read_bytes(), saved)

    def test_effort_estimate_is_revisable_and_stale_edits_do_not_overwrite(self):
        from portfolio_manager.project_management import set_project_effort
        project = create_project(self.repo, self.selection)
        path = self.repo / project['path']
        original = path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        for value in ('-1', '0', 'nan', '100001', '1.999'):
            with self.assertRaises(ValueError):
                set_project_effort(self.repo, path, value, expected_sha256=digest)
        self.assertEqual(path.read_bytes(), original)
        set_project_effort(self.repo, path, '12.5', expected_sha256=digest)
        saved = path.read_bytes()
        meta, _ = build_browser.parse_project(saved.decode('utf-8'))
        self.assertEqual((meta['estimated_effort_hours'], meta['effort_estimate_source']), (12.5, 'owner'))
        with self.assertRaisesRegex(ValueError, 'changed'):
            set_project_effort(self.repo, path, '20', expected_sha256=digest)
        self.assertEqual(path.read_bytes(), saved)
        set_project_effort(self.repo, path, '', expected_sha256=hashlib.sha256(saved).hexdigest())
        updated, _ = build_browser.parse_project(path.read_text(encoding='utf-8'))
        self.assertIsNone(updated['estimated_effort_hours'])
        self.assertEqual([item['estimated_hours'] for item in updated['effort_estimate_history']], [12.5, None])

    def test_delete_rejects_record_changed_since_confirmation(self):
        project = create_project(self.repo, self.selection)
        record = self.repo / project['path']
        digest = hashlib.sha256(record.read_bytes()).hexdigest()
        record.write_bytes(record.read_bytes() + b'\nA newer checkpoint.\n')
        with self.assertRaisesRegex(ValueError, 'changed after confirmation'):
            delete_project(self.repo, project['path'], expected_sha256=digest)
        self.assertTrue(record.exists())

    def test_delete_rejects_record_changed_during_file_scan(self):
        project = create_project(self.repo, self.selection)
        record = self.repo / project['path']
        original_walk = build_browser.walk_files
        def change_during_scan(folder):
            for path in original_walk(folder):
                yield path
            if folder == record.parent:
                record.write_bytes(record.read_bytes() + b'\nNewer checkpoint.\n')
        with patch('portfolio_manager.project_management.build_browser.walk_files', side_effect=change_during_scan):
            with self.assertRaisesRegex(ValueError, 'changed during deletion'):
                delete_project(self.repo, project['path'])
        self.assertTrue(record.exists())
        self.assertIn(b'Newer checkpoint.', record.read_bytes())

    def test_delete_project_checks_references_and_rolls_back_on_failure(self):
        victim = create_project(self.repo, self.selection)
        record = self.repo / victim['path']
        original = record.read_bytes()
        meta, body = build_browser.parse_project(self.existing.read_text(encoding='utf-8'))
        meta['related_projects'] = [victim['id']]
        self.existing.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'still reference'):
            delete_project(self.repo, victim['path'])
        meta['related_projects'] = []
        self.existing.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
        before_index = (self.portfolio / 'PROJECT_INDEX.json').read_bytes()
        before_browser = (self.portfolio / 'PROJECT_BROWSER.html').read_bytes()
        build = build_browser.build
        def fail_after_build(p):
            build(p)
            raise ValueError('simulated project deletion failure')
        with patch('portfolio_manager.project_management.build_browser.build', side_effect=fail_after_build):
            with self.assertRaisesRegex(ValueError, 'simulated project deletion'):
                delete_project(self.repo, victim['path'])
        self.assertEqual(record.read_bytes(), original)
        self.assertEqual((self.portfolio / 'PROJECT_INDEX.json').read_bytes(), before_index)
        self.assertEqual((self.portfolio / 'PROJECT_BROWSER.html').read_bytes(), before_browser)

    def test_create_subniche_and_recoverable_delete_preserve_record_and_work(self):
        child = create_niche(self.repo, self.selection, '3D Tools')
        meta = json.loads((self.repo / child['path'] / 'NICHE.json').read_text())
        self.assertEqual(meta['parent'], 'N-demo')
        self.assertFalse(meta['working'])
        project = create_project(self.repo, child['path'])
        path = self.repo / project['path']
        payload = path.parent / 'work/source.txt'
        payload.write_text('preserved work')
        result = delete_niche(self.repo, child['path'])
        self.assertFalse((self.repo / child['path']).exists())
        self.assertEqual(result['project_ids'], [project['id']])
        recovered = self.repo / result['trash_path'] / path.parent.name
        self.assertEqual((recovered / 'work/source.txt').read_text(), 'preserved work')
        self.assertTrue((recovered / 'project.md').is_file())
        self.assertTrue(self.existing.is_file())
        ids = {row['id'] for row in build_browser.load_portfolio(self.portfolio)['records']}
        self.assertEqual(ids, {'TEST-001'})

    def test_delete_rejects_cross_niche_project_references(self):
        child = create_niche(self.repo, self.selection, 'Linked niche')
        project = create_project(self.repo, child['path'])
        raw = self.existing.read_text(encoding='utf-8')
        meta, body = build_browser.parse_project(raw)
        meta['related_projects'] = [project['id']]
        self.existing.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'still reference'):
            delete_niche(self.repo, child['path'])
        self.assertTrue((self.repo / child['path']).is_dir())

    def test_failed_creation_or_delete_restores_tree_and_generated_views(self):
        child = create_niche(self.repo, self.selection, 'Rollback')
        original_index = (self.portfolio / 'PROJECT_INDEX.json').read_bytes()
        original_browser = (self.portfolio / 'PROJECT_BROWSER.html').read_bytes()
        real_build = build_browser.build
        def fail_after_write(portfolio):
            real_build(portfolio)
            raise ValueError('simulated rebuild failure')
        with patch('portfolio_manager.project_management.build_browser.build', side_effect=fail_after_write):
            with self.assertRaisesRegex(ValueError, 'simulated'):
                create_project(self.repo, self.selection)
            with self.assertRaisesRegex(ValueError, 'simulated'):
                delete_niche(self.repo, child['path'])
        self.assertTrue((self.repo / child['path']).is_dir())
        self.assertEqual((self.portfolio / 'PROJECT_INDEX.json').read_bytes(), original_index)
        self.assertEqual((self.portfolio / 'PROJECT_BROWSER.html').read_bytes(), original_browser)
        self.assertEqual(len(build_browser.load_portfolio(self.portfolio)['records']), 1)

    def test_reserved_duplicate_and_non_niche_selections_are_rejected(self):
        for title in ('projects', '../', 'CON', '', 'bad\nname'):
            with self.subTest(title=title), self.assertRaises(ValueError):
                create_niche(self.repo, self.selection, title)
        create_niche(self.repo, self.selection, 'Existing')
        with self.assertRaisesRegex(ValueError, 'already exists'):
            create_niche(self.repo, self.selection, 'Existing')
        for selection in ('business_portfolio/niches', self.existing.relative_to(self.repo).as_posix()):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                create_project(self.repo, selection)

    def test_linked_recovery_folder_is_rejected_without_deletion(self):
        private = self.portfolio / '.local'
        private.mkdir()
        outside = Path(self.tmp.name) / 'outside'
        outside.mkdir()
        try:
            (private / 'deleted_niches').symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            delete_niche(self.repo, self.selection)
        self.assertTrue(self.existing.is_file())
        self.assertEqual(list(outside.iterdir()), [])

    def test_deleted_project_id_is_not_reused_and_completed_receipt_survives(self):
        child = create_niche(self.repo, self.selection, 'Unique')
        project = create_project(self.repo, child['path'])
        completed = self.portfolio / 'completed_projects'
        completed.mkdir()
        receipt = completed / (project['id'] + '.json')
        receipt.write_text(json.dumps({'id': project['id'], 'project_phase': 'complete',
                                       'title': 'Previously completed project'}))
        receipt_bytes = receipt.read_bytes()
        delete_niche(self.repo, child['path'])
        recreated = create_niche(self.repo, self.selection, 'Unique')
        next_project = create_project(self.repo, recreated['path'])
        self.assertNotEqual(next_project['id'], project['id'])
        self.assertEqual(receipt.read_bytes(), receipt_bytes)

    def test_portfolio_writer_lock_prevents_creation(self):
        lock = self.portfolio / '.project-phase.lock'
        lock.write_text('another writer')
        try:
            with self.assertRaisesRegex(ValueError, 'another chat'):
                create_project(self.repo, self.selection)
            self.assertEqual(len(build_browser.load_portfolio(self.portfolio)['records']), 1)
        finally:
            lock.unlink()


if __name__ == '__main__':
    unittest.main()
