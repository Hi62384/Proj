import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from contextlib import contextmanager

from portfolio_manager.runtime_check import _choice, check


class RuntimeCheckTests(unittest.TestCase):
    def test_model_effort_is_bound_to_real_catalog(self):
        catalog = {'first': ['medium'], 'second': ['low', 'high']}
        self.assertEqual(_choice(catalog, effort='low'), ('second','low'))
        self.assertEqual(_choice(catalog, 'first'), ('first','medium'))
        for model, effort in (('unknown',''), ('first','high'), ('','xhigh')):
            with self.assertRaises(ValueError):
                _choice(catalog, model, effort)

    def test_catalog_only_never_invokes_inference(self):
        @contextmanager
        def session(*_):
            yield SimpleNamespace(execution_backend='native')
        with TemporaryDirectory() as directory, patch('portfolio_manager.runtime_check.OfficialExecutor') as executor, \
                patch('portfolio_manager.runtime_check.Codex') as codex:
            executor.return_value.session = session
            codex.return_value.list_models.return_value = {'fixture': ['low']}
            report = check(Path(directory))
            self.assertTrue(report['successful'], report)
            self.assertEqual(report['catalog'], 'passed')
            self.assertEqual(report['inference'], 'not requested')
            executor.return_value._turn.assert_not_called()

    def test_resume_verifies_actual_marker_and_thread_identity(self):
        @contextmanager
        def session(*_):
            yield SimpleNamespace(execution_backend='native', model='', reasoning_effort='', discover_models=False)
        marker = []
        calls = []
        def turn(config, prompt, workspace, stopped, emit, save, *, thread_id=None):
            self.assertEqual((config.model,config.reasoning_effort), ('fixture','low'))
            self.assertEqual(workspace.paths, ())
            calls.append(thread_id)
            if thread_id is None:
                marker.append(prompt.rsplit(' ',1)[-1])
            save('fixture-thread')
            return dict(kind='result', summary=marker[0])
        with TemporaryDirectory() as directory, patch('portfolio_manager.runtime_check.OfficialExecutor') as executor, \
                patch('portfolio_manager.runtime_check.Codex') as codex:
            executor.return_value.session = session
            executor.return_value._turn.side_effect = turn
            codex.return_value.list_models.return_value = {'fixture': ['low']}
            report = check(Path(directory), inference=True)
            self.assertTrue(report['successful'], report)
            self.assertEqual(report['resume'], 'passed')
            self.assertEqual(calls, [None,'fixture-thread'])
