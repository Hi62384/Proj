"""Four-phase ownership, migration, verified handoffs and durable completion receipts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from business_portfolio.tools.build_browser import parse_project
from portfolio_manager.project_lifecycle import set_phase, read_completions, project_phase, recover_completion
from portfolio_manager.tests.test_runner import _record


class ProjectLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        legacy = _record(self.repo, "DEMO-101")
        self.path = legacy.parent.parent / "demo-101" / "project.md"
        self.path.parent.mkdir()
        (self.path.parent / "work").mkdir()
        self.path.write_bytes(legacy.read_bytes())
        legacy.unlink()
        meta, body = parse_project(self.path.read_text())
        meta.update(workflow_version=3, project_phase="working_phase_1")
        self.write(meta, body)
        self.selection = self.path.relative_to(self.repo).as_posix()

    def write(self, meta, body):
        self.path.write_text("---\n" + json.dumps(meta, indent=2) + "\n---\n" + body)

    def advance_to(self, number):
        # Execution-only tests seed the build-stage fixture directly. The real
        # research-to-build transaction is exercised by ResearchUpdateTests.
        meta, body = parse_project(self.path.read_text())
        current = int(project_phase(meta).rsplit('_', 1)[1])
        if current == 1 and number >= 2:
            meta['project_phase'] = 'working_phase_2'
            self.write(meta, body)
            current = 2
        for n in range(current + 1, number + 1):
            set_phase(self.repo, self.selection, "working_phase_" + str(n),
                      actor="codex", evidence="Fictional phase acceptance checks passed.")

    def complete(self):
        self.advance_to(4)
        return set_phase(self.repo, self.selection, "complete", actor="codex",
                         evidence="Fictional placements independently checked.",
                         description="A verified fictional release.",
                         sale_urls=["https://example.org/store"], marketing_urls=["https://example.org/promo"])

    def test_new_drafts_start_at_phase_1_and_legacy_is_readable(self):
        self.assertEqual(project_phase({"workflow_version": 3}), "working_phase_1")
        self.assertEqual(project_phase({}), "working_phase_2")
        for old, new in ((1,1), (2,1), (3,1), (4,2), (5,3), (6,4)):
            with self.subTest(old=old):
                self.assertEqual(project_phase({"workflow_version": 2, "project_phase": f"working_phase_{old}"}),
                                 f"working_phase_{new}")

    def test_research_cannot_advance_manually_or_by_codex(self):
        original = self.path.read_bytes()
        for actor in ('user', 'codex'):
            with self.assertRaisesRegex(ValueError, "Paste a verified Phase 1b"):
                set_phase(self.repo, self.selection, "working_phase_2", actor=actor, evidence="Claim")
        with self.assertRaisesRegex(ValueError, "Invalid phase transition"):
            set_phase(self.repo, self.selection, "working_phase_3")
        self.assertEqual(self.path.read_bytes(), original)

    def test_migration_preserves_old_body_and_progress_without_false_marketing_estimate(self):
        from business_portfolio.tools.project_workflow import upgrade_record, progress_estimate
        raw = "Historical build evidence.\n\nPhase 4 completion estimate: 96% (best guess)"
        meta = {"workflow_version": 2, "project_phase": "working_phase_4", "id": "DEMO-101"}
        migrated, body = upgrade_record(meta, raw)
        self.assertEqual(migrated["project_phase"], "working_phase_2")
        self.assertTrue(body.startswith(raw))
        self.assertEqual(progress_estimate(migrated, body), "96")
        migrated["project_phase"] = "working_phase_4"
        self.assertIsNone(progress_estimate(migrated, body))
        self.assertEqual(progress_estimate(migrated, body + "\nPhase 4 completion estimate: 15%"), "15")
        self.assertEqual(upgrade_record(migrated, body), (migrated, body))

    def test_empty_project_cannot_advance(self):
        meta, body = parse_project(self.path.read_text())
        meta.update(title="Empty project", record_type="empty_project", draft=True)
        self.write(meta, body)
        original = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Paste a verified"):
            set_phase(self.repo, self.selection, "working_phase_2")
        self.assertEqual(self.path.read_bytes(), original)

    def test_execution_codex_requires_evidence_and_cannot_skip(self):
        self.advance_to(2)
        original = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "completion evidence"):
            set_phase(self.repo, self.selection, "working_phase_3", actor="codex")
        with self.assertRaisesRegex(ValueError, "Invalid phase transition"):
            set_phase(self.repo, self.selection, "working_phase_4", actor="codex", evidence="Claim")
        self.assertEqual(self.path.read_bytes(), original)
        self.advance_to(4)
        self.assertEqual(project_phase(parse_project(self.path.read_text())[0]), "working_phase_4")

    def test_manual_execution_handoff_is_unverified_and_does_not_complete(self):
        self.advance_to(2)
        set_phase(self.repo, self.selection, "working_phase_3", actor="user")
        meta, body = parse_project(self.path.read_text())
        self.assertEqual(meta['phase_history'][-1]['actor'], "user")
        self.assertIn("MANUAL OVERRIDE", meta['phase_history'][-1]['evidence'])
        self.assertIn("NOT VERIFIED", meta['phase_history'][-1]['evidence'])
        self.assertEqual(meta['commercial_validation'], "unvalidated")
        set_phase(self.repo, self.selection, "working_phase_4", actor="user")
        meta, after = parse_project(self.path.read_text())
        self.assertEqual(meta['project_phase'], "working_phase_4")
        self.assertEqual(len([r for r in meta['phase_history'] if 'MANUAL OVERRIDE' in r['evidence']]), 2)
        self.assertEqual(body, after)
        self.assertFalse(read_completions(self.repo))
        with self.assertRaisesRegex(ValueError, "Only Codex can verify Phase 4 completion"):
            set_phase(self.repo, self.selection, "complete", actor="user",
                      description="Unverified", sale_urls=["https://example.org/store"],
                      marketing_urls=["https://example.org/post"])
        self.assertFalse(read_completions(self.repo))

    def test_codex_renames_title_without_moving_artifacts_or_changing_id(self):
        self.advance_to(2)
        artifact = self.path.parent / "work" / "finished.txt"
        artifact.write_bytes(b"Finished fictional work")
        set_phase(self.repo, self.selection, "working_phase_3", actor="codex", evidence="Acceptance passed.",
                  title="Fictional Useful Product")
        meta, _ = parse_project(self.path.read_text())
        self.assertEqual(meta["title"], "Fictional Useful Product")
        self.assertEqual(meta["id"], "DEMO-101")
        self.assertEqual(artifact.read_bytes(), b"Finished fictional work")

    def test_phase_2_cannot_handoff_an_empty_product_name(self):
        self.advance_to(2)
        meta, body = parse_project(self.path.read_text())
        meta['title'] = 'Empty project'
        self.write(meta, body)
        with self.assertRaisesRegex(ValueError, 'appropriate product name'):
            set_phase(self.repo, self.selection, 'working_phase_3', actor='codex', evidence='Claims done')
        result = set_phase(self.repo, self.selection, 'working_phase_3', actor='codex',
                           evidence='Acceptance passed', title='Useful Product')
        self.assertEqual(result['project_phase'], 'working_phase_3')

    def test_completion_requires_phase_4(self):
        self.advance_to(2)
        with self.assertRaisesRegex(ValueError, "Invalid phase transition"):
            set_phase(self.repo, self.selection, "complete", actor="codex", evidence="Claim",
                      description="Released", sale_urls=["https://example.org/store"],
                      marketing_urls=["https://example.org/post"])
        self.assertEqual(read_completions(self.repo), [])

    def test_completion_survives_original_file_deletion(self):
        meta, body = parse_project(self.path.read_text())
        meta.update(due_date='2030-04-09', deadline_timezone='UTC', platform_tags=['Godot'])
        body += '\nDetailed research finding and verified execution evidence.\n'
        self.write(meta, body)
        result = self.complete()
        self.assertEqual(result["project_phase"], "complete")
        receipt = read_completions(self.repo)[0]
        self.assertEqual(receipt["id"], "DEMO-101")
        self.assertEqual(receipt["marketing_links"], ["https://example.org/promo"])
        self.path.unlink()
        self.assertEqual(len(read_completions(self.repo)), 1)
        saved = read_completions(self.repo)[0]
        final_meta, final_body = parse_project(saved['completed_record'])
        self.assertIn('Detailed research finding', final_body)
        self.assertEqual(final_meta['project_phase'], 'complete')
        self.assertEqual(saved['niche_id'], meta['niche_id'])
        self.assertEqual(saved['niche_path'], meta['niche_path'])
        self.assertEqual(saved['due_date'], '2030-04-09')
        self.assertEqual(saved['platform_tags'], ['Godot'])
        self.assertEqual(final_meta['phase_history'][-1]['evidence'], 'Fictional placements independently checked.')

    def test_completion_receipt_preserves_parent_identity(self):
        _record(self.repo, 'DEMO-100')
        meta, body = parse_project(self.path.read_text())
        meta['parent_project'] = 'DEMO-100'
        self.write(meta, body)
        self.complete()
        self.assertEqual(read_completions(self.repo)[0]['parent_project'], 'DEMO-100')

    def test_interrupted_completion_replays_only_its_exact_prepared_record(self):
        self.advance_to(4)
        original = self.path.read_bytes()
        self.complete()
        completed = self.path.read_bytes()
        # Model process termination after the receipt commit but before the record.
        self.path.write_bytes(original)
        result = recover_completion(self.repo, self.selection)
        self.assertTrue(result['recovered'])
        self.assertEqual(self.path.read_bytes(), completed)
        self.assertFalse(recover_completion(self.repo, self.selection)['recovered'])
        self.path.write_bytes(original + b'\nNew owner work\n')
        with self.assertRaisesRegex(ValueError, 'will not overwrite'):
            recover_completion(self.repo, self.selection)
        self.assertTrue(self.path.read_bytes().endswith(b'New owner work\n'))

    def test_interrupted_reopen_removes_only_the_archived_stale_receipt(self):
        self.complete()
        receipt_path = Path(read_completions(self.repo)[0]['path'])
        old_receipt = receipt_path.read_bytes()
        set_phase(self.repo, self.selection, 'working_phase_2')
        reopened = self.path.read_bytes()
        # Model termination between the reopened record write and receipt removal.
        receipt_path.write_bytes(old_receipt)
        result = recover_completion(self.repo, self.selection)
        self.assertTrue(result['recovered'])
        self.assertEqual(result['project_phase'], 'working_phase_2')
        self.assertEqual(self.path.read_bytes(), reopened)
        self.assertFalse(receipt_path.exists())

    def test_linked_completion_directory_cannot_read_or_write_outside_the_portfolio(self):
        self.advance_to(4)
        original = self.path.read_bytes()
        outside = self.repo / 'unrelated'
        outside.mkdir()
        completion = self.repo / 'business_portfolio/completed_projects'
        try:
            completion.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('Directory links unavailable')
        (outside / 'OTHER-001.json').write_text(json.dumps(
            {'id': 'OTHER-001', 'title': 'Unrelated record', 'project_phase': 'complete'}))
        self.assertEqual(read_completions(self.repo), [])
        with self.assertRaisesRegex(ValueError, 'storage is unsafe'):
            self.complete()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(list(outside.iterdir())), 1)

    def test_completed_project_can_be_reopened_and_receipt_revoked(self):
        self.complete()
        original_receipt = Path(read_completions(self.repo)[0]['path']).read_bytes()
        set_phase(self.repo, self.selection, "working_phase_2")
        self.assertFalse(read_completions(self.repo))
        reopened, _ = parse_project(self.path.read_text())
        self.assertEqual(project_phase(reopened), "working_phase_2")
        previous, = reopened['completion_history']
        self.assertEqual((self.repo / previous['path']).read_bytes(), original_receipt)
        self.complete()
        finished = read_completions(self.repo)[0]
        self.assertEqual(finished['completion_history'], [previous])
        self.assertEqual((self.repo / previous['path']).read_bytes(), original_receipt)

    def test_reopening_refuses_receipt_for_different_record(self):
        self.complete()
        receipt_path = self.repo / "business_portfolio/completed_projects/DEMO-101.json"
        receipt = json.loads(receipt_path.read_text())
        receipt["source_project"] = "business_portfolio/niches/other/project.md"
        receipt_path.write_text(json.dumps(receipt))
        original = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "does not match"):
            set_phase(self.repo, self.selection, "working_phase_2")
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_links_and_duplicate_completion_preserve_snapshot(self):
        self.advance_to(4)
        with self.assertRaisesRegex(ValueError, "HTTP"):
            set_phase(self.repo, self.selection, "complete", actor="codex", evidence="Checks",
                      description="Finished", sale_urls=["file:///etc/passwd"],
                      marketing_urls=["https://example.org/promo"])
        self.assertFalse(read_completions(self.repo))
        self.complete()
        receipt = read_completions(self.repo)[0]
        with self.assertRaisesRegex(ValueError, "already has a snapshot"):
            set_phase(self.repo, self.selection, "complete", actor="codex", evidence="Checks",
                      description="Changed", sale_urls=["https://example.org/other"],
                      marketing_urls=["https://example.org/promo"])
        self.assertEqual(read_completions(self.repo)[0], receipt)


if __name__ == "__main__":
    unittest.main()
