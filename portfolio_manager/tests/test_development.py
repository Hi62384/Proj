import hashlib
import json
import os
import sqlite3
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from portfolio_manager.development import (BubblewrapVerifier, CandidateTestFailure, DevelopmentError, DevelopmentScope, _NODE_TEST_DRIVER, _PYTHON_TEST_LOADER, _PYTHON_CHECK_DRIVER, _test_kind, _test_result,
                                           DevelopmentWorkspace, candidate_review, apply_reviewed_candidate)
from portfolio_manager.runner import OfficialExecutor, Supervisor
from portfolio_manager.coordinator import Coordinator, CoordinatorError
from portfolio_manager.applied_verification import verify_applied
from portfolio_manager.tests.test_runner import _record


class DevelopmentTests(unittest.TestCase):
    def test_only_explicit_test_failure_provides_bounded_repair_feedback(self):
        verifier = BubblewrapVerifier('Ubuntu', capture_failure=True)
        workspace = SimpleNamespace(root=Path('fixture'), scope=SimpleNamespace(
            folder='demo', test_paths=('demo/test_fixture.py',)))
        def process_with(output):
            def spawn(*args, **kwargs):
                kwargs['stderr'].write(output)
                process = Mock()
                process.poll.return_value = 1
                process.returncode = 1
                context = Mock()
                context.__enter__ = Mock(return_value=process)
                context.__exit__ = Mock(return_value=False)
                return context
            return spawn
        with patch.object(verifier, '_prefix', return_value=['wsl.exe']), \
             patch('subprocess.check_output', return_value=b'/tmp/fixture'), \
             patch('subprocess.Popen', side_effect=process_with(b'AssertionError: fixture\n__PORTFOLIO_TEST_FAILURE__\n')):
            with self.assertRaises(CandidateTestFailure) as error:
                verifier.run(workspace, threading.Event())
            self.assertIn('AssertionError: fixture', error.exception.output)
        with patch.object(verifier, '_prefix', return_value=['wsl.exe']), \
             patch('subprocess.check_output', return_value=b'/tmp/fixture'), \
             patch('subprocess.Popen', side_effect=process_with(b'bwrap unavailable')):
            with self.assertRaises(DevelopmentError) as error:
                verifier.run(workspace, threading.Event())
            self.assertNotIsInstance(error.exception, CandidateTestFailure)

    def test_python_loader_supports_relative_imports_in_test_packages(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / 'fixture_tests'
            package.mkdir()
            (package / '__init__.py').write_text('', encoding='utf-8')
            (package / 'helper.py').write_text('value = 42\n', encoding='utf-8')
            test_file = package / 'test_relative.py'
            test_file.write_text(
                'from unittest import TestCase\nfrom .helper import value\n'
                'class RelativeTests(TestCase):\n    def test_value(self):\n        self.assertEqual(value, 42)\n',
                encoding='utf-8')
            script = _PYTHON_TEST_LOADER + '''
sys.path.insert(0, sys.argv[1])
result = unittest.TextTestRunner().run(load_test_file(sys.argv[2], 0, sys.argv[1]))
if not result.wasSuccessful() or result.testsRun != 1:
    raise SystemExit(1)
'''
            subprocess.run([sys.executable, '-I', '-B', '-c', script, str(root), str(test_file)],
                           check=True, capture_output=True, timeout=10)
            subprocess.run([sys.executable, '-I', '-B', '-c', script, str(package), str(test_file)],
                           check=True, capture_output=True, timeout=10)

    def test_python_check_driver_requires_real_unittest_doctest_and_pytest_checks(self):
        from importlib.util import find_spec
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ordinary = root / 'test_fixture.py'
            document = root / 'examples.doctest.txt'
            ordinary.write_text('from unittest import TestCase\nclass Check(TestCase):\n    def test_value(self): self.assertEqual(40+2, 42)\n', encoding='utf-8')
            document.write_text('>>> 40 + 2\n42\n', encoding='utf-8')
            driver = _PYTHON_TEST_LOADER + _PYTHON_CHECK_DRIVER + '''
import json
sys.path.insert(0, sys.argv[1])
print(json.dumps({'tests_run':run_python_checks(sys.argv[2:], sys.argv[1])}))
'''
            def run(*files):
                return subprocess.run([sys.executable, '-I', '-B', '-c', driver, str(root), *map(str, files)],
                                      capture_output=True, timeout=20)
            result = run(ordinary, document)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertEqual(json.loads(result.stdout.splitlines()[-1])['tests_run'], 2)
            document.write_text('>>> 40 + 2\n43\n', encoding='utf-8')
            self.assertNotEqual(run(document).returncode, 0)
            document.write_text('No examples.\n', encoding='utf-8')
            self.assertNotEqual(run(document).returncode, 0)
            ordinary.write_text('import unittest\n', encoding='utf-8')
            self.assertNotEqual(run(ordinary).returncode, 0)
            ordinary.write_text('def test_value(): assert 42 == 42\n', encoding='utf-8')
            result = run(ordinary)
            if find_spec('pytest'):
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
                self.assertEqual(json.loads(result.stdout.splitlines()[-1])['tests_run'], 1)
                ordinary.write_text('import pytest\n@pytest.mark.skip\ndef test_value(): pass\n', encoding='utf-8')
                self.assertNotEqual(run(ordinary).returncode, 0)
            else:
                self.assertIn(b'does not include pytest', result.stderr)

    def test_declared_shell_tap_tests_are_protected_and_require_complete_results(self):
        namespace = {}
        exec(_PYTHON_TEST_LOADER + _PYTHON_CHECK_DRIVER, namespace)
        count = namespace['count_tap']
        self.assertEqual(count('TAP version 13\n1..2\nok 1 - build\nok 2 - smoke\n'), 2)
        self.assertEqual(count('ok 1 - check\nok 2 # SKIP unavailable\n1..2\n'), 1)
        for invalid in ('', '1..0', '1..1\nok 1 # SKIP', '1..1\nok 1 # TODO',
                        '1..2\nok 1', '1..2\nok 1\nok 1',
                        '1..1\nnot ok 1', '1..1\nok 1\nBail out!'):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                count(invalid)
        self.assertEqual(_test_kind('demo/compile.test.sh'), 'tap')
        path = self.repo / 'demo' / 'compile.test.sh'
        path.write_text("set -eu\nprintf 'TAP version 13\\n1..1\\n'\ntest \"$((20+22))\" = 42\nprintf 'ok 1 - arithmetic\\n'\n", encoding='utf-8')
        self.git('add', 'demo/compile.test.sh')
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertIn('demo/compile.test.sh', scope.test_paths)
        self.assertNotIn('demo/compile.test.sh', scope.edit_paths)
        if sys.platform.startswith('linux') and Path('/usr/bin/bash').is_file():
            self.assertEqual(namespace['run_tap'](str(path), str(path.parent)), 1)
            path.write_text("printf '1..1\\nnot ok 1\\n'\n", encoding='utf-8')
            with self.assertRaises(AssertionError):
                namespace['run_tap'](str(path), str(path.parent))

    def test_verifier_result_follows_long_test_output(self):
        with tempfile.TemporaryFile() as output:
            output.write(b'fixture output\n' * 1000)
            output.write(b'{"tests_run": 4}\n')
            self.assertEqual(_test_result(output), 4)

    def test_verifier_preserves_cancellation_instead_of_reporting_test_error(self):
        verifier = BubblewrapVerifier('Ubuntu')
        workspace = SimpleNamespace(root=Path('fixture'), scope=SimpleNamespace(
            folder='demo', test_paths=('demo/test_wait.py',)))
        cancelled = threading.Event()
        cancelled.set()
        process = Mock()
        process.poll.return_value = None
        context = Mock()
        context.__enter__ = Mock(return_value=process)
        context.__exit__ = Mock(return_value=False)
        with patch.object(verifier, '_prefix', return_value=['wsl.exe']), \
             patch('subprocess.check_output', return_value=b'/tmp/fixture'), \
             patch('subprocess.Popen', return_value=context):
            with self.assertRaises(InterruptedError):
                verifier.run(workspace, cancelled)
        process.kill.assert_called_once()

    def test_verifier_explains_wsl_service_timeout(self):
        verifier = BubblewrapVerifier('Ubuntu')
        workspace = SimpleNamespace(root=Path('fixture'), scope=SimpleNamespace(
            folder='demo', test_paths=('demo/test_wait.py',)))
        error = subprocess.CalledProcessError(1, 'wsl', output='Wsl/Service/WSAETIMEDOUT'.encode('utf-16le'))
        with patch.object(verifier, '_prefix', return_value=['wsl.exe']), \
             patch('subprocess.check_output', side_effect=error):
            with self.assertRaisesRegex(DevelopmentError, 'WSL service did not respond'):
                verifier.run(workspace, threading.Event())

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.repo, self.private = base / 'repo', base / 'private'
        self.private.mkdir()
        self.repo.mkdir()
        self.git('init', '-q')
        (self.repo / 'demo').mkdir()
        (self.repo / 'demo/app.py').write_text('def answer():\n    return 1\n', encoding='utf-8')
        (self.repo / 'demo/helper.py').write_text('def base():\n    return 1\n', encoding='utf-8')
        (self.repo / 'demo/test_app.py').write_text(
            'from unittest import TestCase\nfrom app import answer\n'
            'class TestAnswer(TestCase):\n    def test_answer(self):\n        self.assertEqual(answer(), 42)\n',
            encoding='utf-8')
        self.git('add', 'demo')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')
        (self.repo / 'demo/local.txt').write_text('private fixture', encoding='utf-8')
        self.scope = DevelopmentScope('demo', (), ('demo/app.py', 'demo/helper.py', 'demo/extra/value.py'),
                                      ('demo/test_app.py',))
        self.cancelled = threading.Event()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], stderr=subprocess.STDOUT)

    def workspace(self, scope=None):
        return DevelopmentWorkspace(self.repo, self.private, scope or self.scope, self.cancelled)

    def call(self, workspace, operation, path='', content='', sha256=''):
        return workspace.call(dict(operation=operation, path=path, content=content, sha256=sha256))

    def change(self, workspace, path, content):
        original = self.call(workspace, 'read', path)
        return self.call(workspace, 'write', path, content, original['sha256'])

    def implement(self, workspace):
        self.change(workspace, 'demo/app.py',
                    'from helper import base\nfrom extra.value import offset\ndef answer():\n    return base() + offset\n')
        self.change(workspace, 'demo/helper.py', 'def base():\n    return 40\n')
        self.change(workspace, 'demo/extra/value.py', 'offset = 2\n')

    def test_candidate_records_exact_changes_and_leaves_checkout_untouched(self):
        workspace = self.workspace()
        self.implement(workspace)
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        checkpoint = Path(evidence['path']).read_bytes()
        self.assertEqual(evidence['sha256'], hashlib.sha256(checkpoint).hexdigest())
        report = json.loads(checkpoint)
        self.assertEqual(report['tests_run'], 1)
        self.assertEqual(report['integration'], 'pending_review')
        self.assertEqual(set(report['changed']), set(self.scope.edit_paths))
        self.assertEqual(self.git('diff', 'HEAD'), b'')
        self.assertFalse((self.repo / 'demo/extra/value.py').exists())

    def test_empty_project_can_build_and_review_candidate_authored_tests(self):
        folder = 'business_portfolio/niches/example/project-1/work'
        work = self.repo / folder
        work.mkdir(parents=True)
        (work.parent / 'project.md').write_text('Project record\n', encoding='utf-8')
        (work / '.gitkeep').write_text('', encoding='utf-8')
        self.git('add', 'business_portfolio')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'new project')
        scope = DevelopmentScope.discover(self.repo, folder)
        self.assertTrue(scope.bootstrap)
        workspace = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        self.call(workspace, 'write', folder + '/app.py', 'value = 42\n', 'new')
        with self.assertRaisesRegex(DevelopmentError, 'requires new source'):
            workspace.verify(Mock(run=Mock(return_value=1)))
        self.call(workspace, 'write', folder + '/test_app.py',
                  'from unittest import TestCase\nclass Tests(TestCase):\n    def test_value(self): self.assertEqual(42, 42)\n', 'new')
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        review = candidate_review(self.repo, self.private, evidence['path'], evidence['sha256'])
        self.assertEqual(review['test_provenance'], 'candidate')
        apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        result = verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'],
                                Mock(run=Mock(return_value=1)), self.cancelled)
        self.assertEqual(result['tests_run'], 1)

    @unittest.skipUnless(os.environ.get('PORTFOLIO_TEST_SANDBOX'), 'requires the provisioned Linux sandbox')
    def test_first_build_runs_real_sandbox_before_and_after_application(self):
        folder = 'business_portfolio/niches/example/project-1/work'
        work = self.repo / folder
        work.mkdir(parents=True)
        (work.parent / 'project.md').write_text('Project record\n', encoding='utf-8')
        (work / '.gitkeep').write_text('', encoding='utf-8')
        self.git('add', 'business_portfolio')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'new project')
        workspace = DevelopmentWorkspace(self.repo, self.private, DevelopmentScope.discover(self.repo, folder),
                                         self.cancelled, allow_new_files=True)
        self.call(workspace, 'write', folder + '/app.py', 'value = 41\n', 'new')
        self.call(workspace, 'write', folder + '/test_app.py',
                  'from unittest import TestCase\nfrom app import value\n'
                  'class Tests(TestCase):\n    def test_value(self): self.assertEqual(value, 42)\n', 'new')
        verifier = BubblewrapVerifier(os.environ['PORTFOLIO_TEST_SANDBOX'] if os.name == 'nt' else None,
                                      capture_failure=True)
        with self.assertRaisesRegex(DevelopmentError, 'failed'):
            workspace.verify(verifier)
        with self.assertRaises(CandidateTestFailure) as failed:
            verifier.run(workspace, threading.Event())
        self.assertIn('AssertionError', failed.exception.output)
        self.change(workspace, folder + '/app.py', 'value = 42\n')
        evidence = workspace.verify(verifier)
        self.assertEqual(candidate_review(self.repo, self.private, evidence['path'], evidence['sha256'])['test_provenance'], 'candidate')
        apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        self.assertEqual(verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'],
                                        verifier, self.cancelled)['tests_run'], 1)

    def test_applied_first_build_can_be_resumed_without_git_commit(self):
        folder = 'business_portfolio/niches/example/project-1/work'
        work = self.repo / folder
        work.mkdir(parents=True)
        (work.parent / 'project.md').write_text('Project record\n', encoding='utf-8')
        (work / '.gitkeep').write_text('', encoding='utf-8')
        self.git('add', 'business_portfolio')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'new project')
        workspace = DevelopmentWorkspace(self.repo, self.private, DevelopmentScope.discover(self.repo, folder),
                                         self.cancelled, allow_new_files=True)
        self.call(workspace, 'write', folder + '/app.py', 'value = 42\n', 'new')
        self.call(workspace, 'write', folder + '/test_app.py', 'import unittest\n', 'new')
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        scope = DevelopmentScope.discover(self.repo, folder)
        self.assertFalse(scope.bootstrap)
        resumed = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        self.assertEqual(self.call(resumed, 'read', folder + '/app.py')['content'].replace('\r\n', '\n'), 'value = 42\n')
        with self.assertRaises(DevelopmentError):
            self.change(resumed, folder + '/test_app.py', 'changed\n')
        self.change(resumed, folder + '/app.py', 'value = 43\n')
        followup = resumed.verify(Mock(run=Mock(return_value=1)))
        self.assertEqual(candidate_review(self.repo, self.private, followup['path'], followup['sha256'])['test_provenance'], 'existing')
        apply_reviewed_candidate(self.repo, self.private, followup['path'], followup['sha256'])
        self.assertEqual((work / 'app.py').read_text(encoding='utf-8'), 'value = 43\n')
        self.assertEqual(verify_applied(self.repo, self.private, followup['path'], followup['sha256'],
                                        Mock(run=Mock(return_value=1)), self.cancelled)['tests_run'], 1)

    def test_nested_project_work_can_include_uncommitted_files(self):
        folder = 'business_portfolio/niches/example/project-1/work/nested'
        work = self.repo / folder
        work.mkdir(parents=True)
        (work.parent.parent / 'project.md').write_text('Project record\n', encoding='utf-8')
        (work / 'app.py').write_text('value = 42\n', encoding='utf-8')
        (work / 'test_app.py').write_text('import unittest\n', encoding='utf-8')
        scope = DevelopmentScope.discover(self.repo, folder)
        self.assertFalse(scope.bootstrap)
        workspace = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        self.assertIn('value = 42', self.call(workspace, 'read', folder + '/app.py')['content'])
        with self.assertRaises(DevelopmentError):
            self.change(workspace, folder + '/test_app.py', 'changed\n')

    def test_interrupted_development_restores_matching_edits_not_trusted_tests(self):
        claim = {'project_id': 'FAKE-001', 'task_id': 'task-1', 'record_sha256': 'a' * 64}
        scope = DevelopmentScope.discover(self.repo, 'demo')
        first = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        first.restore_interrupted(claim)
        self.change(first, 'demo/app.py', 'def answer():\n    return 42\n')
        self.call(first, 'write', 'demo/new.py', 'value = 5\n', 'new')
        (first.root / 'demo/oversized.py').write_bytes(b'x' * 500_001)
        (first.root / 'demo/invalid.py').write_bytes(b'\x00bad')
        resumed = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        resumed.restore_interrupted(claim)
        self.assertIn('return 42', self.call(resumed, 'read', 'demo/app.py')['content'])
        self.assertIn('value = 5', self.call(resumed, 'read', 'demo/new.py')['content'])
        self.assertNotIn('demo/oversized.py', resumed.paths)
        self.assertTrue(any('could not be safely restored' in warning for warning in resumed.recovery_warnings))
        again = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        again.restore_interrupted(claim)
        self.assertIn('value = 5', self.call(again, 'read', 'demo/new.py')['content'])
        self.assertEqual(self.call(resumed, 'read', 'demo/test_app.py')['content'].replace('\r\n', '\n'),
                         (self.repo / 'demo/test_app.py').read_text(encoding='utf-8'))
        other = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        other.restore_interrupted({**claim, 'task_id': 'task-2'})
        self.assertIn('return 1', self.call(other, 'read', 'demo/app.py')['content'])
        (self.repo / 'demo/helper.py').write_text('def base():\n    return 7\n', encoding='utf-8')
        changed = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        changed.restore_interrupted(claim)
        self.assertIn('return 1', self.call(changed, 'read', 'demo/app.py')['content'])

    def test_interrupted_development_reports_total_limit(self):
        claim = {'project_id': 'FAKE-001', 'task_id': 'limit', 'record_sha256': 'a' * 64}
        scope = DevelopmentScope.discover(self.repo, 'demo')
        first = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        first.restore_interrupted(claim)
        self.call(first, 'write', 'demo/new.py', 'value = 12345\n', 'new')
        resumed = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        size = sum((resumed.root / name).stat().st_size for name in resumed.paths if (resumed.root / name).is_file())
        with patch('portfolio_manager.development._MAX_TOTAL', size + 1):
            resumed.restore_interrupted(claim)
        self.assertNotIn('demo/new.py', resumed.paths)
        self.assertTrue(any('total workspace limit' in warning for warning in resumed.recovery_warnings))

    def test_interrupted_first_build_restores_source_and_candidate_tests(self):
        folder = 'business_portfolio/niches/example/project-1/work'
        work = self.repo / folder
        work.mkdir(parents=True)
        (work.parent / 'project.md').write_text('Project record\n', encoding='utf-8')
        claim = {'project_id': 'FAKE-001', 'task_id': 'task-1', 'record_sha256': 'a' * 64}
        scope = DevelopmentScope.discover(self.repo, folder)
        first = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        first.restore_interrupted(claim)
        self.call(first, 'write', folder + '/app.py', 'value = 42\n', 'new')
        self.call(first, 'write', folder + '/test_app.py', 'import unittest\n', 'new')
        resumed = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        resumed.restore_interrupted(claim)
        self.assertIn(folder + '/test_app.py', resumed.scope.test_paths)
        self.assertIn('value = 42', self.call(resumed, 'read', folder + '/app.py')['content'])
        self.assertEqual(resumed.verify(Mock(run=Mock(return_value=1)))['kind'], 'passed_test')

    def test_owner_review_applies_only_unchanged_verified_candidate(self):
        workspace = self.workspace()
        self.implement(workspace)
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        review = candidate_review(self.repo, self.private, evidence['path'], evidence['sha256'])
        self.assertEqual({item['path'] for item in review['files']}, set(self.scope.edit_paths))
        self.assertIn('offset = 2', review['patch'])
        result = apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        self.assertEqual(set(result['files']), set(self.scope.edit_paths))
        self.assertEqual((self.repo / 'demo/extra/value.py').read_text(), 'offset = 2\n')
        with self.assertRaisesRegex(DevelopmentError, 'changed'):
            apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])

    def test_candidate_review_rejects_fabricated_test_provenance(self):
        workspace = self.workspace()
        self.implement(workspace)
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        path = Path(evidence['path'])
        report = json.loads(path.read_bytes())
        for tests in ([], ['demo/app.py'], ['demo/nonexistent_test.py']):
            report['test_paths'] = tests
            raw = json.dumps(report).encode()
            path.write_bytes(raw)
            with self.assertRaisesRegex(DevelopmentError, 'checkpoint is invalid'):
                candidate_review(self.repo, self.private, path, hashlib.sha256(raw).hexdigest())

    def test_applied_verification_runs_tests_and_detects_source_changes(self):
        workspace = self.workspace()
        self.implement(workspace)
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        verifier = Mock(run=Mock(return_value=2))
        with self.assertRaisesRegex(DevelopmentError, 'changed'):
            verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'], verifier, self.cancelled)
        verifier.run.assert_not_called()
        apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        result = verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'], verifier, self.cancelled)
        self.assertEqual(result['tests_run'], 2)
        self.assertEqual(set(result['files']), set(self.scope.edit_paths))
        def mutate(*args):
            (self.repo / 'demo/helper.py').write_text('changed during test\n', encoding='utf-8')
            return 1
        with self.assertRaisesRegex(DevelopmentError, 'changed'):
            verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'], Mock(run=mutate), self.cancelled)

    def test_candidate_integration_holds_coordinator_write_lock(self):
        _record(self.repo, 'DEMO-001')
        coordinator = Coordinator(self.repo)
        evidence = {'path': 'candidate', 'sha256': 'a' * 64}

        def apply(candidate):
            self.assertEqual(candidate, evidence)
            connection = sqlite3.connect(coordinator.db_path, timeout=0.1, isolation_level=None)
            try:
                with self.assertRaisesRegex(sqlite3.OperationalError, 'locked'):
                    connection.execute('BEGIN IMMEDIATE')
            finally:
                connection.close()
            return 'applied'

        with patch.object(coordinator, '_candidate_evidence', return_value=evidence):
            self.assertEqual(coordinator.guard_candidate('DEMO-001', 'work', apply), 'applied')

    def test_candidate_verification_is_recorded_without_completing_task(self):
        _record(self.repo, 'DEMO-001')
        coordinator = Coordinator(self.repo)
        evidence = {'kind': 'passed_test', 'path': 'candidate', 'sha256': 'a' * 64}
        result = {'candidate_sha256': 'a' * 64, 'tests_run': 2, 'files': ['demo/app.py']}
        with patch.object(coordinator, '_candidate_evidence', return_value=evidence):
            self.assertEqual(coordinator.record_candidate_check('DEMO-001', 'work', lambda _: result), result)
            with coordinator._database() as db:
                event = db.execute("SELECT * FROM history WHERE kind='candidate_verified'").fetchone()
                self.assertEqual(json.loads(event['detail'])['tests_run'], 2)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM tasks').fetchone()[0], 0)
            with self.assertRaisesRegex(CoordinatorError, 'Invalid'):
                coordinator.record_candidate_check('DEMO-001', 'work',
                                                   lambda _: {**result, 'candidate_sha256': 'b' * 64})
            coordinator.stop_all()
            with self.assertRaisesRegex(CoordinatorError, 'Resume'):
                coordinator.record_candidate_check('DEMO-001', 'work', lambda _: result)

    def test_review_refuses_changed_source_and_candidate(self):
        workspace = self.workspace()
        self.implement(workspace)
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        (self.repo / 'demo/helper.py').write_text('concurrent = True\n', encoding='utf-8')
        with self.assertRaisesRegex(DevelopmentError, 'source file changed'):
            apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        self.assertEqual((self.repo / 'demo/app.py').read_text(), 'def answer():\n    return 1\n')
        (self.repo / 'demo/helper.py').write_text('def base():\n    return 1\n', encoding='utf-8')
        (workspace.root / 'demo/app.py').write_text('changed after review\n', encoding='utf-8')
        with self.assertRaisesRegex(DevelopmentError, 'candidate file changed'):
            candidate_review(self.repo, self.private, evidence['path'], evidence['sha256'])

    def test_scope_blocks_tests_untracked_files_and_out_of_scope_paths(self):
        workspace = self.workspace()
        with self.assertRaisesRegex(DevelopmentError, 'not editable'):
            self.change(workspace, 'demo/test_app.py', 'pass')
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.call(workspace, 'read', 'demo/local.txt')
        with self.assertRaisesRegex(DevelopmentError, 'outside'):
            self.workspace(DevelopmentScope('demo', ('other/app.py',), self.scope.edit_paths, self.scope.test_paths))
        with self.assertRaisesRegex(DevelopmentError, 'tracked'):
            self.workspace(DevelopmentScope('demo', ('demo/local.txt',), self.scope.edit_paths, self.scope.test_paths))

    def test_discovered_scope_uses_tracked_files_and_keeps_tests_read_only(self):
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertEqual(set(scope.edit_paths), {'demo/app.py', 'demo/helper.py'})
        self.assertEqual(scope.test_paths, ('demo/test_app.py',))
        workspace = self.workspace(scope)
        with self.assertRaisesRegex(DevelopmentError, 'not editable'):
            self.change(workspace, 'demo/test_app.py', 'pass')
        with self.assertRaises(DevelopmentError):
            DevelopmentScope.discover(self.repo, '../other')

    def test_discovery_protects_python_suffix_tests(self):
        (self.repo / 'demo/helper_test.py').write_text('import unittest\n', encoding='utf-8')
        self.git('add', 'demo/helper_test.py')
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertIn('demo/helper_test.py', scope.test_paths)
        self.assertNotIn('demo/helper_test.py', scope.edit_paths)
        workspace = self.workspace(scope)
        with self.assertRaises((DevelopmentError, PermissionError, ValueError)):
            self.call(workspace, 'write', 'demo/helper_test.py', 'changed\n', 'new')

    def test_discovery_keeps_test_fixtures_read_only(self):
        tests = self.repo / 'demo/tests'
        tests.mkdir()
        (tests / 'fixtures.py').write_text('expected = 42\n', encoding='utf-8')
        self.git('add', 'demo/tests/fixtures.py')
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertIn('demo/tests/fixtures.py', scope.read_paths)
        self.assertNotIn('demo/tests/fixtures.py', scope.edit_paths)
        with self.assertRaises(DevelopmentError):
            DevelopmentScope('demo', (), ('demo/tests/fixtures.py',), ('demo/test_app.py',)).validate()

    def test_discovery_protects_node_tests(self):
        (self.repo / 'demo/widget.cjs').write_text('module.exports = 1;\n', encoding='utf-8')
        (self.repo / 'demo/widget.test.cjs').write_text("require('node:test')('works', () => {});\n", encoding='utf-8')
        self.git('add', 'demo/widget.cjs', 'demo/widget.test.cjs')
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertIn('demo/widget.cjs', scope.edit_paths)
        self.assertIn('demo/widget.test.cjs', scope.test_paths)
        workspace = self.workspace(scope)
        with self.assertRaisesRegex(DevelopmentError, 'not editable'):
            self.change(workspace, 'demo/widget.test.cjs', 'changed')
        workspace = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        with self.assertRaises(DevelopmentError):
            self.call(workspace, 'write', 'demo/new.test.js', 'changed', 'new')

    def test_discovery_supports_spec_tests_and_additional_source_formats(self):
        files = {
            'demo/view.jsx': 'export default function View() { return null; }\n',
            'demo/settings.yaml': 'enabled: true\n',
            'demo/view.unit.spec.js': "require('node:test')('works', () => {});\n",
            'demo/view.unit.spec.tsx': "export const test = 'pending';\n",
        }
        for name, content in files.items():
            (self.repo / name).write_text(content, encoding='utf-8')
        self.git('add', *files)
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertIn('demo/view.jsx', scope.edit_paths)
        self.assertIn('demo/settings.yaml', scope.edit_paths)
        self.assertIn('demo/view.unit.spec.js', scope.test_paths)
        self.assertIn('demo/view.unit.spec.tsx', scope.read_paths)
        workspace = self.workspace(scope)
        with self.assertRaisesRegex(DevelopmentError, 'not editable'):
            self.change(workspace, 'demo/view.unit.spec.js', 'changed')
        with self.assertRaisesRegex(DevelopmentError, 'not editable'):
            self.change(workspace, 'demo/view.unit.spec.tsx', 'changed')
        workspace = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        with self.assertRaises(DevelopmentError):
            self.call(workspace, 'write', 'demo/new.component.spec.js', 'changed', 'new')
        with self.assertRaises(DevelopmentError):
            self.call(workspace, 'write', 'demo/new.component.spec.tsx', 'changed', 'new')

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the runner test')
    def test_node_driver_requires_a_passing_registered_test(self):
        # The sandbox-specific guards are checked in the live opt-in test; this
        # exercises Node's real event protocol using disposable test files.
        driver = "const { run } = require('node:test');\nlet passed = 0;" + _NODE_TEST_DRIVER.split('let passed = 0;', 1)[1]
        fixture = self.repo / 'demo' / 'fixture.test.cjs'
        for contents, expected in (
            ("require('node:test')('works', () => {});\n", True),
            ("require('node:test').skip('skip', () => {});\n", False),
            ("require('node:test')('fails', () => { throw Error('failed'); });\n", False),
            ("module.exports = 1;\n", False),
            ("require('node:assert').strictEqual(1, 1);\n", False),
            ("require('node:test').describe('empty suite', () => {});\n", False),
            ("require('node:test').describe('suite', () => { require('node:test').it('works', () => {}); });\n", True),
        ):
            with self.subTest(contents=contents):
                fixture.write_text(contents, encoding='utf-8')
                result = subprocess.run([shutil.which('node'), '-e', driver, str(fixture)],
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode == 0, expected, result.stderr.decode(errors='replace'))
                if expected:
                    self.assertGreater(json.loads(result.stdout)['tests_run'], 0)

    def test_test_file_classification_accepts_both_separator_styles_without_expanding_scope(self):
        from portfolio_manager.development import _looks_like_test, _scoped_name
        for filename, expected in (
                ('test_fixture.py', 'python'), ('fixture_test.py', 'python'),
                ('fixture.test.ts', 'node'), ('fixture.spec.mts', 'node'),
                ('fixture.test.cts', 'node'), ('fixture.spec.js', 'node'),
                ('examples.doctest.md', 'doctest'), ('compile.test.sh', 'tap'),
                ('view.test.tsx', None), ('ordinary.ts', None)):
            for prefix in ('demo/', '/tmp/demo/', 'demo\\', 'C:\\work\\demo\\'):
                with self.subTest(filename=filename, prefix=prefix):
                    self.assertEqual(_test_kind(prefix + filename), expected)
            self.assertEqual(_test_kind(Path('demo') / filename), expected)
        self.assertTrue(_looks_like_test(r'demo\tests\helper.ts'))
        self.assertTrue(_looks_like_test(r'C:\work\demo\view.test.tsx'))
        self.assertFalse(_looks_like_test(r'demo\ordinary.ts'))
        for unsafe in (r'demo\fixture.test.ts', r'C:\work\demo\fixture.test.ts',
                       '/tmp/demo/fixture.test.ts', 'demo/../fixture.test.ts'):
            with self.subTest(unsafe=unsafe), self.assertRaises(DevelopmentError):
                _scoped_name(unsafe)
        self.assertEqual(_scoped_name('demo/fixture.test.ts').as_posix(), 'demo/fixture.test.ts')

    @unittest.skipUnless(shutil.which('node'), 'Node is required for TypeScript checks')
    def test_typescript_test_driver_runs_actual_typed_assertions(self):
        fixture = self.repo / 'demo' / 'example.test.ts'
        self.assertEqual(_test_kind(str(fixture)), 'node')
        self.assertEqual(_test_kind('examples.doctest.md'), 'doctest')
        self.assertIsNone(_test_kind('view.test.tsx'))
        driver = "const { run } = require('node:test');\nlet passed = 0;" + _NODE_TEST_DRIVER.split('let passed = 0;', 1)[1]
        for value, expected in ((42, True), (0, False)):
            fixture.write_text(
                "import {test} from 'node:test';\nimport assert from 'node:assert/strict';\n"
                f"function answer(): number {{ return {value}; }}\n"
                "test('typed result', () => assert.equal(answer(), 42));\n", encoding='utf-8')
            result = subprocess.run([shutil.which('node'), '--experimental-strip-types', '-e', driver, str(fixture)],
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode == 0, expected, result.stderr.decode(errors='replace'))
            if expected:
                self.assertEqual(json.loads(result.stdout)['tests_run'], 1)
        self.git('add', 'demo/example.test.ts')
        scope = DevelopmentScope.discover(self.repo, 'demo')
        self.assertIn('demo/example.test.ts', scope.test_paths)
        self.assertNotIn('demo/example.test.ts', scope.edit_paths)

    def test_selected_folder_can_create_new_source_without_overwriting_existing_files(self):
        scope = DevelopmentScope.discover(self.repo, 'demo')
        workspace = DevelopmentWorkspace(self.repo, self.private, scope, self.cancelled, allow_new_files=True)
        instructions = self.call(workspace, 'read', 'AGENTS.md')
        self.assertTrue(instructions['exists'])
        self.assertIn('Scoped development', instructions['content'])
        self.assertEqual(self.call(workspace, 'read', 'demo/new/feature.py'),
                         {'exists': False, 'content': '', 'sha256': 'new'})
        with self.assertRaises(ValueError):
            workspace.call({'operation': 'write', 'path': 'demo/new/rejected.py',
                            'content': 'pass', 'sha256': 'new', 'unexpected': ''})
        self.assertNotIn('demo/new/rejected.py', workspace.paths)
        self.call(workspace, 'write', 'demo/new/feature.py', 'answer = 42\n', 'new')
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        manifest = json.loads(Path(evidence['path']).read_text(encoding='utf-8'))
        self.assertIn('demo/new/feature.py', manifest['changed'])
        self.assertFalse((self.repo / 'demo/new/feature.py').exists())
        for path in ('demo/local.txt', 'demo/test_new.py', 'other/new.py'):
            with self.subTest(path=path), self.assertRaises(DevelopmentError):
                self.call(workspace, 'write', path, 'blocked', 'new')

    def test_first_build_cannot_target_another_projects_work_folder(self):
        _record(self.repo, 'FAKE-001')
        other = self.repo / 'business_portfolio/niches/example/other/work'
        other.mkdir(parents=True)
        (other.parent / 'project.md').write_text('Other project\n', encoding='utf-8')
        manager = Coordinator(self.repo, self.private / 'coordinator.sqlite3')
        manual = manager.register('demo', kind='manual')
        claim = manager.claim(manual['id'])
        with self.assertRaisesRegex(CoordinatorError, 'selected project'):
            manager.set_development_scope(manual['id'], claim['lease_token'],
                                          expected_sha256=claim['record_sha256'],
                                          folder=other.relative_to(self.repo).as_posix())

    def test_worker_dispatches_selected_projects_empty_work_folder(self):
        old = _record(self.repo, 'FAKE-001')
        project_dir = old.parent.parent / 'fake-001-fixture'
        project_dir.mkdir()
        old.rename(project_dir / 'project.md')
        work = project_dir / 'work'
        work.mkdir()
        (work / '.gitkeep').write_text('', encoding='utf-8')
        manager = Coordinator(self.repo, self.private / 'coordinator.sqlite3')
        worker = manager.register('demo', kind='background')
        claim = manager.claim(worker['id'])
        claim['task']['verification'] = {'kind': 'development', 'folder': work.relative_to(self.repo).as_posix()}
        executor = Mock()
        executor.run_development.return_value = ({'kind': 'result', 'summary': 'Fixture'}, None)
        Supervisor(manager, executor=executor)._run_turn(worker['id'], claim, threading.Event())
        executor.run_development.assert_called_once()
        self.assertTrue(executor.run_development.call_args.args[1].scope.bootstrap)

    def test_integrated_phase_two_binds_the_canonical_work_folder(self):
        old = _record(self.repo, 'FAKE-001')
        project = old.parent.parent / 'fake-001-fixture'
        project.mkdir()
        old.rename(project / 'project.md')
        work = project / 'work'
        work.mkdir()
        manager = Coordinator(self.repo, self.private / 'coordinator.sqlite3')
        worker = manager.register('demo', kind='background', project_id='FAKE-001',
                                  work_options={'phase': 'working_phase_2', 'canonical_build': True})
        claim = manager.claim(worker['id'])
        self.assertEqual(claim['task_id'], 'integrated-build')
        self.assertEqual(claim['task']['verification'], {
            'kind': 'development', 'folder': work.relative_to(self.repo).as_posix()})
        self.assertFalse(claim['task']['provisional'])

    def test_independent_build_review_requires_exact_reads_and_receipt(self):
        from portfolio_manager.integrated_build import review_candidate, validate_review_receipt
        workspace = DevelopmentWorkspace(self.repo, self.private, self.scope, self.cancelled,
                                         project_context=b'Approved fixture scope')
        self.implement(workspace)
        evidence = workspace.verify(Mock(run=Mock(return_value=1)))
        claim = {'project_id': 'FAKE-001',
                 'record_sha256': hashlib.sha256(b'Approved fixture scope').hexdigest()}
        result = {'kind': 'result', 'summary': json.dumps({'verdict': 'GO', 'report': 'Checked fixture'})}
        with self.assertRaisesRegex(DevelopmentError, 'every tested source'):
            review_candidate(workspace, evidence, claim, lambda *_: result, self.cancelled)
        def review(expected, manifest, call):
            with self.assertRaises(ValueError):
                call(dict(operation='write', path='demo/app.py', content='bad', sha256='new'))
            for name in expected:
                call(dict(operation='read', path=name, content='', sha256=''))
            return result
        sha = review_candidate(workspace, evidence, claim, review, self.cancelled)
        receipt = validate_review_receipt(Path(evidence['path']), evidence['sha256'], 'FAKE-001', sha)
        self.assertEqual(receipt['report'], 'Checked fixture')
        with self.assertRaises(ValueError):
            validate_review_receipt(Path(evidence['path']), evidence['sha256'], 'FAKE-002', sha)

    def test_worker_rejects_other_project_work_at_dispatch(self):
        _record(self.repo, 'FAKE-001')
        other = self.repo / 'business_portfolio/niches/example/other/work'
        other.mkdir(parents=True)
        (other.parent / 'project.md').write_text('Other project\n', encoding='utf-8')
        other = other / 'nested'
        other.mkdir()
        manager = Coordinator(self.repo, self.private / 'coordinator.sqlite3')
        worker = manager.register('demo', kind='background')
        claim = manager.claim(worker['id'])
        claim['task']['verification'] = {'kind': 'development', 'folder': other.relative_to(self.repo).as_posix()}
        executor = Mock()
        result = Supervisor(manager, executor=executor)._run_turn(worker['id'], claim, threading.Event())
        self.assertTrue(result, manager.worker(worker['id']).get('last_error'))
        executor.run_development.assert_not_called()
        self.assertIn('selected project', manager.snapshot('demo')['projects'][0]['checkpoint'])

    def test_timed_out_development_requeues_and_restores_staged_progress(self):
        _record(self.repo, 'FAKE-001')
        manager = Coordinator(self.repo, self.private / 'coordinator.sqlite3')
        manual = manager.register('demo', kind='manual')
        claim = manager.claim(manual['id'])
        manager.set_development_scope(manual['id'], claim['lease_token'],
                                      expected_sha256=claim['record_sha256'], folder='demo')
        manager.finish(manual['id'], claim['lease_token'], outcome='retry', summary='Ready')
        worker = manager.register('demo', kind='background')
        class Executor:
            def run_development(self, claim, workspace, verifier, cancelled, emit, save_session):
                original = workspace.call({'operation': 'read', 'path': 'demo/app.py', 'content': '', 'sha256': ''})
                workspace.call({'operation': 'write', 'path': 'demo/app.py',
                                'content': 'def answer():\n    return 42\n', 'sha256': original['sha256']})
                cancelled.wait(4)
                raise InterruptedError('Timed out')
        supervisor = Supervisor(manager, executor=Executor(), turn_timeout=.7)
        task = manager.claim(worker['id'])
        supervisor._run_turn(worker['id'], task, threading.Event())
        retried = manager.claim(worker['id'])
        self.assertIsNotNone(retried)
        supervisor._run_turn(worker['id'], retried, threading.Event())
        self.assertEqual(manager.snapshot('demo')['projects'][0]['milestones'][0]['status'], 'blocked')

    def test_coordinator_dispatches_candidate_for_review_without_completing(self):
        _record(self.repo, 'FAKE-001')
        manager = Coordinator(self.repo, self.private / 'coordinator.sqlite3')
        manual = manager.register('demo', kind='manual')
        claim = manager.claim(manual['id'])
        with self.assertRaises(CoordinatorError):
            manager.set_development_scope(manual['id'], claim['lease_token'],
                                          expected_sha256='0' * 64, folder='demo')
        updated = manager.set_development_scope(manual['id'], claim['lease_token'],
                                               expected_sha256=claim['record_sha256'], folder='demo')
        self.assertEqual(updated['task']['verification'], {'kind': 'development', 'folder': 'demo'})
        manager.finish(manual['id'], claim['lease_token'], outcome='retry', summary='Ready for development')
        worker = manager.register('demo', kind='background')
        task = manager.claim(worker['id'])

        class FixtureExecutor:
            def run_development(self, claim, workspace, verifier, cancelled, emit, save_session):
                self_context = workspace.call({'operation': 'read', 'path': 'PROJECT.md', 'content': '', 'sha256': ''})
                assert 'FAKE-001' in self_context['content']
                original = workspace.call({'operation': 'read', 'path': 'demo/app.py', 'content': '', 'sha256': ''})
                workspace.call({'operation': 'write', 'path': 'demo/app.py',
                                'content': 'def answer():\n    return 42\n', 'sha256': original['sha256']})
                return {'kind': 'result', 'summary': 'Fixture candidate'}, workspace.verify(Mock(run=Mock(return_value=1)))

        supervisor = Supervisor(manager, executor=FixtureExecutor())
        result = supervisor._run_turn(worker['id'], task, threading.Event())
        self.assertTrue(result, manager.worker(worker['id']).get('last_error'))
        view = manager.snapshot('demo')['projects'][0]
        self.assertEqual(view['status'], 'blocked')
        self.assertIn('awaiting review and integration', view['checkpoint'])
        self.assertEqual((self.repo / 'demo/app.py').read_text(encoding='utf-8'), 'def answer():\n    return 1\n')
        self.assertIsNone(manager.claim(worker['id']))

        evidence = manager.candidate_evidence('FAKE-001', task['task_id'])
        with self.assertRaisesRegex(CoordinatorError, 'Verify the applied changes'):
            manager.complete_candidate('FAKE-001', task['task_id'], note='Reviewed all criteria')
        apply_reviewed_candidate(self.repo, self.private, evidence['path'], evidence['sha256'])
        context = Path(evidence['path']).parent / 'workspace' / 'PROJECT.md'
        saved_context = context.read_bytes()
        context.write_text('modified context\n', encoding='utf-8')
        with self.assertRaisesRegex(DevelopmentError, 'project context changed'):
            verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'],
                           Mock(run=Mock(return_value=1)), threading.Event())
        context.write_bytes(saved_context)
        result = verify_applied(self.repo, self.private, evidence['path'], evidence['sha256'],
                                Mock(run=Mock(return_value=1)), threading.Event())
        manager.record_candidate_check('FAKE-001', task['task_id'], lambda _: result)
        with self.assertRaises(CoordinatorError):
            manager.complete_candidate('FAKE-001', task['task_id'], note='')
        manager.complete_candidate('FAKE-001', task['task_id'], note='Reviewed the requested behavior and criteria')
        milestone = manager.snapshot('demo')['projects'][0]['milestones'][0]
        self.assertEqual(milestone['status'], 'completed')
        self.assertTrue(milestone['verified'])
        with self.assertRaises(CoordinatorError):
            manager.reconcile_task('FAKE-001', task['task_id'], note='No invalid evidence')
        (self.repo / 'demo/app.py').write_text('changed after review\n', encoding='utf-8')
        invalid = manager.snapshot('demo')['projects'][0]['milestones'][0]
        self.assertFalse(invalid['verified'])
        self.assertEqual(invalid['status'], 'reconcile')
        manager.reconcile_task('FAKE-001', task['task_id'], note='Source changed; recheck the task')
        self.assertEqual(manager.snapshot('demo')['projects'][0]['milestones'][0]['status'], 'queued')

    def test_changed_inputs_and_nonexecuting_verifier_reject_candidate(self):
        workspace = self.workspace()
        self.implement(workspace)
        with self.assertRaisesRegex(DevelopmentError, 'successful executable checks'):
            workspace.verify(Mock(run=Mock(return_value=0)))
        (self.repo / 'demo/helper.py').write_text('# changed after snapshot\n', encoding='utf-8')
        with self.assertRaisesRegex(DevelopmentError, 'original workspace changed'):
            workspace.verify(Mock(run=Mock(return_value=1)))
        self.assertFalse((workspace.run_dir / 'verified-development.json').exists())

    def test_changed_candidate_and_stop_prevent_evidence(self):
        workspace = self.workspace()
        self.implement(workspace)

        def mutate(*_args):
            self.change(workspace, 'demo/helper.py', '# changed while testing\n')
            return 1

        with self.assertRaisesRegex(DevelopmentError, 'changed during verification'):
            workspace.verify(Mock(run=mutate))
        self.cancelled.set()
        with self.assertRaises(InterruptedError):
            workspace.verify(Mock())

    def test_official_adapter_keeps_new_files_out_of_read_grants_and_requires_tests(self):
        workspace = self.workspace()
        executor = OfficialExecutor()
        config = SimpleNamespace(execution_backend='native')
        claim = {'project_id': 'DEMO-001', 'task': {'title': 'Implement', 'criteria': 'Return the expected value'}}
        verifier = Mock(run=Mock(return_value=1))
        workspace.recovery_warnings = ['Some retained files exceeded the total workspace limit.']

        def codex_turn(_config, prompt, restricted, *_args):
            self.assertIn('total workspace limit', json.loads(prompt)['recovery_warnings'][0])
            self.assertIn('demo/extra/value.py', json.loads(prompt)['editable_paths'])
            self.assertNotIn('demo/extra/value.py', restricted.paths)
            self.implement(workspace)
            return {'kind': 'result'}

        with patch.object(executor, 'session', return_value=nullcontext(config)), patch.object(
                executor, '_turn', side_effect=codex_turn):
            _, evidence = executor.run_development(claim, workspace, verifier, self.cancelled, Mock(), Mock())
        self.assertEqual(evidence['kind'], 'passed_test')
        verifier.run.assert_called_once_with(workspace, self.cancelled)

    def test_unsupported_verifier_is_rejected_before_model_turn(self):
        workspace = self.workspace()
        executor = OfficialExecutor()
        claim = {'project_id': 'DEMO-001', 'task': {'title': 'Implement', 'criteria': 'Complete'}}
        config = SimpleNamespace(execution_backend='native')
        verifier = BubblewrapVerifier()
        with patch.object(executor, 'session', return_value=nullcontext(config)), patch.object(
                verifier, '_prefix', side_effect=DevelopmentError('No sandbox')), patch.object(
                executor, '_turn') as turn:
            with self.assertRaisesRegex(DevelopmentError, 'No sandbox'):
                executor.run_development(claim, workspace, verifier, self.cancelled, Mock(), Mock())
        turn.assert_not_called()

    @unittest.skipUnless(os.environ.get('PORTFOLIO_TEST_SANDBOX'), 'requires the provisioned Linux sandbox')
    def test_real_networkless_sandbox_rejects_failure_and_verifies_multiple_files(self):
        workspace = self.workspace()
        verifier = BubblewrapVerifier(os.environ['PORTFOLIO_TEST_SANDBOX'] if os.name == 'nt' else None)
        self.change(workspace, 'demo/app.py', 'def answer():\n    return 0\n')
        with self.assertRaisesRegex(DevelopmentError, 'failed'):
            workspace.verify(verifier)
        self.implement(workspace)
        result = workspace.verify(verifier)
        self.assertEqual(json.loads(Path(result['path']).read_bytes())['tests_run'], 1)
        self.assertEqual(self.git('diff', 'HEAD'), b'')

    @unittest.skipUnless(os.environ.get('PORTFOLIO_TEST_SANDBOX'), 'requires the provisioned Linux sandbox')
    def test_real_networkless_sandbox_cancels_running_verification(self):
        folder = self.private / 'cancel-fixture'
        (folder / 'demo').mkdir(parents=True)
        fixture = folder / 'demo' / 'test_wait.py'
        fixture.write_text('import time, unittest\nclass Slow(unittest.TestCase):\n'
                           '    def test_wait(self): time.sleep(20)\n', encoding='utf-8')
        scope = SimpleNamespace(folder='demo', test_paths=('demo/test_wait.py',))
        workspace = SimpleNamespace(root=folder, scope=scope)
        verifier = BubblewrapVerifier(os.environ['PORTFOLIO_TEST_SANDBOX'] if os.name == 'nt' else None, timeout=60)
        launched, cancelled, finished = threading.Event(), threading.Event(), threading.Event()
        errors = []
        original_popen = subprocess.Popen

        def observe_launch(command, *args, **kwargs):
            process = original_popen(command, *args, **kwargs)
            if '/usr/bin/bwrap' in command:
                launched.set()
            return process

        def verify():
            try:
                verifier.run(workspace, cancelled)
            except Exception as exc:
                errors.append(exc)
            finally:
                finished.set()

        with patch('subprocess.Popen', side_effect=observe_launch):
            thread = threading.Thread(target=verify)
            thread.start()
            try:
                for _ in range(200):
                    if launched.wait(.1) or finished.is_set():
                        break
                if not launched.is_set() and errors:
                    self.fail(f'The isolated verification could not start: {errors[0]}')
                self.assertTrue(launched.is_set(), 'The isolated verification did not start')
            finally:
                cancelled.set()
                thread.join(15)
        self.assertFalse(thread.is_alive(), 'Cancellation did not return promptly')
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], InterruptedError)

    @unittest.skipUnless(os.environ.get('PORTFOLIO_TEST_SANDBOX') and os.name == 'nt',
                         'requires the private Windows-to-WSL Node runtime')
    def test_real_private_node_verifier_rejects_failures_and_tampering(self):
        folder = self.private / 'node-fixture'
        (folder / 'demo').mkdir(parents=True)
        fixture = folder / 'demo' / 'example.test.cjs'
        scope = SimpleNamespace(folder='demo', test_paths=('demo/example.test.cjs',))
        workspace = SimpleNamespace(root=folder, scope=scope)
        verifier = BubblewrapVerifier(os.environ['PORTFOLIO_TEST_SANDBOX'], timeout=60)
        fixture.write_text("require('node:test')('works', () => {});\n", encoding='utf-8')
        self.assertEqual(verifier.run(workspace, self.cancelled), 1)
        fixture.write_text("require('node:test')('fails', () => { throw Error('failed'); });\n", encoding='utf-8')
        with self.assertRaisesRegex(DevelopmentError, 'failed'):
            verifier.run(workspace, self.cancelled)
        fixture.write_text("require('node:test').skip('skipped', () => {});\n", encoding='utf-8')
        with self.assertRaisesRegex(DevelopmentError, 'failed'):
            verifier.run(workspace, self.cancelled)
        altered = self.private / 'altered-node'
        altered.write_bytes(b'not the approved runtime')
        with patch('portfolio_manager.development._PRIVATE_NODE', altered):
            with self.assertRaisesRegex(DevelopmentError, 'integrity'):
                verifier.run(workspace, self.cancelled)
