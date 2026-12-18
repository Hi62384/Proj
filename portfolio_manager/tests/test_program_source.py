from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
from portfolio_manager.coordinator import Coordinator
import unittest
from unittest.mock import patch

from portfolio_manager.program_source import ProgramSource, review, install


class ProgramSourceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.repo = self.root / 'repo'
        self.name = 'portfolio_manager/view.py'
        self.file = self.repo / self.name
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b"title = 'Old'\r\n")
        (self.repo / 'business_portfolio' / 'niches').mkdir(parents=True)
        self.host = SimpleNamespace(repo=self.repo, coordinator=Coordinator(self.repo, self.root/'private'/'db'))
        self.tool = ProgramSource(self.repo, Event())
        self.names = {self.name, 'AGENTS.md'}
        mock = patch('portfolio_manager.program_source.tracked', return_value=self.names)
        mock.start()
        self.addCleanup(mock.stop)

    def stage(self):
        read = self.tool.call(dict(operation='read', path=self.name))
        self.tool.call(dict(operation='replace', path=self.name, query='Old', content='New', sha256=read['sha256']))

    def test_review_and_install(self):
        self.assertEqual(self.tool.call(dict(operation='search', query='Old'))['matches'][0][0], self.name)
        self.stage()
        self.assertIn('Old', self.file.read_text())
        changes = self.tool.changes
        self.assertIn("+title = 'New'", review(self.repo, changes)[1])
        backup = install(self.host, {'id':'a'*32}, changes)
        self.assertEqual((backup / self.name).read_bytes(), b"title = 'Old'\r\n")
        self.assertEqual(self.file.read_bytes(), b"title = 'New'\r\n")
        with self.assertRaises(ValueError):
            review(self.repo, changes)

        self.tool = ProgramSource(self.repo, Event())
        path = 'portfolio_manager/new.py'
        self.tool.call(dict(operation='write', path=path, sha256='new', content='value = 1'))
        install(self.host, {'id':'d'*32}, self.tool.changes)
        new_turn = ProgramSource(self.repo, Event(), coordinator=self.host.coordinator)
        self.assertIn(path, new_turn.call(dict(operation='list'))['paths'])

    def test_scope_and_stale(self):
        for path in ('../x.py', 'portfolio_manager/../x.py', 'portfolio_manager/.env',
                     'business_portfolio/niches/project.md', 'private/db', 'C:/windows/win.ini'):
            with self.assertRaises(ValueError):
                self.tool.call(dict(operation='read', path=path))
        self.stage()
        self.file.write_text('other = 12')
        with self.assertRaises(ValueError):
            install(self.host, {'id':'b'*32}, self.tool.changes)
        self.assertEqual(self.file.read_text(), 'other = 12')
        self.tool.stop.set()
        with self.assertRaises(ValueError):
            self.tool.call(dict(operation='list'))

    def test_syntax_new_and_rollback(self):
        new = dict(operation='write', path='portfolio_manager/new.py', sha256='new')
        with self.assertRaises(ValueError):
            self.tool.call(dict(**new, content='syntax = ('))
        self.stage()
        self.tool.call(dict(**new, content='valid = 3'))
        from portfolio_manager.program_source import replace_file
        def fail(path, data):
            if path.name == 'new.py':
                raise OSError('busy')
            replace_file(path, data)
        with patch('portfolio_manager.program_source.replace_file', side_effect=fail), self.assertRaises(OSError):
            install(self.host, {'id':'c'*32}, self.tool.changes)
        self.assertIn('Old', self.file.read_text())
