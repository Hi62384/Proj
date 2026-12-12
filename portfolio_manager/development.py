"""Prepare and verify exact, owner-selected development files in a private copy."""
from __future__ import annotations

from dataclasses import dataclass, replace
import difflib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import time

from portfolio_autopilot.codex_relay.config import safe_path
from portfolio_autopilot.codex_relay.workspace import Workspace


_TEXT_TYPES = {
    '.py', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.css', '.html',
    '.md', '.json', '.toml', '.txt', '.csv', '.yaml', '.yml', '.ini', '.xml',
    '.sql', '.rst', '.sh', '.ps1', '.go', '.rs', '.java', '.cs', '.mts', '.cts', '.c', '.h', '.cpp', '.hpp',
}
EXECUTABLE_OUTPUT_SUFFIXES = frozenset({
    '.py', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.mts', '.cts',
    '.sh', '.go', '.rs', '.java', '.cs', '.c', '.cpp', '.gd', '.rb', '.php',
})
TEST_DESCRIPTION = 'Python unittest, pytest, doctest, Node JavaScript/TypeScript, or Bash TAP tests'
_RESTRICTED = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|https://payhip\.com/d/l/|'
                         r'\b(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]{20,}|\bAKIA[A-Z0-9]{16}\b|'
                         r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b', re.I)
_MAX_FILE = 500_000
_MAX_TOTAL = 8_000_000
_MAX_FILES = 120
_PRIVATE_NODE_SHA256 = '2f822d544601dfff107f57d945b649d15c5bf6302595735a6bd9cdc7ee9669bd'
_PRIVATE_NODE = Path(__file__).resolve().parent.parent / 'business_portfolio' / '.local' / 'portfolio-manager' / 'runtime' / 'node-v22.23.5-linux-x64'
_POLICY = """# Scoped development

Use relay_workspace to inspect and edit the exact files provided for this task.
Only the listed editable paths may change. Tests and other inputs are read-only.
The host runs the approved tests after the turn. Do not use a shell, request
broader access, contact external systems, or claim that the tests ran yourself.
"""


class DevelopmentError(RuntimeError):
    """A development candidate cannot safely proceed or be verified."""


class CandidateTestFailure(DevelopmentError):
    """A sandboxed test suite reported a failure, with untrusted bounded output."""

    def __init__(self, output):
        super().__init__('The draft-supplied tests failed in the isolated snapshot.')
        self.output = output


def _test_result(output):
    """Read the verifier's final result even when tests print earlier output."""
    output.seek(0, os.SEEK_END)
    end = output.tell()
    output.seek(max(0, end - 4096))
    result = json.loads(output.read().splitlines()[-1].decode('utf-8'))
    if (not isinstance(result, dict) or set(result) != {'tests_run'} or
            type(result['tests_run']) is not int or result['tests_run'] < 1):
        raise DevelopmentError('The sandboxed verifier returned unexpected test evidence.')
    return result['tests_run']


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _text(data):
    if len(data) > _MAX_FILE or b'\0' in data:
        raise DevelopmentError('A development input exceeds the text-file limit.')
    try:
        value = data.decode('utf-8')
    except UnicodeError as exc:
        raise DevelopmentError('Development inputs must use UTF-8.') from exc
    if _RESTRICTED.search(value):
        raise DevelopmentError('A development input appears to contain restricted material.')
    return value


def _ordinary(path):
    info = path.lstat()
    return not path.is_symlink() and not (getattr(info, 'st_file_attributes', 0) & 0x400)


def _scoped_name(name):
    if not isinstance(name, str) or '\\' in name:
        raise DevelopmentError('Use repository-relative paths with forward slashes.')
    value = PurePosixPath(name)
    if (str(value) != name or value.is_absolute() or len(value.parts) < 2 or
            value.parts[0].casefold() in {'outputs', 'releases', 'private', 'accounts'} or
            any(part.startswith('.') for part in value.parts) or
            value.name.casefold() == 'agents.md' or value.suffix.lower() not in _TEXT_TYPES):
        raise DevelopmentError('The file is outside the supported development scope.')
    return value


def _test_kind(name):
    # Classification accepts native paths as well as repository-relative
    # POSIX paths. This does not grant access: _scoped_name still rejects
    # noncanonical separators, absolute paths, and traversal.
    filename = PurePosixPath(os.fspath(name).replace('\\', '/')).name
    if re.fullmatch(r'(?:test_[A-Za-z0-9_]+|[A-Za-z0-9_]+_test)\.py', filename):
        return 'python'
    if re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.doctest\.(?:txt|md)', filename):
        return 'doctest'
    if re.fullmatch(r'(?:test_[A-Za-z0-9_-]+|[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(?:test|spec))\.sh', filename):
        return 'tap'
    if re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(?:test|spec)\.(?:js|mjs|cjs|ts|mts|cts)', filename):
        return 'node'
    return None


def _looks_like_test(name):
    """Keep common unsupported test formats read-only as well."""
    path = PurePosixPath(os.fspath(name).replace('\\', '/'))
    filename = path.name
    return bool(any(part.casefold() in {'tests', '__tests__'} for part in path.parts[:-1]) or
                _test_kind(name) or re.fullmatch(
        r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(?:test|spec)\.(?:ts|tsx|jsx)', filename
    ))


