"""Portfolio chat's source-only relay capability and reviewed local installation."""
from difflib import unified_diff
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile
from threading import Lock

from business_portfolio.tools.build_browser import linked_input
from portfolio_autopilot.codex_relay.config import safe_path
from .runner import SENSITIVE_TEXT

ROOTS = ('portfolio_manager/', 'apps/codex_desktop_assistant/', 'portfolio_autopilot/codex_relay/',
         'business_portfolio/tools/', 'business_portfolio/templates/', 'docs/PORTFOLIO_')
FILES = ('Start_Portfolio_Manager.cmd', 'Setup_Portfolio_Manager.cmd', 'AGENTS.md')
EXTENSIONS = {'.py', '.pyw', '.md', '.cmd', '.ps1', '.qss', '.css', '.html', '.js', '.toml', '.txt', '.ui', '.json'}
MAX_SIZE = 1_000_000
INSTALL = Lock()

PROGRAM_TOOL = {
    'type': 'function', 'name': 'relay_workspace',
    'description': (
        'Portfolio Manager program source. list filters paths by query. search finds literal text in path '
        'or all files. read returns numbered lines. start is a 1-based line or result offset. '
        'replace stages one unique exact substring (query, without line numbers) with content. '
        'write stages full content. Use sha256 from the latest read/edit, or new for a new Python module. '
        'Staging never installs code. Use empty strings and start=1 for unused fields.'),
    'inputSchema': {'type': 'object', 'properties': {
        'operation': {'type': 'string', 'enum': ['list', 'search', 'read', 'replace', 'write']},
        'path': {'type': 'string'}, 'query': {'type': 'string'}, 'content': {'type': 'string'},
        'start': {'type': 'integer'}, 'sha256': {'type': 'string'}},
        'required': ['operation', 'path', 'query', 'content', 'start', 'sha256'], 'additionalProperties': False}}


