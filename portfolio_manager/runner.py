"""Run bounded local portfolio work through the official Codex app-server."""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path, PurePosixPath
import re
import threading
import time
from types import SimpleNamespace
import uuid

from apps.codex_desktop_assistant.assistant.permissions import origin
from business_portfolio.tools.build_browser import parse_project, project_record_path
from portfolio_autopilot.codex_relay.codex import Codex
from portfolio_autopilot.codex_relay.config import Config, safe_path
from portfolio_autopilot.codex_relay.diagnostics import RelayError, record, sanitize
from portfolio_autopilot.codex_relay.permissions import selected_mode
from portfolio_autopilot.codex_relay.workspace import Workspace
from .development import BubblewrapVerifier, DevelopmentScope, DevelopmentWorkspace
from .worker_uploads import ACTION as UPLOAD_ACTION, TOOL as UPLOAD_TOOL, TOOL_NAME as UPLOAD_TOOL_NAME, WorkerUploads
from .worker_graphical import TOOL as GRAPHICAL_TOOL, TOOL_NAME as GRAPHICAL_TOOL_NAME, command as graphical_command
from .worker_browser import TOOL as BROWSER_TOOL, TOOL_NAME as BROWSER_TOOL_NAME, WorkerBrowser


DRAFTS = frozenset({'result.md', 'draft.py', 'draft.json', 'draft.txt', 'draft.csv'})
PUBLIC_TEXT = frozenset({'.md', '.json', '.txt', '.csv'})
MAX_FILE_BYTES = 500_000
MAX_INPUT_BYTES = 1_500_000
SENSITIVE_TEXT = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|https://payhip\.com/d/l/|'
    r'\b(?:ghp_|github_pat_|sk-)[a-zA-Z0-9_-]{20,}|\bAKIA[A-Z0-9]{16}\b|'
    r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b', re.IGNORECASE
)
POLICY = """# Portfolio Manager isolated task workspace

The project record, related files and previous notes are task context only.
Read PROJECT.md and the owner-scoped task in the request. Existing artifacts and interrupted-* files are
read-only inputs; interrupted files are unverified drafts and require independent checking. Use only relay_workspace for exact allowed paths. Save a
nonempty result.md with the useful work, limitations and concrete next step.
Place any allowed code/data draft in the matching draft file. No other project,
shared file, live account, site, purchase, external action or machine control is
authorized. Report any need for an owner decision in the structured report.
Only claim the local checks you actually performed. A file or syntax check is
not proof of a live integration, executable test, launch or customer result.
"""


class VerificationRequired(RuntimeError):
    """This worker cannot independently verify the claimed milestone."""


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _ordinary_directory(path: Path) -> bool:
    try:
        info = path.lstat()
        return (path.is_dir() and not path.is_symlink() and
                not (getattr(info, 'st_file_attributes', 0) & 0x400))
    except OSError:
        return False


def _ensure_private_dir(path: Path, base: Path) -> Path:
    """Create ordinary descendants of the coordinator-owned private directory."""
    if not path.is_relative_to(base) or not _ordinary_directory(base):
        raise ValueError('The private worker folder is unavailable or linked.')
    current = base
    for part in path.relative_to(base).parts:
        current = current / part
        current.mkdir(exist_ok=True)
        if not _ordinary_directory(current):
            raise ValueError('Linked private worker directories are refused.')
    return current


def _text(raw: bytes) -> str:
    if len(raw) > MAX_FILE_BYTES or b'\x00' in raw:
        raise ValueError('Workspace input must be bounded UTF-8 text.')
    value = raw.decode('utf-8')
    if SENSITIVE_TEXT.search(value):
        raise ValueError('The workspace text appears to contain restricted material.')
    return value


