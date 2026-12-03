"""Check private virtual displays using two non-sensitive project fixtures."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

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
    def test_agent_export_stays_in_private_run_and_rejects_invalid_formats(self):
        import threading
        from portfolio_manager.worker_graphical import command
        with TemporaryDirectory() as temp:
            run = Path(temp)
            result = Future(); result.set_result(b'\x89PNG\r\n\x1a\nfixture')
            graphical = Mock()
            graphical.agent_command.return_value = result
            args = {'operation': 'export', 'x': 0, 'y': 0, 'key': '', 'text': 'png'}
            saved = command(graphical, 'FAKE-001', args, threading.Event(), run)
            path = run / 'graphical-exports' / saved['filename']
            self.assertTrue(path.is_file())
            self.assertEqual(path.read_bytes(), result.result())
            self.assertNotIn(str(run), str(saved))
            with self.assertRaisesRegex(ValueError, 'blend or png'):
                command(graphical, 'FAKE-001', {**args, 'text': '../outside'}, threading.Event(), run)
            self.assertEqual(graphical.agent_command.call_count, 1)

    def test_agent_sharing_is_opt_in_project_scoped_and_revocable(self):
        from concurrent.futures import ThreadPoolExecutor
        with TemporaryDirectory() as temp:
            root, repo = Path(temp), Path(temp) / 'repo'
            project_fixture(repo, 'FAKE-001', 'First')
            project_fixture(repo, 'FAKE-002', 'Second')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            service = GraphicalWorkers(coordinator, ResourceLimits(coordinator))
            done = Future(); done.set_result({'ready': True})
            executor = ThreadPoolExecutor(max_workers=1)
            session = SimpleNamespace(closing=None, action=done, active=True, accepts_input=True,
                                      agent_shared=False, executor=executor, run=lambda command: command)
            service.sessions['FAKE-001'] = session
            try:
                with self.assertRaisesRegex(ValueError, 'not shared'):
                    service.agent_command('FAKE-001', 'screenshot')
                service.share_with_agent('FAKE-001', True)
                self.assertEqual(service.agent_command('FAKE-001', 'click', x=10, y=20).result(timeout=5),
                                 {'operation': 'click', 'x': 10, 'y': 20})
                with self.assertRaisesRegex(ValueError, 'not shared'):
                    service.agent_command('FAKE-002', 'screenshot')
                with self.assertRaisesRegex(ValueError, 'Invalid'):
                    service.agent_command('FAKE-001', 'type', text='\n')
                service.share_with_agent('FAKE-001', False)
                with self.assertRaisesRegex(ValueError, 'not shared'):
                    service.agent_command('FAKE-001', 'screenshot')
            finally:
                service.sessions.clear(); executor.shutdown(wait=True); service.close()

    def test_failed_cleanup_keeps_worker_slot_reserved(self):
        with TemporaryDirectory() as temp:
            root, repo = Path(temp), Path(temp) / 'repo'
            project_fixture(repo, 'FAKE-001', 'Fixture')
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            service = GraphicalWorkers(coordinator, ResourceLimits(coordinator))
            failed = Future()
            failed.set_exception(RuntimeError('Shutdown could not be confirmed'))
            executor = Mock()
            service.sessions['FAKE-001'] = SimpleNamespace(closing=failed, action=None, active=False,
                                                           executor=executor)
            self.assertTrue(service.busy('FAKE-001'))
            self.assertIn('shutdown could not be confirmed', service.cleanup_error('FAKE-001'))
            executor.shutdown.assert_not_called()
            with self.assertRaisesRegex(ValueError, 'already has a graphical worker'):
                service.start('FAKE-001', 'text', repo / 'business_portfolio/niches/demo/fake-001/work/fixture.txt')
            service.sessions.clear()
            service.close()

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
    def test_export_reader_rejects_symlinks_and_oversized_files(self):
        source = Path(__file__).resolve().parents[1] / 'graphical_child.py'
        prefix = ['wsl.exe', '-d', os.environ.get('PORTFOLIO_GRAPHICAL_WSL_DISTRO', 'Ubuntu'), '--exec'] if os.name == 'nt' else []
        mapped = (subprocess.check_output([*prefix, '/usr/bin/wslpath', '-a', '-u', str(source)],
                                          timeout=20).decode().strip() if prefix else str(source))
        program = '''import base64, os, pathlib, runpy, sys, tempfile
export = runpy.run_path(sys.argv[1])['export_file']
with tempfile.TemporaryDirectory() as folder:
 p = pathlib.Path(folder) / 'portfolio-output.blend'
 p.write_bytes(b'fixture')
 assert base64.b64decode(export('blend', folder)) == b'fixture'
 p.unlink(); p.symlink_to('/etc/passwd')
 try: export('blend', folder)
 except ValueError: pass
 else: raise AssertionError('symlink was accepted')
 p.unlink()
 with p.open('wb') as f: f.truncate(16 * 1024 * 1024 + 1)
 try: export('blend', folder)
 except ValueError: pass
 else: raise AssertionError('oversized output was accepted')
'''
        subprocess.run([*prefix, '/usr/bin/python3', '-I', '-B', '-c', program, mapped],
                       check=True, capture_output=True, timeout=30)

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
                with self.assertRaisesRegex(ValueError, 'not shared'):
                    service.agent_command(first, 'screenshot')
                service.share_with_agent(first, True)
                self.assertTrue(service.agent_command(first, 'screenshot').result(timeout=8).startswith(b'\x89PNG'))
                with self.assertRaisesRegex(ValueError, 'not shared'):
                    service.agent_command(second, 'screenshot')
                with self.assertRaisesRegex(ValueError, 'Invalid'):
                    service.agent_command(first, 'click', x=9999, y=0)
                service.share_with_agent(first, False)
                with self.assertRaisesRegex(ValueError, 'not shared'):
                    service.agent_command(first, 'screenshot')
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


@unittest.skipUnless(os.environ.get('PM_TEST_BLENDER') == '1', 'Explicit isolated Blender fixture opt-in')
class BlenderDisplayTests(unittest.TestCase):
    def test_missing_camera_reports_actionable_error(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            work = project_fixture(repo, 'FAKE-001', 'Fixture').parent
            fixture = work / 'no-camera.blend'
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            workers = GraphicalWorkers(coordinator, ResourceLimits(coordinator))
            prefix = ['wsl.exe', '-d', workers.distribution, '--exec'] if os.name == 'nt' else []
            mapped = (subprocess.check_output([*prefix, '/usr/bin/wslpath', '-a', '-u', str(fixture)],
                                              timeout=20).decode().strip() if prefix else str(fixture))
            subprocess.run([*prefix, '/usr/bin/blender', '--background', '--factory-startup', '--disable-autoexec',
                            '-noaudio', '--threads', '2', '--python-expr',
                            'import bpy,sys; bpy.context.scene.camera=None; bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])',
                            '--', mapped], check=True, capture_output=True, timeout=60)
            try:
                with self.assertRaisesRegex(ValueError, 'no active camera'):
                    workers.start('FAKE-001', 'blender_render', fixture).result(timeout=110)
            finally:
                workers.close()

    def run_fixture(self, application):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            work = project_fixture(repo, 'FAKE-001', 'Fictional project').parent
            fixture = work / 'fixture.blend'
            coordinator = Coordinator(repo, root / 'state' / 'coordinator.sqlite3')
            workers = GraphicalWorkers(coordinator, ResourceLimits(coordinator))
            prefix = ['wsl.exe', '-d', workers.distribution, '--exec'] if os.name == 'nt' else []
            mapped = (subprocess.check_output([*prefix, '/usr/bin/wslpath', '-a', '-u', str(fixture)],
                                             timeout=20).decode().strip() if prefix else str(fixture))
            subprocess.run([*prefix, '/usr/bin/blender', '--background', '--factory-startup', '--disable-autoexec',
                            '-noaudio', '--threads', '2', '--python-expr',
                            'import bpy,sys; bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])', '--', mapped],
                           check=True, capture_output=True, timeout=60)
            original = fixture.read_bytes()
            self.assertTrue(original.startswith(b'BLENDER'))
            try:
                ready = workers.start('FAKE-001', application, fixture).result(timeout=110)
                self.assertTrue(ready['ready'])
                first_frame = workers.command('FAKE-001', 'screenshot').result(timeout=12)
                self.assertTrue(first_frame.startswith(b'\x89PNG'))
                if application == 'blender_render':
                    import hashlib
                    import threading
                    from portfolio_manager.worker_graphical import command as agent_command
                    self.assertTrue(ready['read_only'])
                    self.assertEqual(first_frame[16:24], b'\x00\x00\x01\x40\x00\x00\x00\xf0')
                    self.assertGreater(len(first_frame), 1000)
                    with self.assertRaisesRegex(ValueError, 'rendered preview'):
                        workers.command('FAKE-001', 'key', key='Tab')
                    workers.share_with_agent('FAKE-001', True)
                    run_dir = root / 'state' / 'test-run'; run_dir.mkdir()
                    output = agent_command(workers, 'FAKE-001',
                        {'operation': 'export', 'x': 0, 'y': 0, 'key': '', 'text': 'png'}, threading.Event(), run_dir)
                    exported = run_dir / 'graphical-exports' / output['filename']
                    self.assertEqual(exported.read_bytes(), first_frame)
                    self.assertEqual(output['sha256'], hashlib.sha256(first_frame).hexdigest())
                    self.assertIn('unverified', output['status'])
                else:
                    self.assertIn('document', ready['title'].casefold())
                    self.assertTrue(workers.command('FAKE-001', 'click', x=320, y=260).result(timeout=8)['input'])
                    self.assertTrue(workers.command('FAKE-001', 'key', key='Tab').result(timeout=8)['input'])
                    deadline = monotonic() + 8
                    while monotonic() < deadline:
                        if workers.command('FAKE-001', 'screenshot').result(timeout=12) != first_frame:
                            break
                        sleep(.2)
                    else:
                        self.fail('Blender preview did not change after input.')
                workers.stop('FAKE-001')
                deadline = monotonic() + 8
                while workers.busy('FAKE-001') and monotonic() < deadline:
                    sleep(.05)
                self.assertFalse(workers.busy('FAKE-001'))
                self.assertEqual(fixture.read_bytes(), original)
            finally:
                workers.close()

    def test_blender_cpu_renders_a_read_only_project_preview(self):
        self.run_fixture('blender_render')

    @unittest.skipUnless(os.environ.get('PM_TEST_BLENDER_GUI') == '1', 'Explicit interactive Blender fixture opt-in')
    def test_blender_opens_a_project_and_responds_on_the_private_display(self):
        self.run_fixture('blender')