def tracked(repo):
    result = subprocess.run(['git', 'ls-files', '-z', '--', *FILES, *(p.rstrip('/') for p in ROOTS[:-1]), 'docs', '*_MEGAPROMPT.md'],
                            cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise ValueError('Open Portfolio Manager from its Git checkout for program editing.')
    return {p for p in result.stdout.decode('utf8').split('\0') if (p in FILES or p.startswith(ROOTS)
            or re.fullmatch(r'(?:PHASE_|BUSINESS_)[A-Z0-9_]+_MEGAPROMPT\.md', p))
            and Path(p).suffix.lower() in EXTENSIONS and not any(
                part.startswith('.') or part.lower() in ('private', 'node_modules', 'secrets')
                for part in p.split('/'))}


def available(repo, coordinator=None):
    names = tracked(repo)
    if coordinator:
        with coordinator._database() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='installed_modules'").fetchone():
                for row in db.execute('SELECT path FROM installed_modules'):
                    if re.fullmatch(NEW_MODULE, row[0]):
                        names.add(row[0])
    return names


NEW_MODULE = r'portfolio_manager/(?:tests/)?[a-zA-Z_]\w*\.py'


def checked_path(repo, name, names):
    if name not in names and not re.fullmatch(NEW_MODULE, name):
        raise ValueError('Select a listed program file or a new Portfolio Manager Python module.')
    if name.startswith('portfolio_autopilot/codex_relay/'):
        # The shared worker validator reserves this directory. Check both fixed ancestors here.
        base = repo / 'portfolio_autopilot' / 'codex_relay'
        if linked_input(base.parent) or linked_input(base):
            raise ValueError('Linked program folder.')
        path = safe_path(base, name.split('/', 2)[2])
    else:
        path = safe_path(repo, name)
    if name not in names and path.exists():
        raise ValueError('Existing untracked files are private.')
    return path


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else 'new'


def source(path):
    if not path.exists():
        return None
    if path.stat().st_size > MAX_SIZE:
        raise ValueError('Source exceeds 1 MB.')
    data = path.read_bytes()
    if SENSITIVE_TEXT.search(data.decode('utf8')) or b'\0' in data:
        raise ValueError('Protected or binary source.')
    return data


def check(name, data):
    if len(data) > MAX_SIZE or SENSITIVE_TEXT.search(data.decode('utf8')) or b'\0' in data:
        raise ValueError('Oversized or protected source.')
    if name.endswith('.json'):
        json.loads(data)
    if name.endswith(('.py', '.pyw')):
        try:
            compile(data, name, 'exec', dont_inherit=True)
        except (SyntaxError, ValueError) as error:
            raise ValueError(str(error)) from error


class ProgramSource:
    program_tool = PROGRAM_TOOL
    paths = ()

    def __init__(self, repo, stop, images=(), coordinator=None):
        self.coordinator = coordinator
        self.repo, self.stop, self.image_inputs = repo, stop, images
        self.names = None
        self.changes = {}
        self.tracker_ops = []
        self.research_rows = []
        self.research_note = None

    def tracker_grant(self):
        if self.names is None:
            self.names = available(self.repo, self.coordinator)
        return self.repo, self.names, self.names - {'AGENTS.md'}, self.tracker_call

    def tracker_call(self, request):
        if request['operation'] == 'read':
            try:
                data = self._read(request['path'])
            except (OSError, ValueError):
                return dict(exists=False)
            return dict(exists=data is not None, content=(data or b'').decode(), sha256=digest(data))
        return self.call(request)

    def _read(self, name):
        if name in self.changes:
            return self.changes[name]['content'].encode()
        return source(checked_path(self.repo, name, self.names))

    def call(self, args):
        if self.stop.is_set():
            raise ValueError('Turn stopped.')
        if self.names is None:
            self.names = available(self.repo, self.coordinator)
        op, name, query = args['operation'], args.get('path', ''), args.get('query', '')
        offset = max(0, int(args.get('start', 1)) - 1)
        names = sorted(self.names | self.changes.keys())
        if op == 'list':
            matches = [p for p in names if query.lower() in p.lower()]
            return dict(paths=matches[offset:offset+100], total=len(matches))
        if op == 'search':
            if not query:
                raise ValueError('Provide literal search text.')
            hits = []
            for filename in ([name] if name else names):
                if self.stop.is_set():
                    raise ValueError('Turn stopped.')
                try:
                    lines = (self._read(filename) or b'').decode('utf8').splitlines()
                except (OSError, ValueError):
                    continue
                for i, line in enumerate(lines, 1):
                    if query.lower() in line.lower():
                        if offset:
                            offset -= 1
                        else:
                            hits.append([filename, i, line[:220]])
                            if len(hits) == 40:
                                return dict(matches=hits, more=True)
            return dict(matches=hits, more=False)
        data = self._read(name)
        text = (data or b'').decode('utf-8-sig').replace('\r\n', '\n')
        if op == 'read':
            lines = text.splitlines()
            return dict(sha256=digest(data), total=len(lines), lines=[
                f'{i}: {line[:1500]}' for i, line in enumerate(lines[offset:offset+100], offset+1)])
        if name == 'AGENTS.md' or op not in ('write', 'replace') or args['sha256'] != digest(data):
            raise ValueError('Invalid operation or stale source. Read the file again.')
        content = args['content'].replace('\r\n', '\n')
        if op == 'replace':
            if not query or text.count(query) != 1:
                raise ValueError('Use an exact, unique source fragment.')
            content = text.replace(query, content)
        if not content.strip():
            raise ValueError('Empty files are not supported.')
        if data and b'\r\n' in data:
            content = content.replace('\n', '\r\n')
        if data and data.startswith(b'\xef\xbb\xbf') and not content.startswith('\ufeff'):
            content = '\ufeff' + content
        candidate = content.encode()
        check(name, candidate)
        if candidate == data:
            return dict(sha256=digest(data), changed=False)
        if name not in self.changes and len(self.changes) >= 20:
            raise ValueError('Review the first 20 changes before staging more.')
        base = self.changes.get(name, {}).get('base', digest(data))
        self.changes[name] = dict(base=base, content=content)
        return dict(sha256=digest(candidate), staged=name, needs_owner_review=True)


def review(repo, changes, coordinator=None):
    names = available(repo, coordinator)
    files, diff = {}, []
    for name, change in changes.items():
        path = checked_path(repo, name, names)
        before, after = source(path), change['content'].encode()
        if name == 'AGENTS.md' or digest(before) != change['base'] or path in files:
            raise ValueError(f'{name} changed or is protected. Request a fresh edit.')
        check(name, after)
        if before == after:
            continue
        files[path] = (before, after)
        diff.extend(unified_diff((before or b'').decode().split('\n'), after.decode().split('\n'),
                                 fromfile=name if before is not None else '/dev/null', tofile=name, lineterm=''))
    if not files:
        raise ValueError('No source changes to apply.')
    return files, '\n'.join(diff)


def replace_file(path, data):
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def install(host, turn, changes):
    with INSTALL:
        files, _ = review(host.repo, changes, host.coordinator)
        backup = host.coordinator.db_path.parent / 'program-backups' / turn['id']
        backup.mkdir(parents=True, exist_ok=False)
        done = []
        try:
            for path, (before, after) in files.items():
                name = path.relative_to(host.repo)
                if before is not None:
                    copy = backup / name
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(before)
                if source(path) != before:
                    raise ValueError('Source changed during installation.')
                replace_file(path, after)
                done.append(path)
            new_modules = [(name,) for name, item in changes.items() if item['base'] == 'new']
            if new_modules:
                with host.coordinator._database(write=True) as db:
                    db.execute('CREATE TABLE IF NOT EXISTS installed_modules (path TEXT PRIMARY KEY)')
                    db.executemany('INSERT OR IGNORE INTO installed_modules VALUES (?)', new_modules)
        except Exception:
            for path in reversed(done):
                before, after = files[path]
                if source(path) == after:
                    if before is None:
                        path.unlink()
                    else:
                        replace_file(path, before)
            raise
        return backup
