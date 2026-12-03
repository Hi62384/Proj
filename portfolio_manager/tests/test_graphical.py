"""Check private virtual displays using two non-sensitive project fixtures."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from portfolio_manager.coordinator import Coordinator
from portfolio_manager.graphical import GraphicalWorkers
from portfolio_manager.resources import ResourceLimits
from portfolio_manager.tests.test_runner import _record


def project_fixture(repo, project, content):
    before = _record(repo, project)
    folder = before.parent.parent / project.lower()
    work = folder / 'work'
    work.mkdir(parents=True)
    before.rename(folder / 'project.md')
    doc = work / 'fixture.txt'
    doc.write_text(content, encoding='utf-8')
    return doc


class GraphicalRulesTests(unittest.TestCase):
    def test_project_scope_rejects_other_project_file_without_launching(self):
        with TemporaryDirectory() as temp:
            root, repo = Path(temp), Path(temp) / 'repo'
            project_fixture(repo, 'FAKE-001', 'First')
            second = project_fixture(repo, 'FAKE-002', 'Other')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            service = GraphicalWorkers(coordinator, ResourceLimits(coordinator))
            self.addCleanup(service.close)
            with self.assertRaisesRegex(ValueError, 'outside the permitted directory'):
                service.start('FAKE-001', 'text', second)
            with self.assertRaisesRegex(ValueError, 'supported graphical application'):
                service.start('FAKE-002', 'unapproved', second)


@unittest.skipUnless(os.environ.get('PM_TEST_GRAPHICS') == '1', 'Explicit isolated graphical fixture opt-in')
class GraphicalDisplayTests(unittest.TestCase):
    def test_two_real_displays_have_independent_preview_input_and_shutdown(self):
        with TemporaryDirectory() as temp:
            root, repo = Path(temp), Path(temp) / 'repo'
            first, second = 'FAKE-001', 'FAKE-002'
            doc1 = project_fixture(repo, first, 'Private display one')
            doc2 = project_fixture(repo, second, 'A different independent display')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            limits = ResourceLimits(coordinator)
            service = GraphicalWorkers(coordinator, limits)
            try:
                limits.update(ai_turns=4, browser_sessions=2, reduced=True, max_workers=4,
                              graphical_cpu_seconds=41, graphical_address_mib=1024)
                first_display = service.start(first, 'text', doc1).result(timeout=45)
                self.assertTrue(first_display['ready'])
                self.assertEqual((first_display['cpu_seconds'], first_display['address_mib']), (41, 1024))
                self.assertGreaterEqual(first_display['priority'], 10)
                with self.assertRaisesRegex(ValueError, 'limit'):
                    service.start(second, 'text', doc2)
                limits.update(ai_turns=4, browser_sessions=2, reduced=False, max_workers=4,
                              graphical_sessions=2, graphical_cpu_seconds=51, graphical_address_mib=1536)
                second_display = service.start(second, 'text', doc2).result(timeout=45)
                self.assertTrue(second_display['ready'])
                self.assertEqual((second_display['cpu_seconds'], second_display['address_mib']), (51, 1536))
                frame1 = service.command(first, 'screenshot').result(timeout=8)
                frame2 = service.command(second, 'screenshot').result(timeout=8)
                self.assertTrue(frame1.startswith(b'\x89PNG\r\n\x1a\n'))
                self.assertNotEqual(frame1, frame2)
                self.assertTrue(service.command(first, 'key', key='Return').result(timeout=8)['input'])
                deadline = monotonic() + 8
                while service.busy(first) and monotonic() < deadline:
                    sleep(.05)
                self.assertFalse(service.busy(first))
                self.assertEqual(service.command(second, 'screenshot').result(timeout=8), frame2)
                coordinator.stop_all(emergency=True)
                service.stop_all()
                with self.assertRaisesRegex(ValueError, 'Resume Portfolio Manager'):
                    service.start(first, 'text', doc1)
                self.assertFalse(service.active(second))
                deadline = monotonic() + 8
                while service.busy(second) and monotonic() < deadline:
                    sleep(.05)
                self.assertFalse(service.busy(second))
                self.assertEqual(doc1.read_text(encoding='utf-8'), 'Private display one')
                saved = ResourceLimits(coordinator).snapshot()
                self.assertEqual(saved['effective_graphical'], 2)
                self.assertEqual((saved['graphical_cpu_seconds'], saved['graphical_address_mib']), (51, 1536))
            finally:
                service.close()