def project_work_owner(repo, folder):
    """Find the project owning a work folder or its descendant, if any."""
    root = Path(repo).resolve(strict=True)
    parts = PurePosixPath(folder).parts
    if len(parts) < 5 or parts[:2] != ('business_portfolio', 'niches'):
        return None
    for index in range(3, len(parts)):
        if parts[index] == 'work':
            project = root.joinpath(*parts[:index])
            if (project / 'project.md').is_file():
                return project
    return None


@dataclass(frozen=True)
class DevelopmentScope:
    """Host-approved inputs. File content or model output cannot grant this scope."""

    folder: str
    read_paths: tuple[str, ...]
    edit_paths: tuple[str, ...]
    test_paths: tuple[str, ...]
    bootstrap: bool = False

    @classmethod
    def discover(cls, repo, folder):
        """Propose a bounded scope from tracked source and existing supported tests."""
        repo = Path(repo).resolve(strict=True)
        folder_path = PurePosixPath(folder)
        if (not folder_path.parts or folder_path.is_absolute() or str(folder_path) != folder
                or any(part.startswith('.') for part in folder_path.parts)):
            raise DevelopmentError('Choose a specific repository folder for development.')
        parts = folder_path.parts
        work = repo.joinpath(*parts)
        owner = project_work_owner(repo, folder)
        project_work = owner is not None and work.is_dir() and _ordinary(work)
        project_work_root = project_work and work == owner / 'work'
        try:
            options = ['--cached', '--others', '--exclude-standard'] if project_work else []
            output = subprocess.check_output(
                ['git', '--literal-pathspecs', '-C', str(repo), 'ls-files', '-z', *options, '--', folder],
                timeout=10,
            )
            names = output.decode('utf-8').split('\0')
        except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
            raise DevelopmentError('Could not inspect tracked project files.') from exc
        editable, tests, readonly = [], [], []
        for name in filter(None, names):
            try:
                path = _scoped_name(name)
            except DevelopmentError:
                continue
            if not path.is_relative_to(folder_path):
                continue
            if _test_kind(name):
                tests.append(name)
            elif _looks_like_test(name):
                readonly.append(name)
            else:
                editable.append(name)
        # Only an empty canonical project work directory may bootstrap its own tests.
        bootstrap = (project_work_root and all(p.name == '.gitkeep' and p.is_file() and _ordinary(p)
                             for p in work.iterdir()))
        scope = cls(folder, tuple(sorted(readonly)), tuple(sorted(editable)), tuple(sorted(tests)), bootstrap)
        scope.validate()
        return scope

    def validate(self):
        folder = PurePosixPath(self.folder)
        if not folder.parts or folder.is_absolute() or str(folder) != self.folder or '..' in folder.parts:
            raise DevelopmentError('Choose a specific repository folder for development.')
        if not self.bootstrap and (not self.edit_paths or not self.test_paths):
            raise DevelopmentError('Development requires explicit editable files and trusted tests.')
        paths = {*self.read_paths, *self.edit_paths, *self.test_paths}
        if len(paths) > _MAX_FILES or len({p.casefold() for p in paths}) != len(paths):
            raise DevelopmentError('The development scope has too many or ambiguous paths.')
        if not self.bootstrap and set(self.edit_paths) & set(self.test_paths):
            raise DevelopmentError('Trusted tests must be read-only during the development task.')
        if not self.bootstrap and any(_looks_like_test(path) for path in self.edit_paths):
            raise DevelopmentError('Test files and fixtures must be read-only during development verification.')
        for path in paths:
            if not _scoped_name(path).is_relative_to(folder):
                raise DevelopmentError('A development file is outside the approved folder.')
        if any(not _test_kind(p) for p in self.test_paths):
            raise DevelopmentError('Use explicit ' + TEST_DESCRIPTION + '.')
        return paths