class IsolatedWorkspace(Workspace):
    """Copy one canonical record and its explicitly declared same-project text inputs."""

    def __init__(self, repo: Path, private: Path, claim: dict, cancelled: threading.Event):
        repo = Path(repo).resolve()
        private = Path(private).absolute()
        if private.is_relative_to(repo) and not private.is_relative_to(repo / 'business_portfolio' / '.local'):
            raise ValueError('Worker data must be outside Git or in the ignored portfolio .local directory.')
        if private.is_relative_to(repo):
            current = private
            while current != repo:
                if not _ordinary_directory(current):
                    raise ValueError('Linked private worker directories are refused.')
                current = current.parent
        self.repo = repo
        self.extra_tools = {}
        self.call_extra = None
        self.upload_proposal = None
        record_path = str(claim['record_path']).replace('\\', '/')
        parts = PurePosixPath(record_path).parts
        if parts[:2] != ('business_portfolio', 'niches') or not record_path.endswith('.md'):
            raise ValueError('Only canonical portfolio records can be staged.')
        record_file = safe_path(repo, record_path)
        if not project_record_path(record_file):
            raise ValueError('Only canonical portfolio records can be staged.')
        if record_file.stat().st_size > MAX_FILE_BYTES:
            raise ValueError('The canonical record exceeds the input size limit.')
        record_bytes = record_file.read_bytes()
        if _digest(record_bytes) != claim['record_sha256']:
            raise ValueError('The project record changed after the claim. Review it before resuming.')
        record_text = _text(record_bytes)
        meta, _ = parse_project(record_text, record_path)
        project_id = claim['project_id']
        if not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id) or meta.get('id') != project_id:
            raise ValueError('The claimed project identity no longer matches the record.')

        self.run_dir = _ensure_private_dir(private / 'worker-runs' / project_id / uuid.uuid4().hex, private)
        root = _ensure_private_dir(self.run_dir / 'workspace', private)
        (root / 'AGENTS.md').write_text(POLICY, encoding='utf-8')
        (root / 'PROJECT.md').write_bytes(record_bytes)
        paths = {'PROJECT.md', *DRAFTS}
        total = len(record_bytes)
        for result in meta.get('public_results', []):
            name = result.get('path') if isinstance(result, dict) else None
            if not isinstance(name, str):
                continue
            result_path = PurePosixPath(name)
            if (result_path.parts[:2] != ('results', claim['project_id']) or
                    result_path.suffix.lower() not in PUBLIC_TEXT):
                continue
            try:
                source = safe_path(repo, 'business_portfolio/' + name)
                if source.stat().st_size > MAX_FILE_BYTES:
                    continue
                raw = source.read_bytes()
                _text(raw)
                if total + len(raw) > MAX_INPUT_BYTES:
                    break
            except (OSError, ValueError):
                continue
            target = safe_path(root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            total += len(raw)
            paths.add(name)
        prior_root = private / 'worker-runs' / project_id
        for index, evidence in enumerate(claim.get('prior_artifacts', [])[:3], 1):
            if not isinstance(evidence, dict):
                continue
            source_path = Path(str(evidence.get('path', '')))
            if (not source_path.is_absolute() or not source_path.is_relative_to(prior_root) or
                    source_path.suffix.lower() not in PUBLIC_TEXT | {'.py'} or
                    not _ordinary_directory(prior_root)):
                continue
            try:
                source = safe_path(prior_root, source_path.relative_to(prior_root).as_posix())
                if source.stat().st_size > MAX_FILE_BYTES:
                    continue
                raw = source.read_bytes()
                if _digest(raw) != evidence.get('sha256') or total + len(raw) > MAX_INPUT_BYTES:
                    continue
                _text(raw)
            except (OSError, ValueError):
                continue
            name = f'prior-{index}{source_path.suffix.lower()}'
            (root / name).write_bytes(raw)
            total += len(raw)
            paths.add(name)
        # Carry forward bounded, unverified drafts only for the same task and exact
        # project snapshot. They remain read-only context and cannot become evidence.
        if _ordinary_directory(prior_root) and isinstance(claim.get('task_id'), str):
            runs = sorted((item for item in prior_root.iterdir() if item != self.run_dir),
                          key=lambda item: item.stat().st_mtime if _ordinary_directory(item) else 0, reverse=True)
            for previous in runs:
                if not _ordinary_directory(previous):
                    continue
                try:
                    marker = safe_path(prior_root, (previous / 'draft-context.json').relative_to(prior_root).as_posix())
                    if marker.stat().st_size > 4096:
                        continue
                    context = json.loads(marker.read_text(encoding='utf-8'))
                    if context != {'project_id': project_id, 'task_id': claim['task_id'],
                                   'record_sha256': claim['record_sha256']}:
                        continue
                    copied = False
                    for draft in sorted(DRAFTS):
                        try:
                            source = safe_path(prior_root, (previous / 'workspace' / draft).relative_to(prior_root).as_posix())
                            if not source.is_file() or source.stat().st_size > MAX_FILE_BYTES:
                                continue
                            raw = source.read_bytes()
                            _text(raw)
                        except (OSError, ValueError, UnicodeError):
                            continue
                        if total + len(raw) > MAX_INPUT_BYTES:
                            break
                        name = 'interrupted-' + draft
                        (root / name).write_bytes(raw)
                        paths.add(name)
                        total += len(raw)
                        copied = True
                    if copied:
                        break
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    continue
        if isinstance(claim.get('task_id'), str):
            (self.run_dir / 'draft-context.json').write_text(json.dumps(
                {'project_id': project_id, 'task_id': claim['task_id'], 'record_sha256': claim['record_sha256']}),
                encoding='utf-8')
        super().__init__(root, paths, lambda: not cancelled.is_set(), lambda *_: None, self.run_dir / 'backups')

    def call(self, args):
        if isinstance(args, dict) and args.get('operation') == 'write':
            if args.get('path') not in DRAFTS:
                raise ValueError('The canonical record and copied inputs are read-only.')
            content = args.get('content')
            if not isinstance(content, str):
                raise ValueError('A draft must contain text.')
            _text(content.encode('utf-8'))
        return super().call(args)

    def evidence(self, name: str) -> dict:
        if name not in DRAFTS:
            raise VerificationRequired('The milestone requests an unsupported output file.')
        artifact = safe_path(self.root, name)
        if not artifact.is_file() or artifact.stat().st_size > MAX_FILE_BYTES:
            raise VerificationRequired('The expected local result is missing or exceeds the file limit.')
        raw = artifact.read_bytes()
        if not _text(raw).strip():
            raise VerificationRequired('The expected local result is empty.')
        try:
            if name.endswith('.json'):
                json.loads(raw)
            if name.endswith('.py'):
                compile(raw, name, 'exec', dont_inherit=True)
        except (ValueError, SyntaxError, RecursionError) as error:
            raise VerificationRequired('The local draft did not pass the syntax check.') from error
        return {'kind': 'verified_artifact', 'path': str(artifact), 'sha256': _digest(raw)}


class OfficialExecutor:
    """Adapt the Relay's restricted official Codex transport without sharing its state."""

    def __init__(self, codex_factory=Codex, *, runtime_base=None, prefer_wsl=True):
        self._codex_factory = codex_factory
        self._runtime_base = runtime_base
        self._prefer_wsl = prefer_wsl

    def _config(self, workspace: IsolatedWorkspace | DevelopmentWorkspace) -> Config:
        # The existing Relay's choice of Windows sandbox is read, never rewritten.
        # Separate, per-run homes prevent concurrent permission configuration races.
        mode = selected_mode(Config())
        if self._runtime_base is not None:
            base = Path(self._runtime_base).absolute()
        else:
            local = os.environ.get('LOCALAPPDATA')
            base = Path(local).absolute() if local else Path.home()
        # Authentication is held outside the repository, including ignored folders.
        candidate = base / 'PortfolioManager' / 'worker-runtime' / workspace.run_dir.name
        if candidate.resolve().is_relative_to(workspace.repo):
            raise ValueError('The Codex runtime directory must be outside the repository.')
        runtime = _ensure_private_dir(candidate, base)
        return Config(workspace=workspace.root, data_dir=runtime, windows_sandbox=mode)

    @contextmanager
    def session(self, workspace: IsolatedWorkspace | DevelopmentWorkspace, cancelled=None, *, conversation=None):
        from . import runner_wsl

        config = self._config(workspace)
        locations = runner_wsl.configure(config, conversation=conversation) if self._prefer_wsl and os.name == 'nt' else None
        config.validate()
        failed = False
        staging = None
        cleanup_required = bool(locations)
        try:
            if locations:
                try:
                    staging = runner_wsl.prepare(config, locations, cancelled=cancelled)
                except runner_wsl.StagingCancelledBeforeStart:
                    cleanup_required = False
                    raise
            yield config
        except RelayError as error:
            failed = True
            if (locations and isinstance(staging, dict) and staging.get('source_access_expired') is True
                    and error.category == 'authentication'):
                raise RelayError('authentication', error.stage,
                    'The isolated WSL relay login has an expired access token and Codex could not authenticate.',
                    action='Stop active workers, run python -m portfolio_manager.wsl_login, then retry. '
                           'A Windows login status alone does not renew the WSL login.') from error
            raise
        except BaseException:
            failed = True
            raise
        finally:
            try:
                if locations:
                    if cleanup_required:
                        runner_wsl.remove_login(config)
                else:
                    # Remove only the disposable login after the app-server exits.
                    (config.data_dir / 'codex-home' / 'auth.json').unlink(missing_ok=True)
            except (OSError, RuntimeError, ValueError) as error:
                record(config.data_dir, error, operation='disposable login cleanup')
                if not failed:
                    raise RuntimeError('The disposable runtime could not confirm login cleanup.') from error

    def run(self, claim, workspace, cancelled, emit, save_session):
        if cancelled.is_set():
            raise InterruptedError('Stopped before starting Codex.')
        with self.session(workspace, cancelled) as config:
            return self._run(config, claim, workspace, cancelled, emit, save_session)

    def _run(self, config, claim, workspace, cancelled, emit, save_session):
        task = claim['task']
        work = claim.get('work_options', {})
        from .chat_attachments import attachment_context, image_inputs
        if work.get('model_choice'):
            config.model = work['model_choice']
        if work.get('effort'):
            config.reasoning_effort = work['effort']
        responses = [
            {key: sanitize(response.get(key, ''))[:600]
             for key in ('status', 'action', 'scope', 'after')}
            for response in claim.get('human_responses', [])
        ]
        prompt = json.dumps({
            'project_id': claim['project_id'], 'title': sanitize(task['title'])[:500],
            'criteria': sanitize(task['criteria'])[:4_000],
            'previous_checkpoint': sanitize(claim.get('checkpoint', ''))[:12_000],
            'owner_responses': responses,
            'current_project_phase': work.get('phase'),
            'owner_work_instructions': work.get('instructions', ''),
            'prior_work': work.get('prior_work', []),
            'attachments': attachment_context(work.get('attachments', [])),
            'interrupted_drafts': sorted(name for name in workspace.paths if name.startswith('interrupted-')),
            'account_upload_forms': claim.get('account_upload_forms', []),
            'account_upload': ('Use portfolio_request_upload only if the assigned task requires sending a verified '
                               'draft to the intended account upload form listed here. The tool only '
                               'proposes the transfer for owner review. Report it as pending.' if workspace.extra_tools else ''),
            'scope': 'Complete one bounded local preparation increment. Read AGENTS.md and PROJECT.md in the isolated workspace. '
                     'Read any listed interrupted drafts as unverified context before continuing. Save result.md and any permitted draft. Independently check the result of a reported manual step using '
                     'the evidence available in this workspace. Report an unmet criterion or owner dependency truthfully.',
        }, ensure_ascii=False)
        if (task.get('verification') or {}).get('kind') == 'public_target':
            prompt += '\nApproved public destination: ' + json.dumps(task['verification']['target'], ensure_ascii=False)
            prompt += ('\nPrepare the actual required release or marketing material. Use only authorized owner-shared actions. '
                       'Save the exact ready-to-use listing, promotional copy, metadata and remaining owner action in result.md. '
                       'If a shared browser is present, prepare the allowed non-sensitive fields locally; never submit. '
                       'If publication requires login, payment, submission or approval, report kind=owner and the exact dependency. '
                       'When an owner provides a public result URL, check that it matches this approved destination; do not submit again. '
                       'Only after a real public result exists, return kind=result with summary JSON {"url":"exact public result URL"}. '
                       'Never report a draft, upload acknowledgment, preview, homepage, or fabricated URL as published.')
        if GRAPHICAL_TOOL_NAME in getattr(workspace, 'extra_tools', {}):
            prompt += '\nAn owner-shared isolated graphical display is available through portfolio_graphical_display; the source file is read-only.'
        if BROWSER_TOOL_NAME in getattr(workspace, 'extra_tools', {}):
            prompt += '\nAn owner-shared account site is available through portfolio_account_browser for inspection and local, non-submitting form preparation.'
        # Candidate paths do not need filesystem grants or model-visible command access.
        restricted = SimpleNamespace(paths=tuple(sorted(workspace.paths - DRAFTS)), call=workspace.call,
                                     extra_tools=workspace.extra_tools, call_extra=workspace.call_extra)
        restricted.tracker_grant = lambda: (workspace.root, workspace.paths, DRAFTS, workspace.call)
        restricted.image_inputs = image_inputs(work.get('attachments', []))
        return self._turn(config, prompt, restricted, cancelled, emit, save_session)

    def verify_public_result(self, claim, workspace, response, cancelled, emit, save_session):
        from .public_execution import verify_result
        # A fresh research-only runtime receives public context and the proposed
        # URL, never the owner's attachments, private account data or browser token.
        directory = _ensure_private_dir(workspace.run_dir / 'public-review', workspace.run_dir)
        (directory / 'AGENTS.md').write_text('Independent public evidence review only.\n', encoding='utf-8')
        staged = SimpleNamespace(root=directory, run_dir=directory, repo=workspace.repo)
        # Use a unique runtime name for simultaneous independent reviews.
        staged.run_dir = _ensure_private_dir(directory / uuid.uuid4().hex, directory)
        (staged.run_dir / 'AGENTS.md').write_text('Independent public evidence review only.\n', encoding='utf-8')
        work = claim.get('work_options', {})
        meta, _ = parse_project((workspace.root / 'PROJECT.md').read_text(encoding='utf-8'), 'PROJECT.md')
        claim = {**claim, 'public_project_title': meta['title']}

        def turn(prompt, observe):
            with self.session(staged, cancelled) as config:
                if work.get('model_choice'):
                    config.model = work['model_choice']
                if work.get('effort'):
                    config.reasoning_effort = work['effort']
                codex = Codex(config, research=True)
                def relay(event, value):
                    observe(event, value)
                    emit(event, value)
                return codex.run({}, prompt, SimpleNamespace(paths=()), cancelled, relay, lambda _: None)

        return verify_result(claim, response, turn, workspace.run_dir)

    def run_development(self, claim, workspace, verifier, cancelled, emit, save_session):
        """Run an explicitly host-scoped task and return private verification evidence."""
        if not isinstance(workspace, DevelopmentWorkspace) or workspace.cancelled is not cancelled:
            raise ValueError('Development requires an explicit host-scoped workspace.')
        if cancelled.is_set():
            raise InterruptedError('Stopped before starting development.')
        prompt = json.dumps({
            'project_id': claim['project_id'], 'title': sanitize(claim['task']['title'])[:500],
            'criteria': sanitize(claim['task']['criteria'])[:4_000],
            'editable_paths': sorted(workspace.scope.edit_paths),
            'scope': 'Read AGENTS.md and PROJECT.md and implement the requested changes using only relay_workspace. '
                     'You may create bounded source files inside the selected folder by writing with sha256=new. '
                     'Keep existing tests and other input files read-only. The host will run the existing tests.',
        }, ensure_ascii=False)
        if workspace.scope.bootstrap:
            prompt = json.dumps({'project_id': claim['project_id'], 'title': sanitize(claim['task']['title'])[:500],
                                 'criteria': sanitize(claim['task']['criteria'])[:4000],
                                 'scope': 'Read AGENTS.md and PROJECT.md. Create the first source files and executable Python unittest, pytest, doctest, Node JavaScript/TypeScript or Bash TAP tests within the selected folder using relay_workspace and sha256=new. The host will run these candidate-authored tests; they are not independent verification.'})
        existing = {name for name in workspace.paths if (workspace.root / name).is_file()}
        prompt_data = json.loads(prompt)
        from .chat_attachments import attachment_context, image_inputs
        work = claim.get('work_options', {})
        prompt_data.update(current_project_phase=work.get('phase'),
                           owner_work_instructions=work.get('instructions', ''),
                           prior_work=work.get('prior_work', []),
                           previous_checkpoint=sanitize(claim.get('checkpoint', ''))[:12000],
                           attachments=attachment_context(work.get('attachments', [])))
        if GRAPHICAL_TOOL_NAME in getattr(workspace, 'extra_tools', {}):
            prompt_data['scope'] += ' An owner-shared isolated graphical display is available through portfolio_graphical_display; the source file is read-only.'
        if BROWSER_TOOL_NAME in getattr(workspace, 'extra_tools', {}):
            prompt_data['scope'] += ' An owner-shared account site is available through portfolio_account_browser for read-only inspection.'
        restored = sorted(name for name in workspace.scope.edit_paths
                          if (workspace.root / name).is_file()
                          and (workspace.original.get(name) == 'new' or
                               _digest((workspace.root / name).read_bytes()) != workspace.original.get(name)))
        if getattr(workspace, 'recovery_warnings', None):
            prompt_data['recovery_warnings'] = sorted(set(workspace.recovery_warnings))
        if restored:
            prompt_data['restored_unverified_files'] = restored
            prompt_data['scope'] += ' Restored edits are unverified; inspect them and continue before host testing.'
        prompt = json.dumps(prompt_data, ensure_ascii=False)
        restricted = SimpleNamespace(paths=tuple(sorted(existing)), call=workspace.call,
                                     extra_tools=getattr(workspace, 'extra_tools', {}),
                                     call_extra=getattr(workspace, 'call_extra', None))
        restricted.tracker_grant = lambda: (workspace.root, workspace.paths, workspace.scope.edit_paths, workspace.call)
        restricted.image_inputs = image_inputs(work.get('attachments', []))
        with self.session(workspace, cancelled) as config:
            if work.get('model_choice'):
                config.model = work['model_choice']
            if work.get('effort'):
                config.reasoning_effort = work['effort']
            if verifier is None:
                verifier = BubblewrapVerifier(config.wsl_distribution if config.execution_backend == 'wsl' else None,
                                              capture_failure=claim['task'].get('id') == 'integrated-build')
            # Reject an unsupported host before making a model call. A candidate
            # cannot be accepted without a sandbox capable of running its tests.
            if isinstance(verifier, BubblewrapVerifier):
                verifier._prefix()
            response = self._turn(config, prompt, restricted, cancelled, emit, save_session)
        if cancelled.is_set():
            raise InterruptedError('Stopped before verifying development.')
        evidence = None
        from .development import CandidateTestFailure
        for attempt in range(3):
            if response['kind'] != 'result':
                break
            try:
                evidence = workspace.verify(verifier)
                break
            except CandidateTestFailure as failure:
                if claim['task'].get('id') != 'integrated-build' or attempt == 2:
                    raise
                repair = json.dumps({'task': 'Repair the actual failed sandbox tests. Read the current files; do not weaken existing tests.',
                                     'test_failure': sanitize(failure.output)[:6000], 'original_plan': prompt_data}, ensure_ascii=False)
                restricted.paths = tuple(sorted(name for name in workspace.paths if (workspace.root / name).is_file()))
                with self.session(workspace, cancelled) as repair_config:
                    if work.get('model_choice'):
                        repair_config.model = work['model_choice']
                    if work.get('effort'):
                        repair_config.reasoning_effort = work['effort']
                    response = self._turn(repair_config, repair, restricted, cancelled, emit, save_session)
        if evidence and claim['task'].get('id') == 'integrated-build' and work.get('phase') == 'working_phase_2':
            from .integrated_build import review_candidate
            def independently_review(expected, manifest, read_only):
                scope = SimpleNamespace(paths=tuple(sorted(expected)), call=read_only,
                                        extra_tools={}, call_extra=None)
                scope.tracker_grant = lambda: (workspace.root, expected, (), workspace.call)
                review_prompt = json.dumps({
                    'task': 'Independently audit the full approved Phase 2 plan and actual implementation. '
                            'Read PROJECT.md and every exact candidate file. Check functional acceptance, security, '
                            'completeness and meaningful tests against the plan, not the author’s summary. '
                            'Host tests ran, but may be candidate-authored; do not confuse passing tests with complete scope. '
                            'Return kind=result with summary containing JSON {verdict, report}. Use GO only when '
                            'all Phase 2 requirements are genuinely met; otherwise return NO_GO and explain gaps. '
                            'No modifications or external actions are allowed.',
                    'test_count': manifest['tests_run'], 'test_provenance': manifest['test_provenance'],
                    'files': sorted(expected), 'owner_work_instructions': work.get('instructions', '')},
                    ensure_ascii=False)
                with self.session(workspace, cancelled) as review_config:
                    if work.get('model_choice'):
                        review_config.model = work['model_choice']
                    if work.get('effort'):
                        review_config.reasoning_effort = work['effort']
                    result = self._turn(review_config, review_prompt, scope, cancelled, emit, lambda _: None)
                    emit('PROJECT_WORK_ACCEPTANCE', result.get('summary',''))
                    return result
            evidence['independent_review'] = review_candidate(workspace, evidence, claim,
                                                               independently_review, cancelled)
            evidence['tests_run'] = json.loads(Path(evidence['path']).read_text(encoding='utf-8'))['tests_run']
        return response, evidence

    def _turn(self, config, prompt, restricted, cancelled, emit, save_session, *, thread_id=None):
        codex = self._codex_factory(config)
        done = threading.Event()

        def interrupt_on_stop():
            while not done.wait(.1):
                if cancelled.is_set():
                    codex.cancel()
                    return

        interrupter = threading.Thread(target=interrupt_on_stop, daemon=True)
        interrupter.start()
        try:
            if cancelled.is_set():
                raise InterruptedError('Stopped before starting Codex.')
            task = {'thread_id': thread_id} if thread_id else {}
            from .tracker_bridge import bind
            with bind(restricted, getattr(config, 'data_dir', None), cancelled) as bound:
                return codex.run(task, prompt, bound, cancelled, emit, save_session)
        finally:
            done.set()
            interrupter.join(timeout=1)


class Supervisor:
    """Continuously claim eligible work while a registered background worker runs."""

    def __init__(self, coordinator, executor=None, *, poll_seconds=1.0, turn_timeout=1800,
                 resources=None, finances=None, account_browsers=None, graphical=None):
        self.coordinator = coordinator
        self.executor = executor if executor is not None else OfficialExecutor()
        self.adaptive_executor = None
        self.poll_seconds = poll_seconds
        self.turn_timeout = turn_timeout
        self.resources = resources
        self.finances = finances
        self.uploads = WorkerUploads(coordinator, account_browsers, DRAFTS) if account_browsers else None
        self.browser = WorkerBrowser(coordinator, account_browsers) if account_browsers else None
        self.graphical = graphical
        self._lock = threading.RLock()
        self._running = {}
        self._status = {}
        self._closed = False

    def status(self):
        with self._lock:
            return {key: dict(value) for key, value in self._status.items()}

    def _describe(self, worker_id, state, detail=''):
        with self._lock:
            self._status[worker_id] = {'state': state, 'detail': sanitize(detail)[:900]}

    def start(self, worker_id):
        with self._lock:
            if self._closed:
                raise RuntimeError('The worker supervisor has shut down.')
            running = self._running.get(worker_id)
            if running and running[0].is_alive():
                if running[1].is_set():
                    raise RuntimeError('The worker is still stopping. Try again after it has stopped.')
                if self.coordinator.worker(worker_id)['state'] != 'running':
                    running[1].set()
                    raise RuntimeError('The worker is still stopping. Try again after it has stopped.')
                return
            self.coordinator.set_worker_state(worker_id, 'running')
            stop = threading.Event()
            thread = threading.Thread(target=self._loop, args=(worker_id, stop), daemon=True,
                                      name='portfolio-worker-' + str(worker_id)[:10])
            self._running[worker_id] = (thread, stop)
            thread.start()

    def restore(self):
        snapshot = self.coordinator.snapshot()
        if snapshot.get('stopped') or snapshot.get('emergency'):
            return
        for worker in snapshot.get('workers', []):
            if (worker.get('kind') == 'background' and worker.get('state') == 'running'
                    and worker.get('project_id') is None):
                self.start(worker['id'])

    def _signal(self, worker_id=None):
        with self._lock:
            for key, (_, event) in self._running.items():
                if worker_id is None or key == worker_id:
                    event.set()

    def stop(self, worker_id):
        with self._lock:
            self._signal(worker_id)
            self.coordinator.set_worker_state(worker_id, 'stopped')

    def pause(self, worker_id):
        with self._lock:
            self._signal(worker_id)
            self.coordinator.set_worker_state(worker_id, 'paused')

    def stop_all(self, *, emergency=False):
        with self._lock:
            self._signal()
            return self.coordinator.stop_all(emergency=emergency)

    def close(self):
        with self._lock:
            self._closed = True
            threads = [thread for thread, _ in self._running.values()]
            self._signal()
        deadline = time.monotonic() + 5
        for thread in threads:
            thread.join(max(0, deadline - time.monotonic()))

    def _loop(self, worker_id, stop):
        blocked = False
        coordinator_stopped = False
        while not stop.is_set():
            try:
                slot = self.resources.ai_slot(stop) if self.resources else nullcontext(True)
                with slot as granted:
                    if not granted or stop.is_set():
                        break
                    claim = self.coordinator.claim(worker_id)
                    if claim:
                        self._describe(worker_id, 'working', claim['task']['title'])
                        if not self._run_turn(worker_id, claim, stop):
                            blocked = not stop.is_set()
                            break
                        continue
                with self._lock:
                    worker = self.coordinator.worker(worker_id)
                    if worker['state'] != 'running':
                        stop.set()
                        self._describe(worker_id, worker['state'], worker.get('last_error') or '')
                        coordinator_stopped = True
                        break
                if self.coordinator.integrated_worker(worker_id):
                    self.coordinator.set_worker_state(worker_id, 'stopped')
                    self._describe(worker_id, 'stopped', 'No further eligible milestone; review progress and approvals.')
                    coordinator_stopped = True
                    break
                self._describe(worker_id, 'idle', 'Waiting for eligible local work.')
                reduced = self.resources and self.resources.snapshot()['reduced']
                stop.wait(self.poll_seconds * (5 if reduced else 1))
            except Exception as error:
                self._describe(worker_id, 'blocked', error)
                blocked = not stop.is_set()
                break
        if blocked:
            try:
                self.coordinator.set_worker_state(worker_id, 'paused')
            except (RuntimeError, ValueError, KeyError):
                pass
        if stop.is_set() and not coordinator_stopped:
            self._describe(worker_id, 'stopped')

    def _run_turn(self, worker_id, claim, stop):
        lease = claim['lease_token']
        cancelled = threading.Event()
        finished = threading.Event()
        session_ref = None
        timed_out = threading.Event()
        workspace = None

        def watch():
            lease_seconds = getattr(self.coordinator, 'lease_seconds', 120)
            heartbeat = min(2.0, lease_seconds / 4)
            next_heartbeat = time.monotonic()
            deadline = time.monotonic() + self.turn_timeout
            while not finished.wait(.1):
                now = time.monotonic()
                if stop.is_set() or now >= deadline:
                    if now >= deadline:
                        timed_out.set()
                    cancelled.set()
                    return
                if now >= next_heartbeat:
                    try:
                        active = self.coordinator.heartbeat(worker_id, lease)
                    except Exception:
                        active = False
                    if not active:
                        cancelled.set()
                        return
                    next_heartbeat = now + heartbeat

        monitor = threading.Thread(target=watch, daemon=True, name='portfolio-lease-heartbeat')
        monitor.start()
        integrated = bool(claim.get('work_options'))
        finance_usage = (self.finances.usage_recorder(claim['record_path'], project_id=claim['project_id'])
                         if self.finances else lambda *_: None)

        def record_usage(event, value):
            if integrated:
                if event in {'CODEX_PROGRESS', 'CODEX_ACTIVITY'}:
                    if isinstance(value,str):
                        with self._lock:
                            runtime = self._status.setdefault(worker_id, {'state':'working','detail':''})
                            if event == 'CODEX_PROGRESS':
                                runtime['progress'] = sanitize(value)[-16000:]
                            else:
                                runtime['detail'] = sanitize(value)[:900]
                elif event in {'PROJECT_WORK_REPLY','PROJECT_WORK_ACCEPTANCE'}:
                    try:
                        self.coordinator.record_work_reply(worker_id,lease,
                            'work_reply' if event == 'PROJECT_WORK_REPLY' else 'work_acceptance',str(value))
                    except (RuntimeError,ValueError,KeyError):
                        if not cancelled.is_set():
                            raise
                    return
            finance_usage(event,value)

        try:
            if stop.is_set():
                raise InterruptedError('Stopped before local worker execution.')
            task = claim['task']
            verification = task.get('verification')
            if not verification and (task.get('provisional') or task.get('id') == 'next-action'):
                verification = {'kind': 'artifact', 'name': 'result.md'}
            if isinstance(verification, dict) and verification.get('kind') == 'adaptive':
                if not self.adaptive_executor:
                    raise VerificationRequired('The scoped adaptive execution service is unavailable.')
                def save_adaptive_session(value):
                    nonlocal session_ref
                    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
                        raise ValueError('Invalid Codex session reference.')
                    session_ref = value
                evidence = self.adaptive_executor.run(claim, cancelled, record_usage, save_adaptive_session)
                if cancelled.is_set() or stop.is_set():
                    raise InterruptedError('Stopped before accepting the verified milestone.')
                self.coordinator.finish(worker_id, lease, outcome='completed', evidence=evidence,
                                        summary='Independent adaptive milestone acceptance passed.',
                                        session_ref=session_ref)
                if self.coordinator.advance_adaptive_phase(claim['project_id']):
                    self.coordinator.set_worker_state(worker_id, 'stopped')
                return True
            development = isinstance(verification, dict) and verification.get('kind') == 'development'
            public_target = isinstance(verification, dict) and verification.get('kind') == 'public_target'
            if not development and not public_target and (not isinstance(verification, dict) or verification.get('kind') != 'artifact' or
                                    verification.get('name') not in DRAFTS):
                raise VerificationRequired('This milestone needs a verification method the worker does not support.')
            handlers = {}
            if development:
                def project_record(item):
                    record_path = safe_path(self.coordinator.repo, item['record_path'])
                    folder = verification['folder']
                    from .development import project_work_owner
                    owner = project_work_owner(self.coordinator.repo, folder)
                    if owner is not None and owner.resolve() != record_path.parent.resolve():
                        raise VerificationRequired('Development must use the selected project’s own work folder.')
                    return record_path.read_bytes()
                record = self.coordinator.guard_lease(worker_id, lease, project_record)
                private = self.coordinator.db_path.parent
                run_root = _ensure_private_dir(private / 'worker-runs' / claim['project_id'], private)
                scope = DevelopmentScope.discover(self.coordinator.repo, verification['folder'])
                workspace = DevelopmentWorkspace(self.coordinator.repo, run_root, scope, cancelled,
                                                 project_context=record, allow_new_files=True)
                workspace.restore_interrupted(claim)
            else:
                workspace = IsolatedWorkspace(self.coordinator.repo, self.coordinator.db_path.parent, claim, cancelled)
                # Public destinations use the exact phase-bound verified delivery
                # browser, not the generic unverified-draft upload proposal tool.
                if self.uploads and not public_target:
                    acknowledged = self.uploads.resume(worker_id, claim, cancelled)
                    if acknowledged:
                        claim = {**claim, 'checkpoint': (claim['checkpoint'] or '') + '\n' + acknowledged}
                    account = self.uploads.available_account(claim)
                    forms = self.uploads.browsers.worker_upload_targets(account) if account else ()
                    if forms:
                        choices = {str(index): (url, field)
                                   for index, (url, field, _) in enumerate(forms, 1)}
                        claim = {**claim, 'account_upload_forms': [
                            {'form': str(index), 'origin': origin(url), 'field': field, 'label': label}
                            for index, (url, field, label) in enumerate(forms, 1)]}
                        def propose(_name, args):
                            if cancelled.is_set() or workspace.upload_proposal:
                                raise ValueError('Only one pending upload proposal is available per worker turn.')
                            scope, binding = self.uploads.propose(account, workspace, args, choices)
                            workspace.upload_proposal = (scope, binding, sanitize(args['reason'])[:500])
                            return {'status': 'prepared for owner approval'}

                        handlers[UPLOAD_TOOL_NAME] = (UPLOAD_TOOL, lambda args: propose(UPLOAD_TOOL_NAME, args))

            if self.graphical and self.graphical.shared_with_agent(claim['project_id']):
                handlers[GRAPHICAL_TOOL_NAME] = (GRAPHICAL_TOOL, lambda args: graphical_command(
                    self.graphical, claim['project_id'], args, cancelled, workspace.run_dir))
            shared_browser = self.browser.available(claim['project_id']) if self.browser else None
            if shared_browser:
                shared_account, token = shared_browser
                handlers[BROWSER_TOOL_NAME] = (BROWSER_TOOL, lambda args: self.browser.command(
                    claim['project_id'], shared_account, token, args, cancelled))
            if handlers:
                workspace.extra_tools = {name: spec for name, (spec, _) in handlers.items()}
                workspace.call_extra = lambda name, args: handlers[name][1](args)

            def save_session(value):
                nonlocal session_ref
                if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
                    raise ValueError('Invalid Codex session reference.')
                session_ref = value
                (workspace.run_dir / 'session.json').write_text(
                    json.dumps({'session_ref': value, 'project_id': claim['project_id'], 'task_id': claim['task_id']}),
                    encoding='utf-8')

            if stop.is_set() or cancelled.is_set():
                raise InterruptedError('Stopped before starting the task.')
            # Never persist raw reasoning or full tool/event transcripts in the coordinator.
            if development:
                response, development_evidence = self.executor.run_development(
                    claim, workspace, None, cancelled, record_usage, save_session)
            else:
                response = self.executor.run(claim, workspace, cancelled, record_usage, save_session)
            if stop.is_set() or cancelled.is_set():
                raise InterruptedError('The task stopped before its output was verified.')
            if integrated:
                record_usage('PROJECT_WORK_REPLY', response.get('summary',''))
            if not development and workspace.upload_proposal:
                scope, binding, reason = workspace.upload_proposal
                self.coordinator.request_human(
                    worker_id, lease, action=UPLOAD_ACTION, reason=reason, scope=scope,
                    consequences='The reviewed file will be sent once to the project’s owning account.',
                    after='Portfolio Manager will record the HTTP acknowledgement or leave the outcome for site review.',
                    _upload_binding=binding)
                return True
            if response['kind'] in ('owner', 'question'):
                if public_target:
                    # Publication needs real evidence, not an extra manual
                    # completion checkbox. Resume Work rechecks this milestone.
                    self._finish_if_current(worker_id, lease, 'blocked',
                        sanitize(response.get('question') or response['summary'])[:700] +
                        ' Review verified delivery or provide the actual public result URL, then Resume Work.',
                        session_ref)
                    return False
                request = self.coordinator.request_human(
                    worker_id, lease, action='Review project dependency',
                    reason=sanitize(response.get('question') or response['summary'])[:1_000],
                    scope='This portfolio task only. No permission or payment is granted by recording this request.',
                    after='The task can be reassessed from its saved checkpoint.', kind='manual')
                if request.get('status') == 'manual_completed':
                    self._finish_if_current(worker_id, lease, 'blocked',
                                            'The previous response could not be verified from the available evidence.',
                                            session_ref)
                return True
            if response['kind'] != 'result':
                raise VerificationRequired('Codex returned an unrecognized result.')
            if development:
                if not development_evidence:
                    raise VerificationRequired('The development candidate has no verified test evidence.')
                self.coordinator.guard_lease(worker_id, lease, lambda _: development_evidence)
                if task['id'] == 'integrated-build' and claim.get('work_options', {}).get('phase') == 'working_phase_2':
                    from .integrated_build import validate_review_receipt
                    from .development import apply_reviewed_candidate
                    from .applied_verification import validate_applied
                    validate_review_receipt(Path(development_evidence['path']), development_evidence['sha256'],
                                            claim['project_id'], development_evidence.get('independent_review'))
                    self._describe(worker_id, 'working', 'Applying independently reviewed and tested project files')
                    def integrate(current):
                        # Only this owner's canonical work folder may be auto-applied.
                        record_path = safe_path(self.coordinator.repo, current['record_path'])
                        if verification['folder'] != (record_path.parent / 'work').relative_to(self.coordinator.repo).as_posix():
                            raise VerificationRequired('Automatic integration is limited to the selected project work folder.')
                        if cancelled.is_set() or stop.is_set():
                            raise InterruptedError('Stopped before integration.')
                        result = apply_reviewed_candidate(self.coordinator.repo, self.coordinator.db_path.parent,
                                                         development_evidence['path'], development_evidence['sha256'])
                        validate_applied(self.coordinator.repo, self.coordinator.db_path.parent,
                                         development_evidence['path'], development_evidence['sha256'])
                        return result
                    try:
                        self.coordinator.guard_lease(worker_id, lease, integrate)
                        self.coordinator.finish(worker_id, lease, outcome='completed', session_ref=session_ref,
                                                evidence=development_evidence,
                                                summary='Integrated exact tested files after independent Phase 2 acceptance.')
                    except Exception:
                        # Do not reapply a possibly integrated candidate. Preserve it for reconciliation.
                        try:
                            self.coordinator.finish(worker_id, lease, outcome='blocked', session_ref=session_ref,
                                                    evidence=development_evidence,
                                                    summary='Independent candidate retained; integration needs reconciliation.')
                        except (RuntimeError, ValueError, KeyError):
                            pass
                        raise
                    self.coordinator.advance_integrated_build(claim['project_id'])
                    self._describe(worker_id, 'working', 'Phase 2 verified; Phase 3 ready')
                    # Do not accidentally claim a release task under the old build authorization.
                    self.coordinator.set_worker_state(worker_id, 'stopped')
                    return True
                self.coordinator.finish(
                    worker_id, lease, outcome='blocked', session_ref=session_ref, evidence=development_evidence,
                    summary='Verified development candidate awaiting review and integration: '
                            + development_evidence['path'] + ' SHA-256 ' + development_evidence['sha256'])
                return True
            if public_target:
                self._describe(worker_id, 'working', 'Independently verifying the exact public result')
                evidence = self.executor.verify_public_result(claim, workspace, response, cancelled, record_usage, save_session)
                if cancelled.is_set() or stop.is_set():
                    raise InterruptedError('Stopped before public result acceptance.')
                self.coordinator.finish(worker_id, lease, outcome='completed', evidence=evidence,
                                        summary='Independently verified the exact approved public result.', session_ref=session_ref)
                if self.coordinator.advance_public_phase(claim['project_id']):
                    self.coordinator.set_worker_state(worker_id, 'stopped')
                return True
            evidence = self.coordinator.guard_lease(
                worker_id, lease, lambda _claim: workspace.evidence(verification['name']))
            self.coordinator.finish(
                worker_id, lease, outcome='completed',
                summary='Verified local artifact. ' + sanitize(response['summary'])[:850],
                evidence=evidence, session_ref=session_ref)
            return True
        except InterruptedError:
            reason = 'The worker reached its time limit.' if timed_out.is_set() else 'The worker was interrupted.'
            if workspace is not None:
                reason += ' Unverified draft files were retained in private worker storage for review.'
            if timed_out.is_set():
                # A local-only draft can continue when this attempt made observable
                # progress. Never retry an upload proposal or a development candidate.
                progressed = False
                if isinstance(workspace, IsolatedWorkspace) and not workspace.upload_proposal:
                    for name in DRAFTS:
                        current = workspace.root / name
                        prior = workspace.root / ('interrupted-' + name)
                        try:
                            if current.is_file() and current.stat().st_size <= MAX_FILE_BYTES:
                                raw = current.read_bytes()
                                _text(raw)
                                if not raw or (prior.is_file() and raw == prior.read_bytes()):
                                    continue
                                # A draft that cycles back to an earlier version is
                                # not evidence of progress and must not retry forever.
                                seen = False
                                history = workspace.run_dir.parent
                                for previous in history.iterdir():
                                    if previous == workspace.run_dir or not _ordinary_directory(previous):
                                        continue
                                    try:
                                        marker = safe_path(history, (previous / 'draft-context.json').relative_to(history).as_posix())
                                        if marker.stat().st_size > 4096:
                                            continue
                                        context = json.loads(marker.read_text(encoding='utf-8'))
                                        if context != {'project_id': claim['project_id'], 'task_id': claim['task_id'],
                                                       'record_sha256': claim['record_sha256']}:
                                            continue
                                        old = safe_path(history, (previous / 'workspace' / name).relative_to(history).as_posix())
                                        if old.is_file() and old.stat().st_size <= MAX_FILE_BYTES and old.read_bytes() == raw:
                                            seen = True
                                            break
                                    except (OSError, ValueError, TypeError, json.JSONDecodeError):
                                        continue
                                if not seen:
                                    progressed = True
                                    break
                        except (OSError, ValueError, UnicodeError):
                            continue
                if isinstance(workspace, DevelopmentWorkspace):
                    try:
                        fingerprint = workspace.draft_fingerprint()
                        marker = workspace.run_dir / 'draft-context.json'
                        context = json.loads(marker.read_text(encoding='utf-8'))
                        prior_fingerprints = set()
                        for previous in workspace.run_dir.parent.glob('development-*'):
                            if previous == workspace.run_dir or not _ordinary_directory(previous):
                                continue
                            old_context, old_progress = previous / 'draft-context.json', previous / 'draft-progress.json'
                            if (old_context.is_file() and old_progress.is_file() and not old_context.is_symlink() and not old_progress.is_symlink() and
                                    old_context.stat().st_size <= 32768 and old_progress.stat().st_size <= 1024 and
                                    json.loads(old_context.read_text(encoding='utf-8')) == context):
                                prior_fingerprints.add(json.loads(old_progress.read_text(encoding='utf-8'))['fingerprint'])
                        progressed = fingerprint != workspace.resume_baseline and fingerprint not in prior_fingerprints
                        (workspace.run_dir / 'draft-progress.json').write_text(
                            json.dumps({'fingerprint': fingerprint}), encoding='utf-8')
                    except (OSError, ValueError, RuntimeError, KeyError, TypeError, json.JSONDecodeError):
                        progressed = False
                outcome = 'retry' if progressed else 'blocked'
                if progressed:
                    reason += ' The local draft changed and is available for continuation.'
            else:
                # A normal app shutdown can return unfinished local drafts to the
                # queue. Stop controls separately revoke the claim before reuse.
                outcome = 'retry' if self._closed else 'paused'
            retry_limit = (self.resources.snapshot()['timeout_retries'] if self.resources else 5) if (
                timed_out.is_set() and outcome == 'retry') else None
            self._finish_if_current(worker_id, lease, outcome, reason, session_ref, retry_limit)
            return not stop.is_set() and timed_out.is_set()
        except VerificationRequired as error:
            self._finish_if_current(worker_id, lease, 'blocked', str(error), session_ref)
            return True
        except RelayError as error:
            detail = str(error)
            if re.search(r'rate[ -]limit|usage limit|quota exceeded|\b429\b', error.detail, re.IGNORECASE):
                detail = 'Codex reported a usage or rate limit. Review the existing account before resuming this worker.'
            self._finish_if_current(worker_id, lease, 'blocked', detail, session_ref)
            # This is a runtime/account dependency, not a reason to attempt every project.
            self._describe(worker_id, 'blocked', detail)
            return False
        except Exception as error:
            self._finish_if_current(worker_id, lease, 'blocked', str(error), session_ref)
            self._describe(worker_id, 'blocked', error)
            return False
        finally:
            finished.set()
            monitor.join(timeout=2)

    def _finish_if_current(self, worker_id, lease, outcome, reason, session_ref, timeout_retry_limit=None):
        try:
            self.coordinator.finish(worker_id, lease, outcome=outcome,
                                    summary=sanitize(reason)[:950], session_ref=session_ref,
                                    timeout_retry_limit=timeout_retry_limit)
        except (RuntimeError, ValueError, KeyError):
            # An expired or revoked lease belongs to the coordinator's reconciliation path.
            pass
