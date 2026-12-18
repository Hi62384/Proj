"""Exercise the installed engine with tiny scoped fixtures. No inference or real records."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from portfolio_autopilot.codex_relay.workspace import Workspace
from portfolio_manager.tracker_bridge import bind, HOME, NAME


class DevToolsTests(unittest.TestCase):
    def test_missing_tools_preserve_fallback(self):
        workspace = SimpleNamespace(tracker_grant=lambda: self.fail('Not installed'))
        with TemporaryDirectory() as path, patch('portfolio_manager.tracker_bridge.HOME', Path(path)):
            with bind(workspace, Path(path), Event()) as original:
                self.assertIs(original, workspace)
                self.assertFalse(hasattr(original, 'extra_tools'))

    @unittest.skipUnless((HOME / 'portfolio.py').exists(), 'Task Tracker shared DevTools not installed')
    def test_real_worker_and_verifier(self):
        with TemporaryDirectory() as path:
            base = Path(path)
            root = base / 'work'
            root.mkdir()
            for name in ('input.py', 'out.py', 'other.py'):
                (root / name).write_text('value = 1\n')
            stop = Event()
            workspace = Workspace(root, ('input.py', 'out.py'), lambda: not stop.is_set(), lambda *_: None, base/'backup')
            scope = SimpleNamespace(extra_tools={'other': {}}, call_extra=lambda *_: 'original')
            scope.tracker_grant = lambda: (root, workspace.paths, ('out.py',), workspace.call)

            def call(op, **kw):
                return scope.call_extra(NAME, {'request': json.dumps(dict(op=op, **kw))})

            with bind(scope, base/'session', stop):
                self.assertEqual(scope.call_extra('other', {}), 'original')
                self.assertEqual(call('discover')['role'], 'worker')
                self.assertFalse(call('read', file='other.py')['ok'])
                self.assertFalse(call('run', name='shell')['ok'])
                refs = call('open')['files']
                self.assertFalse(call('patch', edits=[[refs['input.py']['ref'], '1', '2']])['ok'])
                self.assertTrue(call('patch', edits=[[refs['out.py']['ref'], '1', '2']])['ok'])
                self.assertFalse(call('patch', edits=[[refs['out.py']['ref'], '2', '3']])['ok'])
                self.assertEqual((root/'out.py').read_text(), 'value = 2\n')
            self.assertNotIn(NAME, scope.extra_tools)
            scope.tracker_grant = lambda: (root, workspace.paths, (), workspace.call)
            with bind(scope, base/'session', stop):
                scope.research_rows = [dict(category='Lesson', title='Scoped finding', id='1')]
                scope.tracker_ops = []
                self.assertEqual(call('discover')['role'], 'verifier')
                self.assertIn('research_search', call('discover')['research_ops'])
                self.assertEqual(call('research_search',query='scoped')['total'],1)
                self.assertTrue(call('research_save',kind='Demand',title='Birds',detail='Test')['staged'])
                self.assertNotIn('edit', call('discover')['ops'])
                self.assertTrue(call('multi_search', terms=['value'])['ok'])
                stop.set()
                self.assertFalse(call('read', file='out.py')['ok'])
                self.assertFalse(call('research_search')['ok'])