class DevelopmentWorkspace(Workspace):
    """An isolated snapshot of a Git worktree plus exact, bounded new file paths."""

    def __init__(self, repo, private, scope, cancelled, *, project_context=None, allow_new_files=False):
        self.repo = Path(repo).resolve(strict=True)
        private = Path(private).absolute()
        if not private.is_dir() or private.resolve(strict=True) != private or not _ordinary(private):
            raise DevelopmentError('The private development directory must be an ordinary absolute path.')
        if private.is_relative_to(self.repo) and not private.is_relative_to(self.repo / 'business_portfolio' / '.local'):
            raise DevelopmentError('Development runs must be outside Git or in the ignored portfolio state.')
        self.scope = scope
        self.cancelled = cancelled
        self.allow_new_files = allow_new_files
        paths = scope.validate()
        if scope.bootstrap:
            # Recheck discovery at use time; caller-supplied scope cannot create authority.
            fresh = DevelopmentScope.discover(self.repo, scope.folder)
            if fresh != scope:
                raise DevelopmentError('The empty project work folder changed before preparation.')
        def git(*args):
            return subprocess.check_output(['git', '--literal-pathspecs', '-C', str(self.repo), *args], timeout=10)
        if Path(os.fsdecode(git('rev-parse', '--show-toplevel').strip())).resolve() != self.repo:
            raise DevelopmentError('The development scope must be rooted in its Git checkout.')
        self.base = git('rev-parse', 'HEAD').decode('ascii').strip()
        tracked = set(git('ls-files', '-z', '--', scope.folder).decode('utf-8').rstrip('\0').split('\0'))
        if git('ls-files', '-u', '-z', '--', scope.folder):
            raise DevelopmentError('Resolve the existing conflicts in the development scope first.')
        source = {}
        for name in sorted(paths):
            if cancelled.is_set():
                raise InterruptedError('Development preparation was cancelled.')
            path = safe_path(self.repo, name)
            if not path.exists():
                if name in tracked or name not in scope.edit_paths:
                    raise DevelopmentError('A required source or trusted test is missing.')
                source[name] = None
                continue
            project_work = project_work_owner(self.repo, scope.folder) is not None
            if (name not in tracked and not project_work) or path.stat().st_size > _MAX_FILE:
                raise DevelopmentError('Only bounded tracked or project-owned input files can enter this workspace.')
            raw = path.read_bytes()
            _text(raw)
            source[name] = raw
        if sum(len(raw) for raw in source.values() if raw is not None) > _MAX_TOTAL:
            raise DevelopmentError('The development snapshot exceeds its total size limit.')
        self.run_dir = Path(tempfile.mkdtemp(prefix='development-', dir=private))
        root = self.run_dir / 'workspace'
        root.mkdir()
        self.policy = _POLICY
        if allow_new_files:
            self.policy += '\nNew source files may be created inside the selected folder with sha256=new.\n'
            if scope.bootstrap:
                self.policy += 'Create executable ' + TEST_DESCRIPTION + ' alongside the new source. These tests are candidate-authored, not independent.\n'
        (root / 'AGENTS.md').write_text(self.policy, encoding='utf-8')
        for name, raw in source.items():
            if raw is not None:
                target = safe_path(root, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
        self.original = {name: _digest(raw) if raw is not None else 'new' for name, raw in source.items()}
        if project_context is not None:
            if not isinstance(project_context, bytes):
                raise DevelopmentError('Project context must be a verified record.')
            _text(project_context)
            (root / 'PROJECT.md').write_bytes(project_context)
            self.original['PROJECT.md'] = _digest(project_context)
            paths = paths | {'PROJECT.md'}
        super().__init__(root, paths, lambda: not cancelled.is_set(), lambda *_: None, self.run_dir / 'backups')

    def restore_interrupted(self, claim):
        """Restore same-task staged edits as unverified work, never as test evidence."""
        identity = {'project_id': claim['project_id'], 'task_id': claim['task_id'],
                    'record_sha256': claim['record_sha256'], 'base': self.base, 'scope': self.scope.folder,
                    'original': dict(self.original)}
        parent = self.run_dir.parent
        self.recovery_warnings = []
        total = sum((self.root / name).stat().st_size for name in self.paths if (self.root / name).is_file())
        for previous in sorted(parent.glob('development-*'), key=lambda p: p.stat().st_mtime, reverse=True):
            if previous == self.run_dir or not _ordinary(previous):
                continue
            try:
                marker = previous / 'draft-context.json'
                if not marker.is_file() or not _ordinary(marker) or marker.stat().st_size > 32768:
                    continue
                if json.loads(marker.read_text(encoding='utf-8')) != identity:
                    continue
                previous_root = previous / 'workspace'
                if not previous_root.is_dir() or not _ordinary(previous_root):
                    continue
                restored = 0
                for folder, dirs, files in os.walk(previous_root):
                    if any(not _ordinary(Path(folder) / name) for name in dirs + files):
                        raise DevelopmentError('The retained workspace contains linked paths.')
                    for filename in files:
                        source = Path(folder) / filename
                        name = source.relative_to(previous_root).as_posix()
                        if name in {'AGENTS.md', 'PROJECT.md'} or name in self.scope.read_paths or name in self.scope.test_paths:
                            continue
                        try:
                            scoped = _scoped_name(name)
                            if (not scoped.is_relative_to(PurePosixPath(self.scope.folder)) or
                                    source.stat().st_size > _MAX_FILE):
                                self.recovery_warnings.append('Some retained files were outside the scope or exceeded the per-file limit.')
                                continue
                            raw = source.read_bytes()
                            value = _text(raw)
                            existing = self.call({'operation': 'read', 'path': name, 'content': '', 'sha256': ''})
                            if existing['content'] != value:
                                updated_total = total - len(existing['content'].encode('utf-8')) + len(raw)
                                if updated_total > _MAX_TOTAL:
                                    self.recovery_warnings.append('Some retained files exceeded the total workspace limit.')
                                    continue
                                self.call({'operation': 'write', 'path': name, 'content': value,
                                           'sha256': existing['sha256']})
                                total = updated_total
                                restored += 1
                        except (OSError, ValueError, DevelopmentError):
                            self.recovery_warnings.append('Some retained files could not be safely restored.')
                            continue
                if restored:
                    break
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        (self.run_dir / 'draft-context.json').write_text(json.dumps(identity), encoding='utf-8')
        self.resume_baseline = self.draft_fingerprint()

    def draft_fingerprint(self):
        """Hash current staged edits for local retry progress, not verification."""
        edits = {}
        for name in self.scope.edit_paths:
            path = safe_path(self.root, name)
            if path.is_file():
                raw = path.read_bytes()
                _text(raw)
                digest = _digest(raw)
                if digest != self.original[name]:
                    edits[name] = digest
        return _digest(json.dumps(edits, sort_keys=True).encode('utf-8'))

    def call(self, args):
        with self.lock:
            if (self.allow_new_files and isinstance(args, dict) and
                    set(args) == {'operation', 'path', 'content', 'sha256'} and
                    all(isinstance(value, str) for value in args.values()) and
                    args['operation'] == 'read' and args['path'] != 'AGENTS.md' and args['path'] not in self.paths):
                if not self.active():
                    raise ValueError('Task is paused or cancelled')
                name = args['path']
                path = _scoped_name(name)
                if (not path.is_relative_to(PurePosixPath(self.scope.folder)) or
                        ( _looks_like_test(name) and not (self.scope.bootstrap and _test_kind(name))) or
                        safe_path(self.repo, name).exists() or safe_path(self.root, name).exists()):
                    raise DevelopmentError('The new file is outside the available development scope.')
                return {'exists': False, 'content': '', 'sha256': 'new'}
            if isinstance(args, dict) and args.get('operation') == 'write':
                name = args.get('path')
                if name not in self.scope.edit_paths:
                    if not self.allow_new_files:
                        raise DevelopmentError('The exact file is not editable in this development workspace.')
                    path = _scoped_name(name)
                    if (not path.is_relative_to(PurePosixPath(self.scope.folder)) or
                            ( _looks_like_test(name) and not (self.scope.bootstrap and _test_kind(name))) or
                            safe_path(self.repo, name).exists() or len(self.paths) >= _MAX_FILES):
                        raise DevelopmentError('The new file is outside the available development scope.')
                    if args.get('sha256') != 'new':
                        raise DevelopmentError('A new file requires the new-file hash.')
                    previous_scope, previous_paths = self.scope, self.paths
                    self.scope = replace(self.scope, edit_paths=(*self.scope.edit_paths, name),
                                         test_paths=(*self.scope.test_paths, name) if self.scope.bootstrap and _test_kind(name) else self.scope.test_paths)
                    self.original[name] = 'new'
                    self.paths = self.paths | {name}
                    try:
                        if isinstance(args.get('content'), str):
                            _text(args['content'].encode())
                        return super().call(args)
                    except Exception:
                        self.scope, self.paths = previous_scope, previous_paths
                        self.original.pop(name, None)
                        raise
                if isinstance(args.get('content'), str):
                    _text(args['content'].encode())
            return super().call(args)

    def _manifest(self):
        if self.cancelled.is_set():
            raise InterruptedError('Development verification was cancelled.')
        manifest = {}
        total = 0
        for folder, dirs, files in os.walk(self.root):
            for name in dirs + files:
                path = Path(folder) / name
                if not _ordinary(path):
                    raise DevelopmentError('The candidate contains a linked path.')
                if name in files and path.relative_to(self.root).as_posix() not in self.paths | {'AGENTS.md'}:
                    raise DevelopmentError('The candidate contains an unapproved file.')
        if (self.root / 'AGENTS.md').read_text(encoding='utf-8') != self.policy:
            raise DevelopmentError('The workspace policy changed.')
        for name in sorted(self.paths):
            path = safe_path(self.root, name)
            if not path.exists() and self.original[name] != 'new':
                raise DevelopmentError('A candidate file was removed.')
            raw = path.read_bytes() if path.exists() and path.stat().st_size <= _MAX_FILE else None
            if raw is None and path.exists():
                raise DevelopmentError('A candidate file exceeds its size limit.')
            if raw is not None:
                _text(raw)
                total += len(raw)
            actual = _digest(raw) if raw is not None else 'new'
            if name not in self.scope.edit_paths and actual != self.original[name]:
                raise DevelopmentError('A read-only input or trusted test changed.')
            manifest[name] = actual
        if total > _MAX_TOTAL:
            raise DevelopmentError('The development candidate exceeds its total size limit.')
        return manifest

    def verify(self, verifier):
        """Execute the host-selected tests and retain a hash-bound review checkpoint."""
        with self.lock:
            candidate = self._manifest()
            changed = {name: value for name, value in candidate.items() if value != self.original[name]}
            if not changed:
                raise DevelopmentError('The candidate contains no scoped edits.')
            if self.scope.bootstrap and (not self.scope.test_paths or
                    not any(not _looks_like_test(name) for name in changed)):
                raise DevelopmentError('A first build requires new source and executable candidate-authored tests.')
            checks = verifier.run(self, self.cancelled)
            if type(checks) is not int or checks < 1:
                raise DevelopmentError('The sandbox did not report successful executable checks.')
            if candidate != self._manifest():
                raise DevelopmentError('The candidate changed during verification.')
            current_head = subprocess.check_output(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], timeout=10)
            if current_head.decode('ascii').strip() != self.base:
                raise DevelopmentError('The source revision changed during development.')
            for name, original in self.original.items():
                if name == 'PROJECT.md' and name not in self.scope.validate():
                    continue
                path = safe_path(self.repo, name)
                if path.exists() and path.stat().st_size > _MAX_FILE:
                    raise DevelopmentError('The source file grew during development.')
                if (_digest(path.read_bytes()) if path.exists() else 'new') != original:
                    raise DevelopmentError('The original workspace changed; review before integrating.')
            checkpoint = self.run_dir / 'verified-development.json'
            payload = {'base': self.base, 'scope': self.scope.folder, 'tests_run': checks,
                       'test_paths': list(self.scope.test_paths), 'test_provenance': 'candidate' if self.scope.bootstrap else 'existing', 'original': self.original,
                       'changed': changed, 'candidate': candidate, 'integration': 'pending_review'}
            with checkpoint.open('x', encoding='utf-8') as stream:
                json.dump(payload, stream, sort_keys=True, indent=2)
            return {'kind': 'passed_test', 'path': str(checkpoint), 'sha256': _digest(checkpoint.read_bytes())}


