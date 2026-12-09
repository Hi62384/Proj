"""Bounded project work through the embedded Codex conversation.

The host tool, not the app-server OS sandbox, touches the selected work folder.
No arbitrary commands, shell, external actions, or canonical record writes.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
from types import SimpleNamespace

from business_portfolio.tools.build_browser import parse_project
from portfolio_autopilot.codex_relay.config import safe_path
from portfolio_autopilot.codex_relay.workspace import TOOL
from .development import BubblewrapVerifier, _TEXT_TYPES, _test_kind
from .project_lifecycle import record_path, project_phase, _single_writer
from .project_management import _atomic_bytes
from .runner import _ensure_private_dir, _ordinary_directory, _text, SENSITIVE_TEXT
from .research import _stopped


class ProjectChatWork:
    def __init__(self, coordinator, selection, stop, staging, *, distribution=None):
        self.coordinator, self.selection, self.stop = coordinator, selection, stop
        self.staging, self.distribution = Path(staging), distribution
        self.record = record_path(coordinator.repo, selection)
        meta, _ = parse_project(self.record.read_text(encoding='utf-8'))
        self.ident = meta['id']
        self.tool = deepcopy(TOOL)
        self.tool['description'] = ('Work only inside the selected project work folder. List, read, create, edit, '
            'check Python/JSON syntax, or run isolated supported Python/Node tests. '
            'Read an existing file first and pass its SHA; use new for a new file.')
        self.tool['inputSchema']['properties']['operation']['enum'].append('test')
        self._current()

    def _current(self):
        if self.stop.is_set() or _stopped(self.coordinator):
            raise InterruptedError('Project conversation stopped.')
        current = record_path(self.coordinator.repo, self.selection)
        meta, _ = parse_project(current.read_text(encoding='utf-8'))
        if current != self.record or meta['id'] != self.ident or meta.get('privacy') != 'public' or project_phase(meta) == 'complete':
            raise ValueError('The active project scope changed.')
        if current.name == 'project.md':
            root = current.parent / 'work'
        else:
            if not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', self.ident):
                raise ValueError('Invalid legacy project identity.')
            root = _ensure_private_dir(current.parent / '.work-legacy' / self.ident, current.parent)
        if not _ordinary_directory(root):
            raise ValueError('The project work folder is unavailable or linked.')
        return root

    def _name(self, root, name):
        if not name or '\\' in name or any(part.startswith('.') for part in name.split('/')):
            raise ValueError('Use a relative work filename.')
        path = safe_path(root, name)
        if path.suffix.lower() not in _TEXT_TYPES or path.name.casefold() in {'agents.md', 'project.md', 'niche.json'}:
            raise ValueError('This work file type or name is protected.')
        return path

    @staticmethod
    def _read(path):
        if path.stat().st_size > 500_000:
            raise ValueError('Work file exceeds the supported size.')
        with path.open('rb') as stream:
            raw = stream.read(500_001)
        _text(raw)
        return raw

    def _files(self, root):
        result, size = [], 0
        for folder, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if not name.startswith('.') and name not in {'node_modules', '__pycache__'}
                       and _ordinary_directory(Path(folder) / name)]
            for file in files:
                name = (Path(folder) / file).relative_to(root).as_posix()
                try:
                    path = self._name(root, name)
                    length = path.stat().st_size
                    if length > 500_000:
                        continue
                    _text(self._read(path))
                except (OSError, ValueError):
                    continue
                size += length
                if size > 8_000_000 or len(result) >= 120:
                    raise ValueError('Project work exceeds the bounded chat scope.')
                result.append(name)
        return sorted(result)

    def _tests(self, root):
        files = self._files(root)
        tests = [name for name in files if _test_kind(name)]
        if not tests:
            raise ValueError('No supported unittest or Node built-in tests were found.')
        with tempfile.TemporaryDirectory(prefix='chat-test-', dir=self.staging) as temp:
            snapshot = Path(temp)
            folder = snapshot / 'source'
            folder.mkdir()
            for name in files:
                original = self._name(root, name)
                target = safe_path(folder, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self._read(original))
            scope = SimpleNamespace(folder='source', test_paths=tuple('source/' + name for name in tests))
            count = BubblewrapVerifier(self.distribution, capture_failure=True).run(
                SimpleNamespace(root=snapshot, scope=scope), self.stop)
            if count < 1:
                raise ValueError('No executable checks completed.')
            return {'tests_run': count, 'scope': 'isolated project snapshot',
                    'note': 'Tests passed in this local snapshot; not independent commercial or release verification.'}

    def call(self, args):
        if not isinstance(args, dict) or set(args) != {'operation', 'path', 'content', 'sha256'} or not all(isinstance(x, str) for x in args.values()):
            raise ValueError('Invalid project work operation.')
        root = self._current()
        op, name = args['operation'], args['path']
        if op == 'list':
            return {'paths': self._files(root), 'policy': 'Selected project work only; canonical project record is read-only.'}
        if op == 'test':
            return self._tests(root)
        if op == 'read' and name == 'AGENTS.md':
            raw = b'Work only inside the selected project. Use relay_workspace for bounded work files and isolated tests. Do not alter the canonical record or perform external actions.'
            return {'exists': True, 'content': raw.decode(), 'sha256': hashlib.sha256(raw).hexdigest()}
        if op == 'read' and name == 'PROJECT.md':
            raw = self._read(self.record)
            return {'exists': True, 'content': _text(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
        path = self._name(root, name)
        if op == 'read':
            if not path.exists():
                return {'exists': False, 'content': '', 'sha256': 'new'}
            raw = self._read(path)
            return {'exists': True, 'content': _text(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
        if op == 'check':
            raw = _text(self._read(path))
            if path.suffix == '.py':
                ast.parse(raw)
            elif path.suffix == '.json':
                json.loads(raw)
            else:
                raise ValueError('Syntax checking supports Python and JSON.')
            return {'result': 'PASS syntax check only; code not executed'}
        if op != 'write':
            raise ValueError('Unsupported project work operation.')
        raw = args['content'].encode('utf-8')
        _text(raw)
        with _single_writer(self.coordinator.portfolio):
            root = self._current()
            path = self._name(root, name)
            with self.coordinator._database(write=True) as db:
                if db.execute('SELECT 1 FROM leases WHERE project_id=?', (self.ident,)).fetchone():
                    raise ValueError('An existing worker owns this project; stop it before editing through chat.')
                previous = self._read(path) if path.exists() else None
                expected = hashlib.sha256(previous).hexdigest() if previous is not None else 'new'
                if expected != args['sha256']:
                    raise ValueError('The work file changed; read the current hash.')
                if previous is not None:
                    backup = _ensure_private_dir(self.staging / 'backups', self.staging)
                    destination = backup / (hashlib.sha256(name.encode()).hexdigest() + '-' + expected)
                    if not destination.exists():
                        with destination.open('xb') as stream:
                            stream.write(previous)
                path.parent.mkdir(parents=True, exist_ok=True)
                self._name(root, name)
                _atomic_bytes(path, raw)
                return {'written': name, 'sha256': hashlib.sha256(raw).hexdigest()}