def candidate_review(repo, private_root, checkpoint_path, expected_sha256):
    """Read and revalidate a host-generated development candidate for owner review."""
    repo = Path(repo).resolve(strict=True)
    private_root = Path(private_root).resolve(strict=True)
    checkpoint = Path(checkpoint_path)
    if not checkpoint.is_absolute() or not checkpoint.is_relative_to(private_root):
        raise DevelopmentError('The candidate checkpoint is outside private state.')
    relative = checkpoint.relative_to(private_root).as_posix()
    checkpoint = safe_path(private_root, relative)
    if checkpoint.name != 'verified-development.json' or checkpoint.stat().st_size > _MAX_TOTAL:
        raise DevelopmentError('Invalid development checkpoint.')
    raw = checkpoint.read_bytes()
    if not re.fullmatch(r'[0-9a-f]{64}', str(expected_sha256)) or _digest(raw) != expected_sha256:
        raise DevelopmentError('The development checkpoint changed.')
    try:
        report = json.loads(raw)
        folder = PurePosixPath(report['scope'])
        original, candidate, changed = report['original'], report['candidate'], report['changed']
        tests = report.get('test_paths')
        provenance = report.get('test_provenance', 'trusted')
        if (report['integration'] != 'pending_review' or type(report['tests_run']) is not int or
                report['tests_run'] < 1 or not isinstance(original, dict) or
                not isinstance(candidate, dict) or not isinstance(changed, dict) or
                set(original) != set(candidate) or not changed or len(candidate) > _MAX_FILES + 1 or
                changed != {name: value for name, value in candidate.items() if value != original[name]} or
                not isinstance(tests, list) or not tests or
                any(not isinstance(name, str) or name not in original or not _test_kind(name)
                    or (provenance in {'trusted', 'existing'} and (candidate[name] != original[name] or original[name] == 'new'))
                    or (provenance == 'candidate' and (original[name] != 'new' or name not in changed)) for name in tests)
                or provenance not in {'trusted', 'existing', 'candidate'}):
            raise ValueError('Invalid manifest')
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise DevelopmentError('The development checkpoint is invalid.') from exc
    head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], timeout=10).decode('ascii').strip()
    if head != report['base']:
        raise DevelopmentError('The source revision changed after verification.')
    root = checkpoint.parent / 'workspace'
    if not root.is_dir() or not _ordinary(root):
        raise DevelopmentError('The candidate workspace is unavailable.')
    files = []
    patch = []
    for name, expected in sorted(candidate.items()):
        if name == 'PROJECT.md':
            context = safe_path(root, name)
            if (not context.is_file() or context.stat().st_size > _MAX_FILE or
                    _digest(context.read_bytes()) != expected or original[name] != expected):
                raise DevelopmentError('The candidate project context changed after verification.')
            continue
        path = _scoped_name(name)
        if not path.is_relative_to(folder):
            raise DevelopmentError('The candidate contains a path outside its source folder.')
        current = safe_path(repo, name)
        staged = safe_path(root, name)
        before = current.read_bytes() if current.exists() else None
        after = staged.read_bytes() if staged.exists() else None
        for data in (before, after):
            if data is not None:
                _text(data)
        if (_digest(before) if before is not None else 'new') != original[name]:
            raise DevelopmentError('A source file changed after verification.')
        if (_digest(after) if after is not None else 'new') != expected:
            raise DevelopmentError('A candidate file changed after verification.')
        if name not in changed:
            continue
        if after is None:
            raise DevelopmentError('Removing files is not supported by candidate review.')
        if (before is not None and before and not before.endswith(b'\n')) or (after and not after.endswith(b'\n')):
            raise DevelopmentError('Files without a final newline require manual integration.')
        diff = ''.join(difflib.unified_diff(
            before.decode('utf-8').splitlines(keepends=True) if before is not None else [],
            after.decode('utf-8').splitlines(keepends=True),
            fromfile='/dev/null' if before is None else 'a/' + name, tofile='b/' + name))
        files.append({'path': name, 'original_sha256': original[name], 'candidate_sha256': expected, 'diff': diff})
        patch.append(diff)
    if len(files) != len(changed):
        raise DevelopmentError('The candidate contains an invalid change.')
    return {'checkpoint': str(checkpoint), 'sha256': expected_sha256, 'base': head,
            'record_sha256': original.get('PROJECT.md'), 'files': files, 'patch': ''.join(patch),
            'test_paths': tests, 'tests_run': report['tests_run'], 'test_provenance': provenance}


def apply_reviewed_candidate(repo, private_root, checkpoint_path, expected_sha256):
    """Apply the exact reviewed candidate through Git's all-or-nothing patch operation."""
    review = candidate_review(repo, private_root, checkpoint_path, expected_sha256)
    command = ['git', '-C', str(repo), 'apply', '--whitespace=nowarn']
    patch = review['patch'].encode('utf-8')
    try:
        subprocess.run([*command, '--check', '-'], input=patch, check=True, capture_output=True, timeout=30)
        subprocess.run([*command, '-'], input=patch, check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise DevelopmentError('The reviewed changes could not be applied. Review the current files again.') from exc
    return {'sha256': expected_sha256, 'files': [item['path'] for item in review['files']]}


_PYTHON_TEST_LOADER = '''import importlib, importlib.util, os, sys, unittest
def load_test_file(path, index, root):
    parent = os.path.dirname(path)
    root = os.path.abspath(root)
    packages = []
    while parent != root and os.path.isfile(os.path.join(parent, '__init__.py')):
        name = os.path.basename(parent)
        if not name.isidentifier():
            break
        packages.insert(0, name)
        parent = os.path.dirname(parent)
    root_name = os.path.basename(root)
    if parent == root and root_name.isidentifier() and os.path.isfile(os.path.join(root, '__init__.py')):
        packages.insert(0, root_name)
        sys.path.insert(0, os.path.dirname(root))
    if packages:
        importlib.import_module('.'.join(packages))
    name = '.'.join([*packages, '_portfolio_test_' + str(index)])
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError('Could not load an approved test file')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return unittest.defaultTestLoader.loadTestsFromModule(module)
'''

# Use the normal unittest loader unless a file explicitly uses pytest's
# collection conventions. Do not fall back to a weaker test type on failure.
_PYTHON_CHECK_DRIVER = r'''
import ast, doctest, re, subprocess, tempfile

class MissingTestRuntime(RuntimeError):
    pass
def uses_pytest(path):
    with open(path, encoding='utf-8') as source:
        tree = ast.parse(source.read(), filename=path)
    for node in tree.body:
        if isinstance(node, ast.Import) and any(x.name.split('.')[0] == 'pytest' for x in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[0] == 'pytest':
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test_'):
            return True
        if isinstance(node, ast.ClassDef) and node.name.startswith('Test') and not node.bases:
            return True
    return False

def run_pytest(paths, root):
    try:
        import pytest
    except ImportError:
        raise MissingTestRuntime('The isolated Python runtime does not include pytest. Provision pytest in that runtime, or use unittest.') from None
    class Count:
        passed = 0
        def pytest_runtest_logreport(self, report):
            if report.when == 'call' and report.passed and not getattr(report, 'wasxfail', False):
                self.passed += 1
    counter = Count()
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    # Do not use user configuration, caches, or auto-loaded system plugins.
    status = pytest.main(['-q', '-p', 'no:cacheprovider', '-c', os.devnull,
                          '--rootdir', root, '--confcutdir', root, '--import-mode=importlib',
                          *paths], plugins=[counter])
    if status != 0 or counter.passed < 1:
        raise AssertionError('pytest failed or ran no passing tests.')
    return counter.passed

def count_tap(text):
    """Strict, flat TAP 13: an explicit plan, numbered checks and real passes."""
    plan = None
    checks = []
    passed = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or line == 'TAP version 13':
            continue
        count = re.fullmatch(r'1\.\.([1-9][0-9]{0,3})', line)
        if count:
            if plan is not None:
                raise AssertionError('Duplicate TAP plan.')
            plan = int(count.group(1))
            continue
        check = re.fullmatch(r'(ok|not ok) ([1-9][0-9]{0,3})(?:\s+.*)?', line)
        if not check or check.group(1) != 'ok':
            raise AssertionError('Failed or invalid TAP check: ' + line[:300])
        number = int(check.group(2))
        if number != len(checks) + 1:
            raise AssertionError('TAP checks must be sequential and unique.')
        checks.append(number)
        if not re.search(r'#\s*(?:SKIP|TODO)\b', line, re.I):
            passed += 1
    if plan is None or plan != len(checks) or passed < 1:
        raise AssertionError('TAP script did not report a complete plan with passing checks.')
    return passed

def run_tap(path, root):
    # The trusted host chooses this exact executable and arguments. This is a
    # declared test file, not a model-controlled host command or shell string.
    shell = '/usr/bin/bash'
    if not os.path.isfile(shell):
        raise MissingTestRuntime('The isolated runtime does not include /usr/bin/bash.')
    with tempfile.TemporaryFile() as output:
        result = subprocess.run([shell, '--noprofile', '--norc', path], cwd=root,
                                stdin=subprocess.DEVNULL, stdout=output, timeout=25)
        output.seek(0)
        raw = output.read(1000001)
    if result.returncode != 0 or len(raw) > 1000000:
        raise AssertionError('Declared TAP script failed or exceeded the output limit.')
    return count_tap(raw.decode('utf-8'))

def run_python_checks(paths, root):
    suite = unittest.TestSuite()
    pytests, documents, scripts = [], [], []
    for i, path in enumerate(paths):
        if path.endswith(('.doctest.txt', '.doctest.md')):
            documents.append(path)
        elif path.endswith('.sh'):
            scripts.append(path)
        elif uses_pytest(path):
            pytests.append(path)
        else:
            checks = load_test_file(path, i, root)
            if checks.countTestCases() < 1:
                raise AssertionError('An approved unittest file contains no executable tests: ' + path)
            suite.addTests(checks)
    total = 0
    if suite.countTestCases():
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.testsRun <= len(result.skipped) + len(result.expectedFailures):
            raise AssertionError('unittest failed or ran no passing tests.')
        total += result.testsRun - len(result.skipped) - len(result.expectedFailures)
    if pytests:
        total += run_pytest(pytests, root)
    for path in documents:
        result = doctest.testfile(path, module_relative=False, encoding='utf-8', report=True)
        if result.failed or result.attempted < 1:
            raise AssertionError('doctest failed or ran no examples.')
        total += result.attempted
    for path in scripts:
        total += run_tap(path, root)
    if total < 1:
        raise AssertionError('No executable check passed.')
    return total
'''

_TEST_DRIVER = _PYTHON_TEST_LOADER + _PYTHON_CHECK_DRIVER + '''
import json
sys.path.insert(0, '/work')
sys.path.insert(0, sys.argv[1])
if any(os.path.exists(path) for path in ('/mnt/c', '/home', '/sys', '/run/WSL')):
    raise SystemExit('Unexpected host paths in verifier')
if not os.statvfs('/work').f_flag & os.ST_RDONLY:
    raise SystemExit('The candidate mount is writable')
with open('/proc/net/route') as routes:
    if len(routes.readlines()) != 1:
        raise SystemExit('Unexpected network routes in verifier')
try:
    count = run_python_checks(sys.argv[2:], sys.argv[1])
except MissingTestRuntime as error:
    print('__PORTFOLIO_RUNTIME_UNAVAILABLE__ ' + str(error), file=sys.stderr, flush=True)
    raise SystemExit(2)
except Exception:
    import traceback
    traceback.print_exc()
    print('__PORTFOLIO_TEST_FAILURE__', file=sys.stderr, flush=True)
    raise SystemExit(1)
print(json.dumps({'tests_run': count}))
'''

_NODE_TEST_DRIVER = r'''const fs = require('node:fs');
const { run } = require('node:test');
for (const path of ['/mnt/c', '/home', '/sys', '/run/WSL']) {
  if (fs.existsSync(path)) throw new Error('Unexpected host paths in verifier');
}
const workMount = fs.readFileSync('/proc/mounts', 'utf8').split('\n')
  .map(line => line.split(' ')).find(parts => parts[1] === '/work');
if (!workMount || !workMount[3].split(',').includes('ro')) {
  throw new Error('The candidate mount is writable');
}
if (fs.readFileSync('/proc/net/route', 'utf8').trim().split('\n').length !== 1) {
  throw new Error('Unexpected network routes in verifier');
}
let passed = 0;
let failed = false;
if (Number(process.versions.node.split('.')[0]) < 22) {
  throw new Error('Node 22 or later is required for isolated test verification');
}
const stream = run({ files: process.argv.slice(1), concurrency: 1, isolation: 'none' });
stream.on('test:pass', event => {
  // Node also emits a passing file wrapper when a file registers no tests.
  // Recent Node versions attach a synthetic source position to that wrapper,
  // so the presence of a filename and line alone is not evidence of a test.
  const fileWrapper = event.nesting === 0 && event.name === event.file &&
    event.line === 1 && event.column === 1;
  if (event.details.type === 'test' && typeof event.file === 'string' &&
      Number.isInteger(event.line) && !fileWrapper && !event.skip && !event.todo) passed++;
});
stream.on('test:fail', event => { failed = true; process.stderr.write(String(event.details?.error?.message || 'Test failed').slice(0, 2000) + '\n'); });
stream.on('error', () => { failed = true; });
stream.on('end', () => {
  if (failed || passed < 1) { process.stderr.write('__PORTFOLIO_TEST_FAILURE__\n'); process.exitCode = 1; }
  else process.stdout.write(JSON.stringify({ tests_run: passed }) + '\n');
});
stream.resume();
'''


class BubblewrapVerifier:
    """Run exact trusted tests inside a networkless Linux namespace."""

    def __init__(self, distribution=None, *, timeout=30, capture_failure=False):
        if distribution is not None and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', distribution):
            raise ValueError('An exact provisioned WSL distribution is required.')
        if not 1 <= timeout <= 120:
            raise ValueError('Verification timeout is outside its bounds.')
        self.distribution = distribution
        self.timeout = timeout
        self.capture_failure = capture_failure

    def _prefix(self):
        if os.name == 'nt':
            if not self.distribution:
                raise DevelopmentError('An isolated WSL test runtime must be configured.')
            return ['wsl.exe', '-d', self.distribution, '--exec']
        if os.sys.platform != 'linux':
            raise DevelopmentError('An isolated Linux test runtime is required.')
        return []

    def run(self, workspace, cancelled):
        prefix = self._prefix()
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        env = {key: value for key, value in os.environ.items() if key.upper() in
               {'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'SYSTEMDRIVE', 'PATH'}}
        mapped = str(workspace.root)
        if prefix:
            try:
                mapped = subprocess.check_output(
                    [*prefix, '/usr/bin/wslpath', '-a', '-u', mapped],
                    timeout=10, env=env, stderr=subprocess.STDOUT, creationflags=flags,
                ).decode('utf-8').strip()
            except subprocess.CalledProcessError as exc:
                diagnostic = exc.output.replace(b'\0', b'')
                if b'ERROR_NO_SYSTEM_RESOURCES' in diagnostic:
                    raise DevelopmentError('Windows reported insufficient resources to start WSL.') from exc
                if b'E_ACCESSDENIED' in diagnostic:
                    raise DevelopmentError('The current Windows process cannot access the WSL service.') from exc
                if b'WSAETIMEDOUT' in diagnostic:
                    raise DevelopmentError('The WSL service did not respond while starting the isolated test.') from exc
                raise DevelopmentError('WSL could not resolve the isolated test workspace.') from exc
            except (OSError, subprocess.SubprocessError) as exc:
                raise DevelopmentError('WSL could not resolve the isolated test workspace.') from exc
        if not mapped.startswith('/') or '\n' in mapped or '\0' in mapped:
            raise DevelopmentError('The isolated test workspace mapping is invalid.')
        folder = '/work/' + workspace.scope.folder
        sandbox = [*prefix, '/usr/bin/prlimit', '--cpu=20', '--as=805306368', '--fsize=1048576', '--',
                   '/usr/bin/bwrap', '--unshare-all', '--new-session', '--die-with-parent', '--clearenv',
                   '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
                   '--proc', '/proc', '--dev', '/dev', '--size', '16777216', '--tmpfs', '/tmp',
                   '--ro-bind', mapped, '/work', '--chdir', folder, '--setenv', 'HOME', '/tmp',
                   '--setenv', 'LANG', 'C.UTF-8', '--']
        python_tests = [name for name in workspace.scope.test_paths if _test_kind(name) in {'python', 'doctest', 'tap'}]
        node_tests = [name for name in workspace.scope.test_paths if _test_kind(name) == 'node']
        commands = []
        if python_tests:
            commands.append([*sandbox, '/usr/bin/python3', '-I', '-B', '-c', _TEST_DRIVER,
                             folder, *('/work/' + name for name in python_tests)])
        if node_tests:
            node_sandbox = sandbox
            node_executable = '/usr/bin/node'
            if prefix and _PRIVATE_NODE.exists():
                try:
                    if _PRIVATE_NODE.is_symlink() or not _PRIVATE_NODE.is_file():
                        raise DevelopmentError('The private Node runtime is not a regular file.')
                    with _PRIVATE_NODE.open('rb') as runtime:
                        digest = hashlib.file_digest(runtime, 'sha256').hexdigest()
                    if digest != _PRIVATE_NODE_SHA256:
                        raise DevelopmentError('The private Node runtime failed its integrity check.')
                    node_path = subprocess.check_output(
                        [*prefix, '/usr/bin/wslpath', '-a', '-u', str(_PRIVATE_NODE)],
                        timeout=10, env=env, stderr=subprocess.STDOUT, creationflags=flags,
                    ).decode('utf-8').strip()
                    if not node_path.startswith('/') or '\n' in node_path or '\0' in node_path:
                        raise DevelopmentError('The private Node runtime path is invalid.')
                except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
                    raise DevelopmentError('The private Node runtime could not be checked.') from exc
                node_sandbox = [*sandbox[:-1], '--dir', '/opt', '--ro-bind', node_path, '/opt/portfolio-node', '--']
                node_executable = '/opt/portfolio-node'
            # Node 22 can execute erasable TypeScript directly. No package
            # installation, tsconfig commands, loaders, or project scripts.
            flags_for_types = (['--experimental-strip-types'] if any(
                Path(name).suffix.lower() in {'.ts', '.mts', '.cts'} for name in node_tests) else [])
            commands.append([*node_sandbox, node_executable, *flags_for_types, '-e', _NODE_TEST_DRIVER,
                             *('/work/' + name for name in node_tests)])
        if not commands:
            raise DevelopmentError('No supported executable tests were selected.')
        # The host waits for an isolated child and stores bounded output. No shell or
        # model-provided executable, command option, working directory or test script.
        deadline = time.monotonic() + self.timeout
        total = 0
        for command in commands:
            try:
                with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
                    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=errors, env=env,
                                          creationflags=flags) as process:
                        while process.poll() is None:
                            if cancelled.wait(.05) or time.monotonic() >= deadline:
                                process.kill()
                                if cancelled.is_set():
                                    raise InterruptedError('The sandboxed tests were cancelled.')
                                raise DevelopmentError('The sandboxed tests timed out.')
                        if process.returncode != 0:
                            errors.seek(0, os.SEEK_END)
                            end = errors.tell()
                            errors.seek(max(0, end - 12000))
                            output_text = errors.read().decode('utf-8', errors='replace')
                            if '__PORTFOLIO_RUNTIME_UNAVAILABLE__' in output_text:
                                raise DevelopmentError('The declared test runtime is unavailable; provision it in the isolated Linux/WSL environment.')
                            if self.capture_failure and '__PORTFOLIO_TEST_FAILURE__' in output_text:
                                from portfolio_autopilot.codex_relay.diagnostics import sanitize
                                raise CandidateTestFailure(sanitize(output_text.replace('__PORTFOLIO_TEST_FAILURE__', ''))[-6000:])
                            raise DevelopmentError('The sandboxed tests failed or the isolated runtime was unavailable.')
                    count = _test_result(output)
            except InterruptedError:
                raise
            except (OSError, ValueError, IndexError, UnicodeError) as exc:
                raise DevelopmentError('The sandboxed verifier did not return a valid test result.') from exc
            total += count
        return total
